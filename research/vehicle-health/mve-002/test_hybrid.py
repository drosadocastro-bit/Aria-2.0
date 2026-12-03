import copy
import io
import sys
import unittest
from pathlib import Path
import numpy as np
from hybrid import hybrid, compose
from common import read, write
from detectors import prepare, residuals, MINIMUM, TARGETS
from measure import score
from experiment import fresh_labels, stream_seeds, advantage

ROOT = Path(__file__).resolve().parent


def synthetic(n=700):
    values = dict(coolant_c=90., stft_pct=0., ltft_pct=0., module_voltage_v=14.1,
                  maf_g_s=16., rpm=2000., throttle_pct=20., iat_c=35., map_kpa=50.,
                  baro_kpa=100., fuel_closed_loop=True, ambient_c=20., electrical_load=0)
    return [{'t': t, 'values': dict(values), 'captured': dict.fromkeys(values, t)} for t in range(n)]


class HybridTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = read(ROOT / 'inputs/settings.json')
        cls.model = read(ROOT / 'inputs/detector-parameters.json')

    def test_routes_only_selected_indicators_and_preserves_event_boundaries(self):
        frames = prepare(synthetic(), self.settings)
        def prediction(offset):
            return {'events': [dict(indicator=g, start_s=offset+i, last_alarm_s=offset+i+60) for i,g in enumerate(MINIMUM)],
                    'coverage_seconds': dict.fromkeys(MINIMUM, 700)}
        threshold, ewma = prediction(100), prediction(200)
        before = copy.deepcopy((threshold, ewma))
        out = compose(frames, threshold, ewma, np.zeros((700, 5)))
        self.assertEqual(out['events'], threshold['events'][:3] + ewma['events'][3:])
        self.assertEqual((threshold, ewma), before)
        self.assertEqual(out['decision'], 'ANOMALY')

    def test_actual_threshold_and_ewma_persistence_are_not_backdated(self):
        raw = synthetic(160)
        for row in raw[40:]:
            row['values']['module_voltage_v'] = 11
            row['values']['maf_g_s'] = 50
        r = np.zeros((160, 5)); r[40:, 0] = 100; r[40:, 4] = 10
        out = hybrid(prepare(raw, self.settings), self.model, r)
        # EWMA r=10 crosses h=4 on its 26th update, then requires 30 crossings.
        self.assertEqual([(e['indicator'], e['start_s']) for e in out['events']], [('voltage',69), ('airflow',94)])

    def test_all_four_missing_indicator_cases_abstain(self):
        for signal, group in [('coolant_c','coolant'), ('fuel_closed_loop','fuel_trims'),
                              ('module_voltage_v','voltage'), ('maf_g_s','airflow')]:
            raw = synthetic()
            for row in raw: row['values'][signal] = None
            frames = prepare(raw, self.settings)
            r = residuals(frames, self.model)
            r[np.isfinite(r)] = 0
            out = hybrid(frames, self.model, r)
            self.assertEqual(out['coverage_seconds'][group], 0)
            self.assertEqual(out['decision'], 'INSUFFICIENT_EVIDENCE')

    def test_unsupported_airflow_model_cannot_borrow_threshold_coverage(self):
        frames = prepare(synthetic(), self.settings)
        model = copy.deepcopy(self.model); model['models']['log_maf']['regimes'] = {}
        out = hybrid(frames, model)
        self.assertEqual(out['coverage_seconds']['airflow'], 0)
        self.assertEqual(out['decision'], 'INSUFFICIENT_EVIDENCE')

    def test_discarded_evidence_cannot_authorize_healthy_or_exposure(self):
        frames = prepare(synthetic(2), self.settings)
        for f in frames: f['eligible'] = dict.fromkeys(MINIMUM, False)
        threshold = {'events': [], 'coverage_seconds': dict.fromkeys(MINIMUM, 0), 'eligible_any': [True, True]}
        threshold['coverage_seconds']['airflow'] = 1000
        ewma = {'events': [{'indicator':'coolant','start_s':0,'last_alarm_s':1}], 'coverage_seconds': dict.fromkeys(MINIMUM, 1000), 'eligible_any': [True, True]}
        ewma['coverage_seconds']['airflow'] = 0
        out = compose(frames, threshold, ewma, np.full((2, 5), np.nan))
        self.assertEqual(out['decision'], 'INSUFFICIENT_EVIDENCE')
        self.assertEqual(out['eligible_any'], [False, False])
        self.assertEqual(out['events'], [])

    def test_future_changes_do_not_change_prefix_decisions(self):
        original = synthetic()
        changed = copy.deepcopy(original)
        for row in changed[350:]:
            row['values']['maf_g_s'] = 120
            row['values']['module_voltage_v'] = 11
        prefix = prepare(original[:350], self.settings)
        full = prepare(changed, self.settings)
        self.assertEqual(prefix, full[:350])
        # Legacy matrix arithmetic may differ by rounding with batch length.
        np.testing.assert_allclose(residuals(prefix, self.model), residuals(full, self.model)[:350], rtol=0, atol=1e-12, equal_nan=True)
        a, b = hybrid(prefix,self.model), hybrid(full,self.model)
        self.assertEqual(a['eligible_any'], b['eligible_any'][:350])
        self.assertEqual([(e['indicator'],e['start_s']) for e in a['events']],
                         [(e['indicator'],e['start_s']) for e in b['events'] if e['start_s'] < 350])

    def test_fresh_families_seeds_and_balanced_design(self):
        plan = read(ROOT / 'inputs/generator-plan.json'); labels = fresh_labels(plan)
        self.assertEqual(labels, fresh_labels(plan))
        self.assertEqual(len(labels),120)
        self.assertEqual(len({x['family_id'] for x in labels}),24)
        self.assertFalse({x['family_id'] for x in labels} & {x['family_id'] for x in plan['ground_truth']})
        self.assertFalse(stream_seeds(plan,labels) & stream_seeds(plan,plan['ground_truth']))
        for family in {x['family_id'] for x in labels}:
            self.assertEqual(len({x['class'] for x in labels if x['family_id']==family}),5)
        for cls in ['gradual_degradation','abrupt_abnormal']:
            for axis in MINIMUM:
                self.assertEqual(sum(x['class']==cls and x['fault_axis']==axis for x in labels),6)

    def test_criterion_requires_every_condition_and_strict_recall_gain(self):
        def row(n=40, fp=0, abstain=24):
            return {'overall':dict(detected=n,false_alarm_trips=fp,correct_abstentions=abstain),
                    'by_class':{c:dict(false_alarm_trips=fp) for c in ['normal','benign_unusual']}}
        self.assertTrue(advantage(dict(threshold=row(),hybrid=row(41)))['hybrid_advantage_demonstrated'])
        for hybrid_result in [row(40),row(41,1),row(41,0,23)]:
            self.assertFalse(advantage(dict(threshold=row(),hybrid=hybrid_result))['hybrid_advantage_demonstrated'])

    def test_abstained_anomaly_is_missed_and_preonset_is_not_credited(self):
        label = dict(trip_id='unit',family_id='unit',partition='test',**{'class':'gradual_degradation'},fault_axis='airflow',onset_s=100,reference_s=640)
        prediction = dict(decision='INSUFFICIENT_EVIDENCE',events=[],coverage_seconds={},eligible_any=[True]*700)
        self.assertTrue(score(label,prediction)['missed'])
        prediction.update(decision='ANOMALY',events=[dict(indicator='airflow',start_s=90,last_alarm_s=650)])
        self.assertTrue(score(label,prediction)['missed'])
        self.assertIsNone(score(label,prediction)['lead_s'])


if __name__ == '__main__':
    assert not (ROOT / 'seals/FREEZE.json').exists(), 'Rerun with unittest in a fresh copy; preserve frozen logs'
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(HybridTests))
    (ROOT / 'results/tests.log').write_text(log.getvalue(),encoding='utf-8')
    write(ROOT / 'results/tests.json',dict(run=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),successful=result.wasSuccessful()))
    print(log.getvalue())
    sys.exit(0 if result.wasSuccessful() else 1)
