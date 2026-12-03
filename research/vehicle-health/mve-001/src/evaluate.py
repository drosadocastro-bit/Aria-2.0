"""One held-out evaluation of frozen detectors; no fitting or selection."""
import csv
import hashlib
import io
import json
import random
import zipfile
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from common import ROOT, VAULT, read, write, sha
from detectors import prepare, detect, MINIMUM
from measure import score, ABNORMAL, NEGATIVE

METHODS = ['always_no', 'threshold', 'ewma']
CLASSES = ['normal', 'benign_unusual', 'gradual_degradation', 'abrupt_abnormal', 'insufficient_evidence']

def distribution(values):
    vals = [x for x in values if x is not None]
    if not vals:
        return {'n': 0, 'median': None, 'q25': None, 'q75': None}
    q = np.percentile(vals, [25, 50, 75])
    return {'n': len(vals), 'median': float(q[1]), 'q25': float(q[0]), 'q75': float(q[2])}

def counts(records):
    anomalies = [r for r in records if r['class'] in ABNORMAL]
    negatives = [r for r in records if r['class'] in NEGATIVE]
    insufficient = [r for r in records if r['class'] == 'insufficient_evidence']
    n = sum(r['detected'] for r in anomalies)
    fp = sum(r['negative_trip_false_alarm'] for r in negatives)
    seconds = sum(r['negative_eligible_seconds'] for r in records)
    return {
        'trips': len(records), 'anomalies': len(anomalies), 'detected': n, 'missed': len(anomalies) - n,
        'recall': n / len(anomalies) if anomalies else None,
        'negative_trips': len(negatives), 'false_alarm_trips': fp, 'false_alarm_trip_rate': fp / len(negatives) if negatives else None,
        'abstentions': sum(r['abstained'] for r in records), 'correct_abstentions': sum(r['correct_abstention'] for r in records),
        'incorrect_abstentions': sum(r['incorrect_abstention'] for r in records),
        'insufficient_trips': len(insufficient), 'false_reassurance': sum(r['false_reassurance'] for r in records),
        'insufficient_anomaly_decisions': sum(r['decision'] == 'ANOMALY' for r in insufficient),
        'false_alarm_episodes': sum(r['false_alarm_episodes'] for r in records),
        'eligible_negative_trip_hours': seconds / 3600,
        'false_alarm_episodes_per_eligible_trip_hour': sum(r['false_alarm_episodes'] for r in records) * 3600 / seconds if seconds else None,
        'pre_onset_alarm_episodes': sum(r['pre_onset_alarms'] for r in records),
        'wrong_indicator_alarms': sum(r['wrong_indicator_alarms'] for r in records),
        'delay_seconds_detected_only': distribution([r['delay_s'] for r in anomalies]),
        'lead_seconds_detected_only': distribution([r['lead_s'] for r in anomalies]),
        'censored_misses': len(anomalies) - n,
        'decisions': {k: sum(r['decision'] == k for r in records) for k in ['ANOMALY', 'NO_ANOMALY', 'INSUFFICIENT_EVIDENCE']},
    }

def scalar_metrics(records):
    out = {}
    for cls in CLASSES + ['all_anomalies', 'negative']:
        sub = [r for r in records if r['class'] == cls or cls == 'all_anomalies' and r['class'] in ABNORMAL or cls == 'negative' and r['class'] in NEGATIVE]
        if not sub:
            continue
        if cls in ABNORMAL or cls == 'all_anomalies':
            out[cls + '/recall'] = sum(r['detected'] for r in sub) / len(sub)
        if cls in NEGATIVE or cls == 'negative':
            out[cls + '/false_alarm_trip_rate'] = sum(r['negative_trip_false_alarm'] for r in sub) / len(sub)
        out[cls + '/abstention_rate'] = sum(r['abstained'] for r in sub) / len(sub)
        if cls == 'insufficient_evidence':
            out[cls + '/false_reassurance_rate'] = sum(r['false_reassurance'] for r in sub) / len(sub)
        if cls in ABNORMAL:
            detected = [r for r in sub if r['detected']]
            if len(detected) >= 2:
                out[cls + '/median_delay_s'] = float(np.median([r['delay_s'] for r in detected]))
                out[cls + '/median_lead_s'] = float(np.median([r['lead_s'] for r in detected]))
    return out

def paired_leads(a, b):
    lookup = {r['trip_id']: r for r in a}
    # Bootstrap may duplicate families; keep each repeated b observation.
    differences = [r['lead_s'] - lookup[r['trip_id']]['lead_s'] for r in b if r['class'] == 'gradual_degradation' and r['detected'] and lookup[r['trip_id']]['detected']]
    return distribution(differences)

def resample_family(records, selected):
    groups = {}
    for r in records:
        groups.setdefault(r['family_id'], []).append(r)
    return [r for family in selected for r in groups[family]]

