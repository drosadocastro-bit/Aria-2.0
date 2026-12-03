"""Freeze code, normal-only fits and tuning selection before held-out access."""
from datetime import datetime, timezone
import platform
import sys
import importlib.metadata
from common import ROOT, read, write, sha
import dev_guard
dev_guard.install()

def main():
    destination = ROOT / 'seals/DETECTOR-LOCK.json'
    assert not destination.exists()
    seal = read(ROOT / 'seals/DATASET-SEAL.json')
    assert sha(ROOT / 'src/generate_trips.py') == seal['generator_sha256']
    assert sha(ROOT / 'src/common.py') == seal['common_sha256']
    assert sha(ROOT / 'data/settings.json') == seal['settings_sha256']
    assert sha(ROOT / 'data/tuning-labels.json') == seal['tuning_labels_sha256']
    for name, expected in seal['files']['tuning'].items():
        assert sha(ROOT / 'data/tuning' / name) == expected
    grid = read(ROOT / 'results/tuning-grid.json')
    assert len(grid) == 9
    best = min(grid, key=lambda x: x['selection_key'])
    model = read(ROOT / 'results/detector-parameters.json')
    assert (model['alpha'], model['h']) == (best['alpha'], best['h'])
    labels = read(ROOT / 'data/tuning-labels.json')
    assert set(model['fit_trip_ids']) == {x['trip_id'] for x in labels if x['class'] == 'normal'}
    tests = read(ROOT / 'results/development-tests.json')
    assert tests['tests'] == 10 and tests['failures'] == tests['errors'] == 0
    paths = list((ROOT / 'src').glob('*.py')) + list((ROOT / 'tests').glob('*.py'))
    paths += [ROOT / x for x in ['data/settings.json', 'data/tuning-labels.json', 'seals/DATASET-SEAL.json', 'seals/DATASET-VERIFIED.json', 'results/detector-parameters.json', 'results/tuning-grid.json', 'results/fitting-audit.json', 'results/development-tests.json', 'results/development-tests.log']]
    write(destination, {'status': 'FROZEN_BEFORE_HELDOUT_EVALUATION', 'created_utc': datetime.now(timezone.utc).isoformat(), 'files': {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted(paths)}, 'selection': {'alpha': model['alpha'], 'h': model['h'], 'fit_classes': ['normal'], 'fit_trips': 4}, 'environment': {'python': sys.version, 'platform': platform.platform(), 'numpy': importlib.metadata.version('numpy'), 'matplotlib': importlib.metadata.version('matplotlib')}, 'test_data_or_labels_read_by_development': False, 'development_guard': 'Process audit hook blocks held-out vault/full plan and subprocess/network access; not OS-level adversarial isolation.'})
    print('Frozen detector lock SHA256:', sha(destination))

if __name__ == '__main__':
    main()
