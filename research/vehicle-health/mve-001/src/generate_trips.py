"""Offline deterministic generator. No OBD, network or candidate imports."""
import hashlib
import math
import random
import sys
import zipfile
from datetime import datetime, timezone
from common import ROOT, VAULT, PLAN, PLAN_SHA, read, write, sha

def stream(identity, suffix):
    key = 'ARIA-MVE-001-v1|' + identity + '|' + suffix
    return random.Random(int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], 'big'))

def draw(identity, name, limits):
    return stream(identity, name).uniform(*limits)

def trip(plan, label):
    g = plan['nominal_generator']
    tid, fid = label['trip_id'], label['family_id']
    family = {k: draw(fid, k, v) for k, v in g['family_parameters'].items()}
    pars = {k: draw(tid, k, v) for k, v in g['trip_parameters'].items()}
    scenario = label['scenario']
    if scenario == 'cold_start':
        pars['ambient_c'] = draw(tid, 'ambient_c', [-5, 5])
    initial = pars['ambient_c'] + pars['cold_initial_above_ambient_c']
    if scenario == 'warm_restart':
        initial = draw(tid, 'warm_restart_initial_c', [55, 70])
    noise = {k: stream(tid, 'noise|' + k) for k in g['noise_stationary_sd']}
    missing = {k: stream(tid, 'missing|' + k) for k in plan['signals']}
    age = {k: stream(tid, 'age|' + k) for k in plan['signals']}
    ar = {k: 0.0 for k in noise}
    c, adaptation, prev = initial, 0.0, None
    rpm = throttle = None
    for t in range(plan['dataset']['seconds_per_trip']):
        segment = next(x for x in g['drive_segments'] if x['start_s'] <= t < x['end_s_exclusive'])
        sine = math.sin(2 * math.pi * t / 90 + pars['oscillation_phase_rad'])
        rt = segment['rpm_center'] + segment['rpm_sine_amplitude'] * sine
        tt = segment['throttle_center'] + segment['throttle_sine_amplitude'] * sine
        tip = scenario == 'brief_load_transients' and any(start <= t < start + 6 for start in [600, 900, 1200])
        if tip:
            tt += 12
        rpm = rt if rpm is None else rpm + (rt - rpm) / 5
        throttle = tt if throttle is None else throttle + (tt - throttle) / 5
        rpm, throttle = max(650, min(3500, rpm)), max(5, min(45, throttle))
        closed = t >= 120 and c >= 60  # c is the previous true state.
        onset = label['onset_s']
        gradual = label['class'] == 'gradual_degradation'
        severity = 0 if onset is None else (max(0, min(1, (t - onset) / 900)) if gradual else float(t >= onset))
        amp = label.get('amplitude_multiplier', 1)
        axis = label['fault_axis']
        equilibrium = family['equilibrium_c']
        tau = family['thermal_tau_s'] * (1 + max(20 - pars['ambient_c'], 0) / 40)
        if axis == 'coolant':
            equilibrium += (-18 if gradual else 35) * severity * amp
            if gradual:
                tau *= 1 + 1.5 * severity
        if t:
            c += (equilibrium - c) / tau
        demand = (label['fault_sign'] * (18 if gradual else 24) * severity * amp) if axis == 'fuel_trims' else 0
        if closed:
            adaptation += (demand - adaptation) / 300
        stft = demand - adaptation + 1.5 * math.sin(2 * math.pi * t / 37 + pars['oscillation_phase_rad']) + (8 if tip else 0)
        ltft = family['learned_trim_pct'] + adaptation
        load = int(600 <= t < 900 or 1300 <= t < 1450)
        voltage = family['running_voltage_v'] - 0.35 * load
        if axis == 'voltage':
            voltage -= (1.8 if gradual else 2.2) * severity * amp
        if scenario == 'brief_electrical_load' and 1050 <= t < 1058:
            voltage -= 1.5
        iat = pars['ambient_c'] + pars['intake_above_ambient_c'] + 0.5 * math.sin(2 * math.pi * t / 600 + pars['oscillation_phase_rad'])
        baro = pars['baro_kpa']
        pressure = max(0.25 * baro, min(0.95 * baro, baro * (0.22 + 0.012 * throttle)))
        nominal_maf = 2 * rpm / 120 * pressure * 1000 / (287.05 * (iat + 273.15)) * family['volumetric_efficiency'] * family['maf_calibration_factor']
        maf = nominal_maf * (1 + label['fault_sign'] * (0.35 if gradual else 0.45) * severity * amp) if axis == 'airflow' else nominal_maf
        current = dict(coolant_c=c, stft_pct=stft, ltft_pct=ltft, module_voltage_v=voltage, maf_g_s=maf, rpm=rpm, throttle_pct=throttle, iat_c=iat, map_kpa=pressure, baro_kpa=baro, fuel_closed_loop=closed, ambient_c=pars['ambient_c'], electrical_load=load)
        for k, rng in noise.items():
            z = rng.gauss(0, 1)
            ar[k] = z if t == 0 else 0.8 * ar[k] + math.sqrt(1 - 0.8**2) * z
            sd = max(.15, .02 * nominal_maf) if k == 'maf_g_s' else g['noise_stationary_sd'][k]
            current[k] += sd * ar[k]
        values, captured = {}, {}
        for k in current:
            lost = missing[k].random() < .01
            ct = max(0, t - age[k].uniform(0, .5))
            value = current[k]
            if prev is not None:
                # Discrete states are left-continuous, never fractional booleans.
                if k in ['fuel_closed_loop', 'electrical_load']:
                    value = prev[k] if ct < t else current[k]
                else:
                    value = prev[k] + (ct - (t - 1)) * (current[k] - prev[k])
            if (scenario, k) in [('missing_maf', 'maf_g_s'), ('missing_fuel_status', 'fuel_closed_loop'), ('missing_map', 'map_kpa')]:
                lost = True
            if scenario == 'stale_voltage' and k == 'module_voltage_v':
                ct = t - 10
            values[k] = None if lost else (value if k in ['fuel_closed_loop', 'electrical_load'] else round(value, 4))
            captured[k] = round(ct, 6)
        yield {'t': t, 'values': values, 'captured': captured}
        prev = current

