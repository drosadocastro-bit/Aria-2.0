from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT.with_name(ROOT.name + '-HELDOUT')
PLAN = ROOT.parent / 'ARIA-2.0-VEHICLE-MVE-001/MVE-FROZEN-PLAN.json'
PLAN_SHA = '2f560966cc099170ffd119d6c8f8f99777352adf9ba3d6e240be4b4351b535a0'

def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf-8')

def rows(path):
    with Path(path).open(encoding='utf-8') as f:
        return [json.loads(line) for line in f]
