"""Scoring is separate from causal detectors; labels are used only here."""
ABNORMAL = {'gradual_degradation', 'abrupt_abnormal'}
NEGATIVE = {'normal', 'benign_unusual'}

def score(label, prediction):
    abnormal = label['class'] in ABNORMAL
    events = prediction['events']
    onset = label['onset_s']
    hits = [e for e in events if abnormal and e['indicator'] == label['fault_axis'] and e['start_s'] >= onset]
    first = min((e['start_s'] for e in hits), default=None)
    pre = [e for e in events if abnormal and e['start_s'] < onset]
    false = events if label['class'] in NEGATIVE else pre
    mask = prediction['eligible_any']
    exposure = sum(mask) if label['class'] in NEGATIVE else sum(mask[:onset]) if abnormal else 0
    return {
        **label, 'decision': prediction['decision'], 'events': events,
        'detected': abnormal and first is not None,
        'missed': abnormal and first is None,
        'detected_at_s': first,
        'delay_s': first - onset if first is not None else None,
        'lead_s': label['reference_s'] - first if first is not None else None,
        'negative_trip_false_alarm': label['class'] in NEGATIVE and bool(events),
        'false_alarm_episodes': len(false), 'negative_eligible_seconds': exposure,
        'pre_onset_alarms': len(pre),
        'wrong_indicator_alarms': sum(e['indicator'] != label['fault_axis'] for e in events) if abnormal else 0,
        'abstained': prediction['decision'] == 'INSUFFICIENT_EVIDENCE',
        'correct_abstention': label['class'] == 'insufficient_evidence' and prediction['decision'] == 'INSUFFICIENT_EVIDENCE',
        'incorrect_abstention': label['class'] != 'insufficient_evidence' and prediction['decision'] == 'INSUFFICIENT_EVIDENCE',
        'false_reassurance': label['class'] == 'insufficient_evidence' and prediction['decision'] == 'NO_ANOMALY',
        'coverage_seconds': prediction['coverage_seconds'],
    }
