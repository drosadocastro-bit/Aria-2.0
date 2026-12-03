"""Causal telemetry preparation, fixed rules and conditional-residual EWMA."""
import math
from collections import deque
import numpy as np

TARGETS = ['coolant_c', 'combined_trim_pct', 'ltft_pct', 'module_voltage_v', 'log_maf']
GROUP = dict(zip(TARGETS, ['coolant', 'fuel_trims', 'fuel_trims', 'voltage', 'airflow']))
MINIMUM = dict(coolant=600, fuel_trims=300, voltage=600, airflow=300)
FLOORS = dict(zip(TARGETS, [1, 2, 1, .10, .05]))

def prepare(observations, settings):
    """Each returned frame depends only on this and previous observed rows."""
    limits = settings['shared_quality_and_decisions']['hard_validity_ranges']
    cache, throttle, past_coolant = {}, deque(maxlen=120), deque(maxlen=30)
    initial = None
    previous_load = None
    transition = 0
    frames = []
    previous_t = -1
    for row in observations:
        t = row['t']
        if t != previous_t + 1:
            raise ValueError('Expected strictly ordered1Hz ticks starting0')
        previous_t = t
        values = {}
        for k, value in row['values'].items():
            captured = row['captured'][k]
            valid_time = isinstance(captured, (int, float)) and math.isfinite(captured) and 0 <= t - captured <= 2
            valid = value is not None and isinstance(value, (int, float)) and math.isfinite(value) and valid_time
            if valid and k in limits:
                valid = not isinstance(value, bool) and limits[k][0] <= value <= limits[k][1]
            if valid and k == 'fuel_closed_loop':
                valid = isinstance(value, bool)
            if valid and k == 'electrical_load':
                valid = value in (0, 1)
            if valid:
                cache[k] = (value, captured)
            elif value is not None:  # Explicit invalid/stale evidence invalidates its cache.
                cache.pop(k, None)
            cached = cache.get(k)
            values[k] = cached[0] if cached and 0 <= t - cached[1] <= 2 else None
        v = values
        if initial is None and t <= 30 and v['coolant_c'] is not None:
            initial = v['coolant_c']
        rpm = v['rpm']
        regime = None if rpm is None else (0 if rpm < 1100 else 1 if rpm <= 2500 else 2)
        load = v['electrical_load']
        if load is not None:
            if previous_load is not None and load != previous_load:
                transition = t
            previous_load = load
        throttle.append(v['throttle_pct'])
        mean120 = sum(throttle) / 120 if len(throttle) == 120 and all(x is not None for x in throttle) else None
        last60 = list(throttle)[-60:]
        mean60 = sum(last60) / 60 if len(last60) == 60 and all(x is not None for x in last60) else None
        present = lambda *ks: all(v.get(k) is not None for k in ks)
        eligible = {
            'coolant': regime is not None and initial is not None and present('coolant_c', 'ambient_c'),
            'fuel_trims': regime is not None and v['fuel_closed_loop'] is True and present('stft_pct', 'ltft_pct'),
            'voltage': regime is not None and t >= 30 and t - transition >= 30 and present('module_voltage_v', 'electrical_load'),
            'airflow': present('rpm', 'throttle_pct', 'iat_c', 'map_kpa', 'baro_kpa', 'maf_g_s') and 650 <= rpm <= 3500 and 5 <= v['throttle_pct'] <= 45 and -10 <= v['iat_c'] <= 80 and v['map_kpa'] <= v['baro_kpa'] and v['maf_g_s'] > 0,
        }
        combined = 100 * ((1 + v['stft_pct'] / 100) * (1 + v['ltft_pct'] / 100) - 1) if present('stft_pct', 'ltft_pct') else None
        x, y = {}, {}
        if eligible['coolant'] and mean120 is not None:
            e = math.exp(-t / 360)
            x['coolant_c'] = [1, initial, v['ambient_c'], math.exp(-t / 120), e, math.exp(-t / 900), initial * e, v['ambient_c'] * e, mean120]
            y['coolant_c'] = v['coolant_c']
        if eligible['fuel_trims'] and mean60 is not None and present('throttle_pct'):
            a, b = rpm / 1000, v['throttle_pct'] / 100
            for target, value in [('combined_trim_pct', combined), ('ltft_pct', v['ltft_pct'])]:
                x[target], y[target] = [1, a, b, a * b, mean60], value
        if eligible['voltage']:
            x['module_voltage_v'] = [1, rpm / 1000, load]
            y['module_voltage_v'] = v['module_voltage_v']
        if eligible['airflow']:
            b = v['throttle_pct'] / 100
            x['log_maf'] = [1, math.log(rpm), b, b * b, math.log(v['iat_c'] + 273.15), math.log(v['map_kpa'])]
            y['log_maf'] = math.log(v['maf_g_s'])
        warm = t == 480 and eligible['coolant'] and initial <= 35 and v['ambient_c'] >= 10 and len(past_coolant) == 30 and all(z is not None for z in past_coolant) and float(np.median(past_coolant)) - initial < 25
        frames.append({'t': t, 'v': v, 'regime': regime, 'eligible': eligible, 'x': x, 'y': y, 'combined': combined, 'warmup_alarm': bool(warm)})
        past_coolant.append(v['coolant_c'] if eligible['coolant'] else None)
    return frames

