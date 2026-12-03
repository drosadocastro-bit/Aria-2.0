"""Select existing indicator decisions; do not refit or change either detector."""
import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent / 'legacy'))
from detectors import MINIMUM, TARGETS, detect, residuals

THRESHOLD_GROUPS = ('coolant', 'fuel_trims', 'voltage')
AIR_COLUMN = TARGETS.index('log_maf')


def compose(frames, threshold, ewma, residual):
    events = [dict(e) for e in threshold['events'] if e['indicator'] in THRESHOLD_GROUPS]
    events += [dict(e) for e in ewma['events'] if e['indicator'] == 'airflow']
    events.sort(key=lambda e: (e['start_s'], e['indicator']))
    coverage = {g: threshold['coverage_seconds'][g] for g in THRESHOLD_GROUPS}
    coverage['airflow'] = ewma['coverage_seconds']['airflow']
    eligible_any = [any(f['eligible'][g] for g in THRESHOLD_GROUPS) or bool(np.isfinite(residual[i, AIR_COLUMN]))
                    for i, f in enumerate(frames)]
    decision = ('ANOMALY' if events else 'NO_ANOMALY' if all(coverage[g] >= n for g, n in MINIMUM.items())
                else 'INSUFFICIENT_EVIDENCE')
    return dict(decision=decision, events=events, coverage_seconds=coverage, eligible_any=eligible_any)


def hybrid(frames, model, precomputed=None):
    residual = residuals(frames, model) if precomputed is None else precomputed
    return compose(frames, detect(frames, 'threshold'),
                   detect(frames, 'ewma', model, model['alpha'], model['h'], precomputed=residual), residual)
