"""Run the preserved tests or replay both frozen comparisons in a temporary workspace."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


SOURCE = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(directory, *args):
    subprocess.run([sys.executable, '-B', '-X', 'utf8', *args], cwd=directory, check=True)


def stage(destination):
    first = destination / 'mve-001'
    second = destination / 'mve-002'
    plan = destination / 'ARIA-2.0-VEHICLE-MVE-001'
    plan.mkdir()
    shutil.copyfile(SOURCE / 'MVE-FROZEN-PLAN.json', plan / 'MVE-FROZEN-PLAN.json')
    (destination / 'mve-001-HELDOUT').mkdir()
    shutil.copytree(SOURCE / 'mve-001/src', first / 'src')
    shutil.copytree(SOURCE / 'mve-001/tests', first / 'tests')
    shutil.copytree(SOURCE / 'mve-002', second, ignore=shutil.ignore_patterns('results', 'seals'))
    (second / 'legacy').mkdir()
    (second / 'inputs').mkdir()
    for module in ('common', 'detectors', 'generate_trips', 'measure', 'evaluate'):
        shutil.copyfile(first / 'src' / f'{module}.py', second / 'legacy' / f'{module}.py')
    for path, name in [('mve-001/data/settings.json', 'settings.json'),
                       ('mve-001/results/detector-parameters.json', 'detector-parameters.json'),
                       ('MVE-FROZEN-PLAN.json', 'generator-plan.json')]:
        shutil.copyfile(SOURCE / path, second / 'inputs' / name)
    for path in (first / 'data/tuning', first / 'results/plots', first / 'seals',
                 second / 'data', second / 'results', second / 'seals'):
        path.mkdir(parents=True)
    for name in ('settings.json', 'tuning-labels.json'):
        shutil.copyfile(SOURCE / 'mve-001/data' / name, first / 'data' / name)
    return first, second


def verify_results(workspace):
    relative = Path('results/RESULTS.json')
    expected = read(SOURCE / workspace.name / relative)
    actual = read(workspace / relative)
    for field in ('results', 'comparison', 'confidence_intervals'):
        if actual[field] != expected[field]:
            raise ValueError(f'{workspace.name}: published {field} differs from replay')
    print(f'{workspace.name}: all published outcome tables, criteria and confidence intervals match', flush=True)


def replay(first, second):
    run(first, 'src/generate_trips.py')
    seal = Path('seals/DATASET-SEAL.json')
    if read(first / seal)['files'] != read(SOURCE / first.name / seal)['files']:
        raise ValueError('MVE-001: generated trip hashes differ from publication')
    parameters = Path('results/detector-parameters.json')
    shutil.copyfile(SOURCE / first.name / parameters, first / parameters)
    paths = [*sorted((first / 'src').glob('*.py')), first / seal,
             first / parameters, first / 'data/settings.json']
    lock = {'files': {path.relative_to(first).as_posix(): sha(path) for path in paths}}
    (first / 'seals/DETECTOR-LOCK.json').write_text(json.dumps(lock), encoding='utf-8')
    run(first, 'src/evaluate.py')
    verify_results(first)
    for phase in ('freeze', 'generate'):
        run(second, 'experiment.py', phase)
    seal = Path('seals/DATASET.json')
    if read(second / seal)['files'] != read(SOURCE / second.name / seal)['files']:
        raise ValueError('MVE-002: generated trip hashes differ from publication')
    run(second, 'experiment.py', 'evaluate')
    verify_results(second)
    print('All 260 trip hashes match the publication. Both evaluations used the frozen model.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full', action='store_true', help='Also regenerate and evaluate both datasets')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='aria-vehicle-health-') as directory:
        first, second = stage(Path(directory))
        run(first, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_generator.py', '-v')
        run(first, 'src/develop.py', '--tests-only')
        run(second, 'test_hybrid.py')
        for workspace, path, key, count in (
            (first, 'results/development-tests.json', 'tests', 10),
            (second, 'results/tests.json', 'run', 9),
        ):
            results = read(workspace / path)
            if results[key] != count or results['failures'] or results['errors'] or results.get('skipped', 0):
                raise ValueError(f'{workspace.name}: focused test count or outcome differs')
        print('Focused tests passed: MVE-001 13/13, MVE-002 9/9', flush=True)
        if args.full:
            replay(first, second)


if __name__ == '__main__':
    main()