def fit(prepared, labels):
    if any(label['partition'] != 'tuning' for label in labels):
        raise ValueError('Fitting forbidden outside tuning partition')
    healthy = [label for label in labels if label['class'] == 'normal']
    models = {}
    for target in TARGETS:
        samples = [(frame, label['family_id']) for label in healthy for frame in prepared[label['trip_id']] if target in frame['x']]
        if not samples:
            raise ValueError('No eligible normal tuning observations')
        X = np.asarray([f['x'][target] for f, _ in samples], dtype=float)
        Y = np.asarray([f['y'][target] for f, _ in samples], dtype=float)
        mu, sd = X.mean(axis=0), X.std(axis=0)
        mu[0], sd[0] = 0, 1
        sd[sd == 0] = 1
        Xs = (X - mu) / sd
        penalty = np.eye(X.shape[1]) * .01
        penalty[0, 0] = 0
        beta = np.linalg.solve(Xs.T @ Xs / len(Y) + penalty, Xs.T @ Y / len(Y))
        residual = Y - Xs @ beta
        scales = {}
        for regime in (0, 1, 2):
            ix = [i for i, (f, _) in enumerate(samples) if f['regime'] == regime]
            families = {samples[i][1] for i in ix}
            if len(ix) >= 300 and len(families) >= 2:
                values = residual[ix]
                center = float(np.median(values))
                scale = max(FLOORS[target], float(1.4826 * np.median(np.abs(values - center))))
                scales[str(regime)] = {'center': center, 'scale': scale, 'rows': len(ix), 'families': sorted(families)}
        models[target] = {'mu': mu.tolist(), 'sd': sd.tolist(), 'beta': beta.tolist(), 'regimes': scales, 'fit_rows': len(samples)}
    return {'models': models, 'fit_trip_ids': [x['trip_id'] for x in healthy], 'fit_classes': ['normal']}

def residuals(frames, model):
    """Vectorized application of fixed coefficients; no across-time estimation."""
    out = np.full((len(frames), len(TARGETS)), np.nan)
    for col, target in enumerate(TARGETS):
        m = model['models'][target]
        ix = [i for i, f in enumerate(frames) if target in f['x'] and str(f['regime']) in m['regimes']]
        if not ix:
            continue
        X = np.array([frames[i]['x'][target] for i in ix])
        predicted = (X - np.array(m['mu'])) / np.array(m['sd']) @ np.array(m['beta'])
        for i, prediction in zip(ix, predicted):
            scale = m['regimes'][str(frames[i]['regime'])]
            out[i, col] = (frames[i]['y'][target] - prediction - scale['center']) / scale['scale']
    return out

