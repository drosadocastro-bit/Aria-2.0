"""Freeze, generate once, and evaluate once. Legacy algorithms remain byte-identical."""
import argparse
import hashlib
import json
import platform
import random
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from hybrid import compose
from common import read, write, sha
from detectors import MINIMUM, prepare, detect, residuals
from generate_trips import encoded_trip, stream, draw
from measure import score, ABNORMAL, NEGATIVE
from evaluate import counts, scalar_metrics, resample_family, paired_leads, CLASSES

ROOT = Path(__file__).resolve().parent
METHODS = ('threshold', 'ewma', 'hybrid')


def now():
    return datetime.now(timezone.utc).isoformat()


def seed(identity, suffix):
    return int.from_bytes(hashlib.sha256(('ARIA-MVE-001-v1|' + identity + '|' + suffix).encode()).digest()[:8], 'big')


def fresh_labels(plan):
    labels = []
    for original in plan['ground_truth']:
        if original['partition'] != 'test':
            continue
        label = dict(original, trip_id='mve002-' + original['trip_id'], family_id='mve002-' + original['family_id'])
        tid = label['trip_id']
        # This label seed records identity; actual telemetry uses named per-field seeds.
        label['seed'] = seed(tid, 'label')
        if label['class'] in ABNORMAL:
            label['onset_s'] = 60 if label['class'] == 'gradual_degradation' and label['fault_axis'] == 'coolant' else stream(tid, 'onset').randrange(420, 661)
            label['reference_s'] = label['onset_s'] + (540 if label['class'] == 'gradual_degradation' else 0)
            label['amplitude_multiplier'] = round(draw(tid, 'amplitude', [.9, 1.1]), 8)
        labels.append(label)
    return labels


def stream_seeds(plan, labels):
    keys = set()
    for label in labels:
        fid, tid = label['family_id'], label['trip_id']
        keys.update((fid, name) for name in plan['nominal_generator']['family_parameters'])
        keys.update((tid, name) for name in plan['nominal_generator']['trip_parameters'])
        keys.update((tid, name) for name in ['warm_restart_initial_c', 'onset', 'amplitude', 'label'])
        keys.update((tid, 'noise|' + name) for name in plan['nominal_generator']['noise_stationary_sd'])
        keys.update((tid, prefix + name) for name in plan['signals'] for prefix in ['missing|', 'age|'])
    return {seed(*key) for key in keys}


def check_lock():
    lock = read(ROOT / 'seals/FREEZE.json')
    for p, h in lock['files'].items():
        assert sha(ROOT / p) == h, p
    return lock


def freeze():
    assert not (ROOT / 'seals/FREEZE.json').exists()
    assert not (ROOT / 'data/test.zip').exists()
    assert read(ROOT / 'results/tests.json')['successful']
    model = read(ROOT / 'inputs/detector-parameters.json')
    assert (model['alpha'], model['h'], model['fit_classes']) == (.02, 4, ['normal'])
    files = sorted([*ROOT.glob('*.py'), ROOT / 'config.json',
                    *ROOT.glob('legacy/*.py'), *ROOT.glob('inputs/*.json'), ROOT / 'results/tests.json', ROOT / 'results/tests.log'])
    write(ROOT / 'seals/FREEZE.json', {'utc': now(), 'files': {p.relative_to(ROOT).as_posix(): sha(p) for p in files},
                                     'new_test_telemetry_generated': False, 'evaluation_performed': False})
    print('Frozen hybrid, original parameters, generator, evaluator, criterion and tests before new telemetry generation.')