def encoded_trip(plan, label):
    import json
    return ''.join(json.dumps(row, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n' for row in trip(plan, label)).encode()

def main():
    assert sha(PLAN) == PLAN_SHA
    plan = read(PLAN)
    assert not (ROOT / 'seals/DATASET-SEAL.json').exists()
    assert not (VAULT / 'test.zip').exists()
    manifests = {'tuning': {}, 'test': {}}
    labels = {p: [x for x in plan['ground_truth'] if x['partition'] == p] for p in manifests}
    with zipfile.ZipFile(VAULT / 'test.zip', 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for label in plan['ground_truth']:
            raw = encoded_trip(plan, label)
            name = label['trip_id'] + '.jsonl'
            manifests[label['partition']][name] = hashlib.sha256(raw).hexdigest()
            if label['partition'] == 'test':
                z.writestr(name, raw)
            else:
                (ROOT / 'data/tuning' / name).write_bytes(raw)
    write(ROOT / 'data/tuning-labels.json', labels['tuning'])
    write(VAULT / 'test-labels.json', labels['test'])
    # Development receives no held-out labels or telemetry through its settings.
    settings = {k: v for k, v in plan.items() if k not in ['ground_truth', 'preservation', 'ground_truth_integrity']}
    settings['implementation_override'] = {'fit_classes': ['normal'], 'authority': 'MVE-IMP-001 instruction4; supersedes original normal+benign fit pool. Benign trips only used for false-alarm selection.', 'healthy_fit_trip_count': 4}
    write(ROOT / 'data/settings.json', settings)
    manifest = {'plan_sha256': PLAN_SHA, 'created_utc': datetime.now(timezone.utc).isoformat(), 'generator_sha256': sha(__file__), 'common_sha256': sha(ROOT / 'src/common.py'), 'counts': {'tuning': 20, 'test': 120, 'rows': 252000}, 'files': manifests, 'tuning_labels_sha256': sha(ROOT / 'data/tuning-labels.json'), 'test_labels_sha256': sha(VAULT / 'test-labels.json'), 'heldout_zip_sha256': sha(VAULT / 'test.zip'), 'settings_sha256': sha(ROOT / 'data/settings.json'), 'python': sys.version, 'detector_development_started': False}
    write(ROOT / 'seals/DATASET-SEAL.json', manifest)
    print('Sealed20 tuning/120 held-out trips and labels; no detector code exists yet.', flush=True)

if __name__ == '__main__':
    main()