def confidence(all_records, repetitions=2000):
    families = sorted({r['family_id'] for r in all_records['threshold']})
    rng = random.Random(20261202)
    samples = {m: {} for m in METHODS}
    paired = []
    recall_difference = []
    fp_difference = []
    for _ in range(repetitions):
        selected = [rng.choice(families) for _ in families]
        draw = {m: resample_family(all_records[m], selected) for m in METHODS}
        scalars = {m: scalar_metrics(draw[m]) for m in METHODS}
        for m in METHODS:
            for k, v in scalars[m].items():
                samples[m].setdefault(k, []).append(v)
        pair = paired_leads(draw['threshold'], draw['ewma'])
        if pair['n'] >= 2:
            paired.append(pair['median'])
        recall_difference.append(scalars['ewma']['gradual_degradation/recall'] - scalars['threshold']['gradual_degradation/recall'])
        fp_difference.append(scalars['ewma']['negative/false_alarm_trip_rate'] - scalars['threshold']['negative/false_alarm_trip_rate'])
    def interval(vals):
        q = np.percentile(vals, [2.5, 97.5]) if vals else [None, None]
        return {'lower': float(q[0]) if q[0] is not None else None, 'upper': float(q[1]) if q[1] is not None else None, 'usable_replicates': len(vals)}
    return {'method': 'paired percentile family-cluster bootstrap', 'families': len(families), 'repetitions': repetitions, 'seed': 20261202,
            'metrics': {m: {k: interval(v) for k, v in table.items()} for m, table in samples.items()},
            'ewma_minus_threshold': {'gradual_recall': interval(recall_difference), 'negative_false_alarm_trip_rate': interval(fp_difference), 'paired_gradual_median_lead_s': interval(paired)}}

def advantage(all_records):
    a, b = scalar_metrics(all_records['threshold']), scalar_metrics(all_records['ewma'])
    paired = paired_leads(all_records['threshold'], all_records['ewma'])
    recall_a, recall_b = a['gradual_degradation/recall'], b['gradual_degradation/recall']
    benefit = recall_b > recall_a or (paired['n'] >= 2 and paired['median'] > 0 and recall_b >= recall_a)
    guards = {'no_worse_negative_false_alarms': b['negative/false_alarm_trip_rate'] <= a['negative/false_alarm_trip_rate'],
              'no_worse_false_reassurance': b['insufficient_evidence/false_reassurance_rate'] <= a['insufficient_evidence/false_reassurance_rate']}
    for cls in ['normal', 'benign_unusual', 'all_anomalies']:
        guards['no_worse_abstention_' + cls] = b[cls + '/abstention_rate'] <= a[cls + '/abstention_rate']
    return {'preregistered_advantage_demonstrated': bool(benefit and all(guards.values())), 'benefit_condition': bool(benefit), 'guard_conditions': guards, 'paired_gradual_lead_difference_s': paired, 'interpretation': 'Exploratory within-generator comparison; not a real-vehicle or predictive-maintenance validation.'}

def plots(all_records, archive):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    selections, used = [], set()
    for method, category in [('ewma', 'success'), ('ewma', 'miss'), ('ewma', 'normal_false_alarm'), ('ewma', 'benign_false_alarm'), ('threshold', 'success'), ('threshold', 'miss')]:
        def matches(r):
            if category == 'success': return r['detected']
            if category == 'miss': return r['missed']
            return r['negative_trip_false_alarm'] and r['class'] == ('normal' if category.startswith('normal') else 'benign_unusual')
        candidates = sorted([r for r in all_records[method] if matches(r)], key=lambda x: x['trip_id'])
        candidates = [r for r in candidates if (method, r['trip_id']) not in used]
        if not candidates:
            selections.append({'method': method, 'category': category, 'status': 'NO_CASE_AVAILABLE'})
            continue
        record = candidates[0]
        used.add((method, record['trip_id']))
        data = [json.loads(line) for line in archive.read(record['trip_id'] + '.jsonl').decode().splitlines()]
        t = np.array([r['t'] for r in data]) / 60
        fig, axs = plt.subplots(4, 1, figsize=(11, 9), sharex=True, constrained_layout=True)
        for ax, keys, title in zip(axs, [['coolant_c'], ['stft_pct', 'ltft_pct'], ['module_voltage_v'], ['maf_g_s']], ['Coolant (°C)', 'Fuel trims (%)', 'Module voltage (V)', 'MAF (g/s)']):
            for key in keys:
                ax.plot(t, [np.nan if r['values'][key] is None else r['values'][key] for r in data], linewidth=1, label=key)
            if record['onset_s'] is not None:
                ax.axvline(record['onset_s'] / 60, color='#b45309', linestyle='--', label='Injected onset')
                ax.axvline(record['reference_s'] / 60, color='#6d28d9', linestyle=':', label='Generator reference')
            for event in record['events']:
                ax.axvline(event['start_s'] / 60, color='#dc2626', alpha=.6, linewidth=1)
            ax.set_ylabel(title)
            ax.grid(alpha=.2)
        axs[0].legend(fontsize=8, loc='upper left')
        axs[1].legend(fontsize=8)
        axs[-1].set_xlabel('Elapsed trip time (minutes); red lines = qualified alarm decisions')
        fig.suptitle(f"{method}: {category.replace('_', ' ')} | {record['trip_id']}\n{record['class']} / {record['fault_axis'] or record['scenario']} | decision={record['decision']}", fontsize=12)
        name = method + '-' + category + '.png'
        fig.savefig(ROOT / 'results/plots' / name, dpi=150)
        plt.close(fig)
        selections.append({'method': method, 'category': category, 'trip_id': record['trip_id'], 'file': 'plots/' + name, 'selection_rule': 'First matching trip in lexical order; not best-case selection.', 'record': record})
    return selections

