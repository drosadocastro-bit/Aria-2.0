# Synthetic vehicle-health experiment — comparative results

**READY_FOR_MVE_RESULTS_REVIEW.** The experiment completed without retuning on held-out data. EWMA found more injected anomalies and detected gradual changes earlier, but produced substantially more false alarms. It **did not satisfy the preregistered overall advantage criterion**.

## Held-out results

120 trips from 24 independent synthetic families; 24 trips per class. A detection requires a new qualified alarm in the injected indicator after onset. Abstained anomalies count as misses. Pre-onset alarms receive no detection or lead-time credit.

| Method | Detected /48 | Missed | Normal false-alarm trips /24 | Benign-unusual false-alarm trips /24 | Correct insufficient abstentions /24 |
|---|---:|---:|---:|---:|---:|
| Always NO_ANOMALY |0|48|0|0|0|
| Fixed thresholds |44|4|0|0|24|
| Context-conditioned EWMA |48|0|5|7|22|

No method incorrectly abstained on a normal, benign or abnormal trip. The always-NO_ANOMALY baseline falsely reassured on all 24 insufficient-evidence trips. Thresholds correctly abstained on all 24. EWMA incorrectly issued ANOMALY on two insufficient-evidence trips; it did not issue a false healthy verdict on them.

| Indicator | Threshold detections /12 | EWMA detections /12 |
|---|---:|---:|
| Coolant |12|12|
| Fuel trims |12|12|
| Module voltage |12|12|
| Airflow |8|12|

All four threshold misses involved airflow: three gradual and one abrupt. EWMA's 12 false-alarm negative trips comprised 11 with coolant alarms and one with an airflow alarm. It also produced three pre-onset alarm episodes and nine wrong-indicator alarm episodes on abnormal trips; these categories can overlap and are reported separately in the raw records.

## Timing and uncertainty

| Class / method | Detections | Median delay from injection | Median generator-relative lead |
|---|---:|---:|---:|
| Gradual / thresholds |21/24|850s|−310s|
| Gradual / EWMA |24/24|500s|+40s|
| Abrupt / thresholds |23/24|30s|−30s|
| Abrupt / EWMA |24/24|58.5s|−58.5s|

Positive lead means earlier than the generator's preregistered reference, **not earlier than a real vehicle failure**. Gradual reference is 60% of injected latent severity; abrupt reference is onset. Timing statistics condition on detections; the four threshold misses remain explicitly censored, never assigned zero delay.

On the 21 gradual trips detected by both methods, EWMA's median paired lead advantage was 397 s (IQR 282–460s). The paired family-cluster bootstrap 95% interval was294–453s. This paired subset excludes the three threshold misses, whose counts remain visible above. EWMA was slower on the median abrupt detection, so it is not uniformly faster.

Using 2,000 paired resamples of complete vehicle families, threshold overall recall was 91.7% with empirical 95% interval 83.3–97.9%; EWMA's negative-trip false-alarm rate was 25.0% with interval 12.5–37.5%. Perfect/zero observed rates produce degenerate percentile-bootstrap intervals in the machine results. Those are resampling limitations, **not proof of zero population uncertainty**. Only 24 test families and four normal training trips were available.

## Execution and preservation

- The approved plan SHA-256 matched `2f560966cc099170ffd119d6c8f8f99777352adf9ba3d6e240be4b4351b535a0` before implementation.
- Generated 20 tuning and 120 held-out trips: 252,000 rows, 1 Hz, 30 minutes each. Sealed both partitions and labels before detector development. All 140 telemetry byte hashes reproduced exactly afterward without replacing the sealed data.
- A process-level development guard denied held-out archive/label/full-plan reads and external process/network calls. Three intentional denied-read tests passed. This protects the provided workflow; it is not adversarial OS isolation or an independently blinded organizational study.
- Following the latest implementation instruction, healthy means/scales used **only four normal tuning trips**. This explicitly supersedes the plan's earlier normal-plus-benign fit pool; benign trips were used for false-alarm selection, not estimation. Four family-held-out tuning folds selected alpha 0.02 / h 4 from the original nine configurations. Tuning itself had 5/8 negative trips alarmed; that result was preserved.
- Frozen code, coefficients, scales and parameters preceded the held-out evaluation. The 120 trips were evaluated once with three methods, with no fitting or retuning. Evaluation completed in 26.78 s; all locked files remained unchanged. A separate normal-only refit reproduced the frozen coefficients/scales exactly without repeating selection or reading held-out data.
- All 13 focused automated tests passed: 3 generator and 10 detector/evaluation tests. They cover reproducibility, separation, actual temporal persistence, causal prefix invariance, normal-only fitting, held-out access denial, stale/missing/future timestamps, abstained misses, pre-onset exclusion, episode coalescing and family bootstrap grouping.
- All 253 accepted baseline file hashes and the sealed TDB archive were reverified unchanged. TDB acceptance, implementation and 984 planned evaluations remain deferred. P1C-R1-G01 remains OPEN.

## What this demonstrates

The implementation can reproduce and compare offline contextual anomaly detectors, distinguish unavailable evidence and quantify the sensitivity/false-alarm trade-off. On this generator, the frozen threshold baseline was much quieter; the EWMA model's additional sensitivity came with unacceptable performance under its own no-worse-false-alarm comparison criterion. The current conditional model did not generalize reliably to all held-out normal/benign thermal trajectories. No post-test correction or expanded parameter search was performed.

This is a balanced, deliberately perturbed synthetic benchmark with shared generator assumptions, restricted non-boost operation and no real telemetry. It does not establish predictive maintenance, component diagnosis, remaining life, production readiness or performance on a real VW GTI.

Preservation evidence: the original local baseline and locked-file checks.

Machine-readable detail: [RESULTS.json](results/RESULTS.json), [comparison.csv](results/comparison.csv). Representative plots were selected by the first matching trip ID, not by best appearance: [successful EWMA detection](results/plots/ewma-success.png), [threshold miss](results/plots/threshold-miss.png), [normal false alarm](results/plots/ewma-normal_false_alarm.png). No EWMA miss plot exists because none occurred; that absence is recorded, not replaced with an invented case.

No OBD connection, real credentials, live inference, physical vehicle access/control or accepted-source modification occurred. This result authorizes none of those actions.

[Reproduce this experiment](../README.md). The public copy contains selected outputs. The original evidence remains in its sealed local archive.
