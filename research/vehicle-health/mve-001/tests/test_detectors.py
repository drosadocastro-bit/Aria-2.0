import copy
import unittest
import numpy as np
from common import ROOT, PLAN, VAULT, read
from detectors import prepare, detect, fit, residuals, TARGETS, Episodes
from measure import score

def synthetic(n=700, voltage=14.1):
    values = dict(coolant_c=90., stft_pct=0., ltft_pct=0., module_voltage_v=voltage, maf_g_s=16., rpm=2000., throttle_pct=20., iat_c=35., map_kpa=50., baro_kpa=100., fuel_closed_loop=True, ambient_c=20., electrical_load=0)
    return [{'t': t, 'values': dict(values), 'captured': dict.fromkeys(values, t)} for t in range(n)]

class DetectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = read(ROOT / 'data/settings.json')
        cls.labels = [{'trip_id': 'unit-a', 'family_id': 'a', 'partition': 'tuning', 'class': 'normal'}, {'trip_id': 'unit-b', 'family_id': 'b', 'partition': 'tuning', 'class': 'normal'}]
        cls.frames = prepare(synthetic(), cls.settings)
        cls.prepared = {x['trip_id']: cls.frames for x in cls.labels}
        cls.model = fit(cls.prepared, cls.labels)

    def test_heldout_and_full_plan_reads_denied(self):
        for path in [PLAN, VAULT / 'test.zip', VAULT / 'test-labels.json']:
            with self.assertRaises(PermissionError):
                path.read_bytes()

    def test_actual_threshold_persistence_and_timestamp(self):
        raw = synthetic(150)
        for row in raw[40:]:
            row['values']['module_voltage_v'] = 11
        out = detect(prepare(raw, self.settings), 'threshold')
        self.assertEqual([e['start_s'] for e in out['events'] if e['indicator'] == 'voltage'], [69])

    def test_ewma_step_requires_smoothing_and_full_persistence(self):
        raw = synthetic(150)
        for row in raw[40:]:
            row['values']['module_voltage_v'] = 12.6
        out = detect(prepare(raw, self.settings), 'ewma', self.model, .05, 3)
        # r=-15; fifth update crosses3, then30 consecutive crossings:40+4+29.
        self.assertEqual([e['start_s'] for e in out['events'] if e['indicator'] == 'voltage'], [73])

    def test_causal_prefix_invariance_both_detectors(self):
        original = synthetic(700)
        modified = copy.deepcopy(original)
        for row in modified[350:]:
            row['values']['coolant_c'] = 200
            row['values']['module_voltage_v'] = 5
        short = prepare(original[:350], self.settings)
        long = prepare(modified, self.settings)
        self.assertEqual(short, long[:350])
        np.testing.assert_equal(residuals(short, self.model), residuals(long, self.model)[:350])
        for method in ['threshold', 'ewma']:
            a = detect(short, method, self.model, .05, 3)
            b = detect(long, method, self.model, .05, 3)
            self.assertEqual(a['events'], [e for e in b['events'] if e['start_s'] < 350])

    def test_fit_excludes_benign_and_anomalies_and_rejects_test(self):
        poisoned = self.prepared.copy()
        poison_frames = prepare(synthetic(voltage=28), self.settings)
        extra = [{'trip_id': 'bad', 'family_id': 'c', 'partition': 'tuning', 'class': 'abrupt_abnormal'}, {'trip_id': 'benign', 'family_id': 'd', 'partition': 'tuning', 'class': 'benign_unusual'}]
        poisoned.update(bad=poison_frames, benign=poison_frames)
        self.assertEqual(fit(poisoned, self.labels + extra), self.model)
        with self.assertRaises(ValueError):
            fit(self.prepared, [dict(self.labels[0], partition='test')])

    def test_missing_stale_future_and_invalid_do_not_become_normal(self):
        for capture in [-10, 9999]:
            raw = synthetic()
            for row in raw:
                row['captured']['module_voltage_v'] = row['t'] + capture
            frames = prepare(raw, self.settings)
            self.assertTrue(all(not f['eligible']['voltage'] for f in frames))
            for method in ['threshold', 'ewma']:
                self.assertEqual(detect(frames, method, self.model, .05, 3)['decision'], 'INSUFFICIENT_EVIDENCE')
        raw = synthetic(6)
        raw[1]['values']['module_voltage_v'] = None
        raw[2]['values']['module_voltage_v'] = None
        raw[3]['values']['module_voltage_v'] = None
        f = prepare(raw, self.settings)
        self.assertEqual(f[2]['v']['module_voltage_v'], 14.1)
        self.assertIsNone(f[3]['v']['module_voltage_v'])

    def test_abstained_anomaly_missed_preonset_not_credited(self):
        label = dict(trip_id='unit', family_id='a', partition='tuning', **{'class': 'gradual_degradation'}, fault_axis='voltage', onset_s=100, reference_s=640)
        pred = {'decision': 'INSUFFICIENT_EVIDENCE', 'events': [], 'coverage_seconds': {}, 'eligible_any': [True] * 700}
        self.assertTrue(score(label, pred)['missed'])
        pred.update(decision='ANOMALY', events=[{'indicator': 'voltage', 'start_s': 80, 'last_alarm_s': 500}])
        self.assertTrue(score(label, pred)['missed'])
        self.assertIsNone(score(label, pred)['lead_s'])
        pred['events'].append({'indicator': 'voltage', 'start_s': 650, 'last_alarm_s': 690})
        self.assertEqual(score(label, pred)['lead_s'], -10)

    def test_episodes_require_sixty_eligible_quiet_seconds(self):
        e = Episodes()
        e.step(0, {'voltage': True}, {'voltage': True})
        for t in range(1, 60):
            e.step(t, {'voltage': True}, {})
        e.step(60, {'voltage': True}, {'voltage': True})
        self.assertEqual(len(e.events), 1)
        for t in range(61, 121):
            e.step(t, {'voltage': True}, {})
        e.step(121, {'voltage': True}, {'voltage': True})
        self.assertEqual(len(e.events), 2)

    def test_always_no_does_not_hide_false_reassurance(self):
        p = detect([], 'always_no')
        self.assertEqual(p['decision'], 'NO_ANOMALY')
        label = dict(trip_id='u', family_id='a', partition='tuning', **{'class': 'insufficient_evidence'}, fault_axis=None, onset_s=None, reference_s=None)
        self.assertTrue(score(label, p)['false_reassurance'])

    def test_cluster_resampling_preserves_complete_families(self):
        from evaluate import resample_family
        rows = [{'family_id': f, 'trip_id': f + str(i)} for f in ['a', 'b'] for i in range(5)]
        sampled = resample_family(rows, ['b', 'b'])
        self.assertEqual(len(sampled), 10)
        self.assertEqual(sampled[:5], sampled[5:])
        self.assertTrue(all(x['family_id'] == 'b' for x in sampled))