def main():
    lock = read(ROOT / 'seals/DETECTOR-LOCK.json')
    for relative, expected in lock['files'].items():
        assert sha(ROOT / relative) == expected, relative
    assert not (ROOT / 'results/evaluation-start.json').exists(), 'No automatic held-out reevaluation'
    seal = read(ROOT / 'seals/DATASET-SEAL.json')
    assert sha(VAULT / 'test.zip') == seal['heldout_zip_sha256']
    assert sha(VAULT / 'test-labels.json') == seal['test_labels_sha256']
    write(ROOT / 'results/evaluation-start.json', {'utc': datetime.now(timezone.utc).isoformat(), 'detector_lock_sha256': sha(ROOT / 'seals/DETECTOR-LOCK.json'), 'heldout_zip_sha256': seal['heldout_zip_sha256'], 'fit_or_retuning_permitted': False})
    settings = read(ROOT / 'data/settings.json')
    model = read(ROOT / 'results/detector-parameters.json')
    labels = read(VAULT / 'test-labels.json')
    all_records = {m: [] for m in METHODS}
    with zipfile.ZipFile(VAULT / 'test.zip') as archive:
        assert archive.testzip() is None
        for i, label in enumerate(labels):
            raw = archive.read(label['trip_id'] + '.jsonl')
            assert hashlib.sha256(raw).hexdigest() == seal['files']['test'][label['trip_id'] + '.jsonl']
            observations = [json.loads(line) for line in raw.decode().splitlines()]
            frames = prepare(observations, settings)
            for method in METHODS:
                prediction = detect(frames, method, model, model['alpha'], model['h'])
                all_records[method].append(score(label, prediction))
            if (i + 1) % 20 == 0:
                print(f'Evaluated{i+1}/120 trips with frozen parameters', flush=True)
        write(ROOT / 'results/heldout-predictions.json', all_records)
        summary = {m: {'overall': counts(records), 'by_class': {c: counts([r for r in records if r['class'] == c]) for c in CLASSES}, 'by_indicator': {g: counts([r for r in records if r['fault_axis'] == g]) for g in MINIMUM}, 'indicator_by_abnormal_class': {g: {c: counts([r for r in records if r['fault_axis'] == g and r['class'] == c]) for c in sorted(ABNORMAL)} for g in MINIMUM}, 'negative_trip_alarms_by_indicator': {g: sum(any(e['indicator'] == g for e in r['events']) for r in records if r['class'] in NEGATIVE) for g in MINIMUM}} for m, records in all_records.items()}
        result = {'experiment': 'ARIA-2.0-VEHICLE-MVE-IMP-001', 'test_trips': 120, 'selected_parameters': {'alpha': model['alpha'], 'h': model['h'], 'normal_fit_trips': len(model['fit_trip_ids'])}, 'results': summary, 'comparison': advantage(all_records), 'confidence_intervals': confidence(all_records), 'limits': 'Synthetic within-generator detection, not validated predictive maintenance. Abstained anomalies count as misses. Lead statistics condition on detected events, with misses separately censored.'}
        write(ROOT / 'results/RESULTS.json', result)
        selections = plots(all_records, archive)
        write(ROOT / 'results/plot-selection.json', selections)
    with (ROOT / 'results/comparison.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['method', 'class', 'trips', 'detected', 'missed', 'false_alarm_trips', 'correct_abstentions', 'incorrect_abstentions', 'false_reassurance', 'median_delay_s', 'median_lead_s', 'detected_n'])
        writer.writeheader()
        for m in METHODS:
            for c, s in summary[m]['by_class'].items():
                writer.writerow(dict(method=m, **{'class': c}, **{k: s[k] for k in ['trips', 'detected', 'missed', 'false_alarm_trips', 'correct_abstentions', 'incorrect_abstentions', 'false_reassurance']}, median_delay_s=s['delay_seconds_detected_only']['median'], median_lead_s=s['lead_seconds_detected_only']['median'], detected_n=s['lead_seconds_detected_only']['n']))
    for relative, expected in lock['files'].items():
        assert sha(ROOT / relative) == expected, relative
    write(ROOT / 'results/evaluation-complete.json', {'utc': datetime.now(timezone.utc).isoformat(), 'trips': 120, 'methods': 3, 'fit_calls': 0, 'retuning': False, 'locked_files_unchanged': True, 'results_sha256': sha(ROOT / 'results/RESULTS.json')})
    print(json.dumps({m: summary[m]['overall'] for m in METHODS}, indent=2), flush=True)

if __name__ == '__main__':
    main()