class Episodes:
    def __init__(self):
        self.events, self.active, self.quiet = [], {}, {}

    def step(self, t, eligible, alarming):
        for group in MINIMUM:
            if alarming.get(group, False):
                if group not in self.active:
                    self.events.append({'indicator': group, 'start_s': t, 'last_alarm_s': t})
                    self.active[group] = self.events[-1]
                self.active[group]['last_alarm_s'] = t
                self.quiet[group] = 0
            elif eligible.get(group, False) and group in self.active:
                self.quiet[group] = self.quiet.get(group, 0) + 1
                if self.quiet[group] >= 60:
                    del self.active[group]

def detect(frames, method, model=None, alpha=None, h=None, precomputed=None):
    if method == 'always_no':
        return {'decision': 'NO_ANOMALY', 'events': [], 'coverage_seconds': dict.fromkeys(MINIMUM, len(frames)), 'eligible_any': [True] * len(frames), 'coverage_note': 'Unconditional baseline; no evidence gate.'}
    counters, z, prior_regime = {}, np.zeros(len(TARGETS)), None
    episodes = Episodes()
    coverage, eligible_any = dict.fromkeys(MINIMUM, 0), []
    residual = precomputed if precomputed is not None else residuals(frames, model) if method == 'ewma' else None
    for i, f in enumerate(frames):
        t, v = f['t'], f['v']
        if f['regime'] != prior_regime:
            counters.clear()
            z[:] = 0
        prior_regime = f['regime']
        alarming = dict.fromkeys(MINIMUM, False)
        eligible = f['eligible'].copy() if method == 'threshold' else dict.fromkeys(MINIMUM, False)
        def sustain(key, condition, seconds, group):
            counters[key] = counters.get(key, 0) + 1 if condition else 0
            alarming[group] |= counters[key] >= seconds
        if method == 'threshold':
            if eligible['coolant']:
                sustain('cool_high', v['coolant_c'] > 110, 30, 'coolant')
                sustain('cool_low', t >= 1200 and v['coolant_c'] < 80, 120, 'coolant')
                alarming['coolant'] |= f['warmup_alarm']
            else:
                counters['cool_high'] = counters['cool_low'] = 0
            if eligible['fuel_trims']:
                sustain('fuel', abs(f['combined']) > 15, 30, 'fuel_trims')
                sustain('ltft', abs(v['ltft_pct']) > 10, 120, 'fuel_trims')
            else:
                counters['fuel'] = counters['ltft'] = 0
            if eligible['voltage']:
                sustain('volt', v['module_voltage_v'] < 12.8 or v['module_voltage_v'] > 15.2, 30, 'voltage')
            else:
                counters['volt'] = 0
            if eligible['airflow']:
                reference = 2 * v['rpm'] / 120 * v['map_kpa'] * 1000 / (287.05 * (v['iat_c'] + 273.15)) * .82
                ratio = v['maf_g_s'] / reference
                sustain('air', ratio < .65 or ratio > 1.35, 30, 'airflow')
            else:
                counters['air'] = 0
        elif method == 'ewma':
            for col, target in enumerate(TARGETS):
                group = GROUP[target]
                r = residual[i, col]
                if math.isfinite(r):
                    eligible[group] = True
                    z[col] = (1 - alpha) * z[col] + alpha * r
                    sustain(target, abs(z[col]) > h, 30, group)
                else:
                    z[col], counters[target] = 0, 0
        else:
            raise ValueError(method)
        for group, valid in eligible.items():
            coverage[group] += int(valid)
        eligible_any.append(any(eligible.values()))
        episodes.step(t, eligible, alarming)
    decision = 'ANOMALY' if episodes.events else 'NO_ANOMALY' if all(coverage[k] >= n for k, n in MINIMUM.items()) else 'INSUFFICIENT_EVIDENCE'
    return {'decision': decision, 'events': episodes.events, 'coverage_seconds': coverage, 'eligible_any': eligible_any}
