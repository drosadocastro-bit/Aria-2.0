"""Only entry point for detector tests/fitting; denies held-out data access."""
import json
import sys
from datetime import datetime, timezone
import unittest
from common import ROOT, read, write, rows, sha
import dev_guard
dev_guard.install()
from detectors import prepare, fit, residuals, detect
from measure import score, ABNORMAL, NEGATIVE

def main():
    settings = read(ROOT / 'data/settings.json')
    labels = read(ROOT / 'data/tuning-labels.json')
    assert len(labels) == 20 and all(x['partition'] == 'tuning' for x in labels)
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_detectors.py')
    with (ROOT / 'results/development-tests.log').open('w', encoding='utf-8') as log:
        result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    write(ROOT / 'results/development-tests.json', {'tests': result.testsRun, 'failures': len(result.failures), 'errors': len(result.errors), 'expected_guard_denials': dev_guard.BLOCKED})
    if not result.wasSuccessful():
        raise RuntimeError('Focused tests failed; preserve log before correction')
    if '--tests-only' in sys.argv:
        print(f'Focused tests passed:{result.testsRun}', flush=True)
        return
    assert not (ROOT / 'seals/DETECTOR-LOCK.json').exists(), 'Frozen detectors cannot be retuned'
    prepared = {x['trip_id']: prepare(rows(ROOT / 'data/tuning' / (x['trip_id'] + '.jsonl')), settings) for x in labels}
    grid = {(a, h): [] for a in [.02, .05, .1] for h in [2, 3, 4]}
    audit = []
    for family in sorted({x['family_id'] for x in labels}):
        train = [x for x in labels if x['family_id'] != family]
        valid = [x for x in labels if x['family_id'] == family]
        model = fit(prepared, train)
        audit.append({'validation_family': family, 'fit_trip_ids': model['fit_trip_ids'], 'fit_classes': model['fit_classes'], 'scale_support': {k: v['regimes'] for k, v in model['models'].items()}})
        for label in valid:
            frames = prepared[label['trip_id']]
            rs = residuals(frames, model)
            for a, h in grid:
                pred = detect(frames, 'ewma', model, a, h, precomputed=rs)
                grid[a, h].append(score(label, pred))
        print('Completed tuning fold', family, flush=True)
    table = []
    for (a, h), records in grid.items():
        fp = sum(x['negative_trip_false_alarm'] for x in records)
        misses = sum(x['missed'] for x in records)
        delay = sum(x['delay_s'] if x['detected'] else 1800 - x['onset_s'] for x in records if x['class'] in ABNORMAL)
        key = [fp, misses, delay, -h, a]
        table.append({'alpha': a, 'h': h, 'selection_key': key, 'false_alarm_trips_of8': fp, 'misses_of8': misses, 'penalized_delay_s': delay, 'correct_insufficient_abstentions_of4': sum(x['correct_abstention'] for x in records), 'records': records})
    best = min(table, key=lambda x: x['selection_key'])
    final = fit(prepared, labels)
    final.update(alpha=best['alpha'], h=best['h'], settings_sha256=sha(ROOT / 'data/settings.json'))
    write(ROOT / 'results/tuning-grid.json', table)
    write(ROOT / 'results/fitting-audit.json', audit)
    write(ROOT / 'results/detector-parameters.json', final)
    # Source freezing is a separate explicit step after the evaluation script exists.
    print(json.dumps({'selected': {'alpha': best['alpha'], 'h': best['h']}, 'selection_key': best['selection_key'], 'normal_fit_trip_count': len(final['fit_trip_ids']), 'heldout_reads': 0}), flush=True)

if __name__ == '__main__':
    main()