def generate():
    check_lock()
    assert not (ROOT / 'data/test.zip').exists()
    plan = read(ROOT / 'inputs/generator-plan.json')
    labels = fresh_labels(plan)
    old_ids = {x['trip_id'] for x in plan['ground_truth']}
    old_families = {x['family_id'] for x in plan['ground_truth']}
    assert not old_ids & {x['trip_id'] for x in labels}
    assert not old_families & {x['family_id'] for x in labels}
    seeds = stream_seeds(plan, labels)
    assert not seeds & stream_seeds(plan, plan['ground_truth'])
    write(ROOT / 'data/labels.json', labels)
    hashes = {}
    with zipfile.ZipFile(ROOT / 'data/test.zip', 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for label in labels:
            raw = encoded_trip(plan, label)
            name = label['trip_id'] + '.jsonl'
            hashes[name] = hashlib.sha256(raw).hexdigest()
            archive.writestr(name, raw)
    check_lock()
    write(ROOT / 'seals/DATASET.json', {'utc': now(), 'freeze_sha256': sha(ROOT / 'seals/FREEZE.json'),
        'archive_sha256': sha(ROOT / 'data/test.zip'), 'labels_sha256': sha(ROOT / 'data/labels.json'), 'files': hashes,
        'trip_count': len(labels), 'family_count': len({x['family_id'] for x in labels}),
        'class_counts': dict(Counter(x['class'] for x in labels)), 'new_named_stream_seeds': len(seeds),
        'overlap_with_original_named_seeds': 0, 'telemetry_rows': 120 * 1800})
    print('Sealed 120 new trips from 24 new families; no old named stream seed overlaps.')


def advantage(summary):
    a, b = summary['threshold'], summary['hybrid']
    conditions = {'strictly_higher_anomaly_recall': b['overall']['detected'] > a['overall']['detected'],
                  'no_worse_negative_false_alarm_trips': b['overall']['false_alarm_trips'] <= a['overall']['false_alarm_trips'],
                  'no_worse_correct_insufficient_abstention': b['overall']['correct_abstentions'] >= a['overall']['correct_abstentions']}
    for cls in NEGATIVE:
        conditions['no_worse_false_alarms_' + cls] = b['by_class'][cls]['false_alarm_trips'] <= a['by_class'][cls]['false_alarm_trips']
    return {'hybrid_advantage_demonstrated': all(conditions.values()), 'conditions': conditions,
            'reference': 'fixed thresholds', 'interpretation': 'Preregistered finite-sample criterion; not a population significance or real-vehicle claim.'}


def confidence(records, config):
    families = sorted({r['family_id'] for r in records['threshold']})
    rng = random.Random(config['seed'])
    samples = {m: {} for m in METHODS}
    differences = {k: [] for k in ['recall', 'negative_false_alarm_rate', 'correct_abstention_rate', 'paired_gradual_lead_s']}
    for _ in range(config['family_bootstrap_repetitions']):
        selected = [rng.choice(families) for _ in families]
        draws = {m: resample_family(records[m], selected) for m in METHODS}
        metrics = {m: scalar_metrics(draws[m]) for m in METHODS}
        for m in METHODS:
            for key, value in metrics[m].items():
                samples[m].setdefault(key, []).append(value)
        for key, metric in [('recall', 'all_anomalies/recall'), ('negative_false_alarm_rate', 'negative/false_alarm_trip_rate'),
                            ('correct_abstention_rate', 'insufficient_evidence/abstention_rate')]:
            differences[key].append(metrics['hybrid'][metric] - metrics['threshold'][metric])
        paired = paired_leads(draws['threshold'], draws['hybrid'])
        if paired['n'] >= 2:
            differences['paired_gradual_lead_s'].append(paired['median'])
    def interval(values):
        return dict(zip(['lower', 'upper'], [float(x) for x in np.percentile(values, [2.5, 97.5])])) if values else None
    return {'method': 'paired percentile bootstrap of complete families', 'families': len(families), **config,
            'metrics': {m: {k: interval(v) for k, v in vals.items()} for m, vals in samples.items()},
            'hybrid_minus_threshold': {k: interval(v) for k, v in differences.items()},
            'limit': 'Degenerate intervals for observed perfect/zero outcomes do not establish zero population uncertainty.'}


def evaluate():
    check_lock()
    assert not (ROOT / 'results/evaluation-start.json').exists(), 'No automatic reevaluation'
    seal = read(ROOT / 'seals/DATASET.json')
    assert sha(ROOT / 'data/test.zip') == seal['archive_sha256']
    assert sha(ROOT / 'data/labels.json') == seal['labels_sha256']
    assert sha(ROOT / 'seals/FREEZE.json') == seal['freeze_sha256']
    write(ROOT / 'results/evaluation-start.json', {'utc': now(), 'dataset_sha256': sha(ROOT / 'seals/DATASET.json'), 'freeze_sha256': seal['freeze_sha256']})
    # Refuse any accidental fitting call during evaluation, including from reused code.
    import detectors
    def forbidden_fit(*args, **kwargs):
        raise RuntimeError('Fitting is forbidden during MVE-002 evaluation')
    detectors.fit = forbidden_fit
    settings = read(ROOT / 'inputs/settings.json')
    model = read(ROOT / 'inputs/detector-parameters.json')
    records = {m: [] for m in METHODS}
    labels = read(ROOT / 'data/labels.json')
    with zipfile.ZipFile(ROOT / 'data/test.zip') as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == set(seal['files'])
        for i, label in enumerate(labels):
            name = label['trip_id'] + '.jsonl'
            raw = archive.read(name)
            assert hashlib.sha256(raw).hexdigest() == seal['files'][name]
            frames = prepare([json.loads(line) for line in raw.decode().splitlines()], settings)
            residual = residuals(frames, model)
            threshold = detect(frames, 'threshold')
            ewma = detect(frames, 'ewma', model, model['alpha'], model['h'], precomputed=residual)
            predictions = dict(threshold=threshold, ewma=ewma, hybrid=compose(frames, threshold, ewma, residual))
            for method, prediction in predictions.items():
                records[method].append(score(label, prediction))
            if (i + 1) % 20 == 0:
                print(f'Evaluated {i + 1}/120 trips', flush=True)
    summary = {m: {'overall': counts(rows), 'by_class': {c: counts([r for r in rows if r['class'] == c]) for c in CLASSES},
                  'by_indicator': {g: counts([r for r in rows if r['fault_axis'] == g]) for g in MINIMUM},
                  'indicator_by_class': {g: {c: counts([r for r in rows if r['fault_axis'] == g and r['class'] == c]) for c in ABNORMAL} for g in MINIMUM},
                  'negative_trip_alarms_by_indicator': {g: sum(any(e['indicator'] == g for e in r['events']) for r in rows if r['class'] in NEGATIVE) for g in MINIMUM}}
               for m, rows in records.items()}
    result = {'experiment': 'ARIA-2.0-VEHICLE-MVE-002', 'test_trips': 120, 'test_families': 24, 'results': summary,
              'comparison': advantage(summary), 'paired_gradual_lead_difference_s': paired_leads(records['threshold'], records['hybrid']),
              'confidence_intervals': confidence(records, read(ROOT / 'config.json')['confidence']),
              'frozen_model_sha256': sha(ROOT / 'inputs/detector-parameters.json'),
              'hypothesis_origin': 'MVE-IMP-001 results are exploratory evidence only; no original test telemetry evaluated here.',
              'scope': 'Fresh synthetic families under the same generator, not validated predictive maintenance.'}
    write(ROOT / 'results/predictions.json', records)
    write(ROOT / 'results/RESULTS.json', result)
    check_lock()
    assert sha(ROOT / 'data/test.zip') == seal['archive_sha256']
    assert sha(ROOT / 'data/labels.json') == seal['labels_sha256']
    write(ROOT / 'results/evaluation-complete.json', {'utc': now(), 'trips': 120, 'methods': 3, 'fit_calls': 0,
        'retuning': False, 'frozen_files_unchanged': True, 'results_sha256': sha(ROOT / 'results/RESULTS.json'),
        'python': sys.version, 'numpy': np.__version__, 'platform': platform.platform()})
    print(json.dumps({m: summary[m]['overall'] for m in METHODS}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('phase', choices=['freeze', 'generate', 'evaluate'])
    globals()[parser.parse_args().phase]()
