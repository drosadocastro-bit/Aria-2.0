# MVE-002: targeted hybrid detector results

**The hybrid met the frozen experimental advantage criterion on this fresh synthetic dataset.** It recovered three gradual-airflow anomalies missed by thresholds, without increasing normal/benign false-alarm trips or reducing correct insufficient-evidence abstention. This is a finite-sample result, not a statistically established population advantage or validated predictive maintenance.

| Method | Detected /48 | Missed | Normal false-alarm trips /24 | Benign false-alarm trips /24 | Correct insufficient abstentions /24 |
|---|---:|---:|---:|---:|---:|
| Fixed thresholds | 45 | 3 | 0 | 0 | 24 |
| Original EWMA | 48 | 0 | 0 | 9 | 23 |
| Hybrid | 48 | 0 | 0 | 0 | 24 |

All three methods detected all 12 coolant, 12 fuel-trim and 12 voltage anomalies. Airflow detections were 9/12 for thresholds and 12/12 for both other methods. EWMA's nine negative-trip false alarms were coolant alarms. No method incorrectly abstained on a normal, benign or abnormal trip; EWMA issued ANOMALY on one insufficient-evidence trip. No method gave a healthy verdict on an insufficient-evidence trip.

The hybrid still produced **one pre-onset alarm episode and three wrong-indicator episodes on abnormal trips**; these categories can overlap. They received no correct-detection credit. Thresholds produced neither; EWMA produced four and eight respectively. The criterion concerns negative-trip false alarms, so it does not erase these additional errors.

| Method | Gradual detections /24 | Gradual median delay / lead | Abrupt detections /24 | Abrupt median delay / lead |
|---|---:|---:|---:|---:|
| Thresholds | 21 | 839 s / −299 s | 24 | 29 s / −29 s |
| EWMA | 24 | 524.5 s / +15.5 s | 24 | 53.5 s / −53.5 s |
| Hybrid | 24 | 787 s / −247 s | 24 | 35.5 s / −35.5 s |

Lead is relative to the generator's reference, not real failure. Timing conditions on detected events; the three threshold misses remain censored. On the 21 gradual trips detected by both thresholds and hybrid, the paired median lead difference was **0 s**. The changed overall timing distribution is not evidence of universally earlier detection.

The recall gain was **6.25 percentage points**, with a paired family-cluster bootstrap 95% interval of **0–14.58 points** (2,000 resamples of all five trips within each of 24 families). This interval includes zero. Observed zero false-alarm differences and perfect abstention yield degenerate bootstrap intervals; they do not establish zero population uncertainty.

## What was frozen and reused

The original MVE-IMP-001 results were exploratory evidence for selecting this hypothesis, never independent validation. `hybrid.py` selects threshold events and evidence for coolant/fuel/voltage and frozen EWMA events and evidence for airflow. Persistence, event timestamps, coalescing, quality gates and per-indicator coverage requirements are unchanged. Unsupported/missing airflow model evidence cannot borrow threshold coverage. Existing alarm-over-insufficiency precedence is preserved.

The original generator, detectors and scoring/aggregation modules were copied byte-for-byte. The original normal-only fit and EWMA alpha 0.02 / h 4 were reused without fitting or selection. Configuration, criterion, code and tests were frozen **before** new telemetry generation. The criterion required strictly higher recall versus thresholds, no worse negative false-alarm counts overall or in either negative class, and no worse correct insufficient abstention.

The fresh set contains 120 complete 30-minute trips: 24 new families, one trip per class per family, 216,000 rows. The balanced scenario/axis/sign schedule is reused, but all family/trip identities and named random streams are new; applicable onsets and amplitudes were redrawn. All 5,544 checked named stream seeds are disjoint from the original experiment. No original trajectory was reused. These are fresh draws from the same synthetic assumptions, not a new physical population.

## Verification and reproduction

Nine focused tests pass. They cover indicator routing, real persistence, missing/unsupported evidence, rejected evidence sources, causal prefix decisions, family/seed separation and the comparison criterion. The first run had one numerical-equality failure: unchanged legacy matrix arithmetic differed by at most 8×10⁻¹⁵ with batch length. Its raw failure is preserved. Residual comparison now uses absolute tolerance 10⁻¹²; feature/evidence/event-start checks remain exact. No detector correction or held-out retuning followed.

Evaluation ran once in 28.62 s on CPython 3.13.7, NumPy 2.2.6, Windows 11. All 120 hybrid event lists and coverage records exactly match their selected parent components. All 253 accepted baseline files, the original experiment/package and sealed TDB research remain unchanged. TDB acceptance, implementation and 984 evaluations remain deferred.

[Full results](results/RESULTS.json) · [class comparison CSV](results/comparison.csv) · [frozen criterion](config.json) · [initial test failure](results/initial-numerical-precision-failure.txt).

P1C-R1-G01 remains OPEN. No physical vehicle access, OBD connection/write, live inference or real credential access occurred. This remains synthetic anomaly-detection research.

[Reproduce this experiment](../README.md). The public copy contains selected outputs. The original evidence remains in its sealed local archive.
