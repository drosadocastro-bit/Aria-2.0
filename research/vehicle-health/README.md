# Synthetic vehicle health intelligence

These experiments compare advisory anomaly detection on synthetic coolant, fuel trim, module voltage and airflow telemetry. The generator models a limited non-boost operating envelope. Real vehicle performance and predictive maintenance remain unvalidated.

- [MVE-001 comparative report](mve-001/REPORT.md) and [machine-readable results](mve-001/results/RESULTS.json). EWMA detected 48/48 anomalies versus 44/48 for fixed thresholds and failed its advantage criterion after alarming on 12/48 normal or benign trips. These results motivated the hybrid hypothesis.
- [MVE-002 comparative report](mve-002/REPORT.md) and [machine-readable results](mve-002/results/RESULTS.json). The hybrid routes coolant, fuel trims and voltage to thresholds and airflow to frozen EWMA. It detected 48/48 anomalies versus 45/48 for thresholds, with zero normal or benign false-alarm trips and 24/24 correct insufficient-evidence abstentions. The 95% family-cluster interval for its 6.25 percentage-point recall gain was 0–14.58 points. The report includes its one pre-onset alarm and three wrong-indicator alarms.
- MVE-001 plots from the recorded run show a [successful detection](mve-001/results/plots/ewma-success.png), [missed anomaly](mve-001/results/plots/threshold-miss.png) and [false alarm](mve-001/results/plots/ewma-normal_false_alarm.png).

## Reproduce the comparisons

Use CPython 3.13.7 and the pinned research dependencies. From the repository root, run the following commands in a Python virtual environment on Windows or Ubuntu.

```sh
python -m pip install -r research/vehicle-health/requirements.txt
python -B -X utf8 research/vehicle-health/reproduce.py --full
```

Omit `--full` to run only the 13 MVE-001 and nine MVE-002 focused tests. The full run regenerates 20 tuning and 120 test trips for MVE-001 and 120 fresh test trips for MVE-002. It compares trip hashes, metrics, criteria and confidence intervals with the published results. It stages both historical layouts in a temporary directory using one shared copy of the generator, detector, model and evaluator. The replay loads the frozen model. The MVE-001 tuning script is also included to document how that model was fitted using normal tuning observations.

The [frozen MVE-001 plan](MVE-FROZEN-PLAN.json) and [MVE-002 criterion](mve-002/config.json) retain the original inputs. The [initial numerical-precision test failure](mve-002/results/initial-numerical-precision-failure.txt) retains the original assertion and discrepancy with machine paths removed. The final test uses a numeric residual tolerance and exact feature, evidence mask and event start comparisons. The dataset manifests record the original archive hashes and per-trip hashes. ZIP packaging and JSON newline conventions may vary by platform. The replay compares the individual telemetry payloads and decoded results.

## Project-Aria attribution

The research used Project-Aria's OBD integration as a reference for signal selection, units and handling missing readings. The synthetic generator and detectors contain no code copied from that integration. See the [pinned Project-Aria source](https://github.com/drosadocastro-bit/Project-Aria/blob/8af603793234de48f04140ab95414d7e4e23d4f3/core/obd_integration.py) and the repository's [existing third-party notice](../../docs/THIRD_PARTY.md).

P1C-R1-G01 remains open. Any future passive telemetry acquisition requires separate authorization.
