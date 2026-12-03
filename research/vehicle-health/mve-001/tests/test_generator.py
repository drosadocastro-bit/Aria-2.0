import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import unittest
from common import PLAN, read
from generate_trips import trip, encoded_trip

class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = read(PLAN)
        # Pre-generation specification checks, not detector development.
        cls.label = next(x for x in cls.plan['ground_truth'] if x['partition'] == 'tuning' and x['class'] == 'normal')

    def test_reproducible_and_no_oracle_columns(self):
        a = encoded_trip(self.plan, self.label)
        self.assertEqual(a, encoded_trip(self.plan, self.label))
        for row in trip(self.plan, self.label):
            self.assertEqual(set(row), {'t', 'values', 'captured'})
            self.assertTrue(all(t <= row['t'] for t in row['captured'].values()))

    def test_missing_and_stale_interventions(self):
        for scenario, field in [('missing_maf', 'maf_g_s'), ('missing_map', 'map_kpa'), ('missing_fuel_status', 'fuel_closed_loop')]:
            label = dict(self.label, scenario=scenario)
            self.assertTrue(all(x['values'][field] is None for x in trip(self.plan, label)))
        stale = list(trip(self.plan, dict(self.label, scenario='stale_voltage')))
        self.assertTrue(all(x['t'] - x['captured']['module_voltage_v'] == 10 for x in stale))

    def test_full_family_separation_and_counts(self):
        truth = self.plan['ground_truth']
        a = {x['family_id'] for x in truth if x['partition'] == 'tuning'}
        b = {x['family_id'] for x in truth if x['partition'] == 'test'}
        self.assertFalse(a & b)
        self.assertEqual((len(a), len(b)), (4, 24))
        self.assertEqual(len({x['trip_id'] for x in truth}), 140)

if __name__ == '__main__':
    unittest.main()
