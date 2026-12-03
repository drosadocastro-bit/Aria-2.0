# ARIA 2.0

**Intelligence with Bounded Authority**

Nova Labs Research · Governed Edge Agentic AI

*Six dimensions of governance. One cognitive identity. No implicit authority.*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/governance-dashboard-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/governance-dashboard-light.svg">
  <img src="docs/assets/governance-dashboard-light.svg" alt="ARIA 2.0 governance dashboard: cognitive, authority, resource, temporal, spatial and trusted execution. Bounded offline milestones are accepted; trusted execution remains open. Live inference and vehicle operation are not authorized. Full status and limits follow in the text tables." width="600">
</picture>

## Governance status

Status snapshot: **December 2, 2026**. Human acceptance covers the independently verified offline candidates and their recorded experimental limits. The edge results concern a separately preserved CPU-only, same-host synthetic prototype; the edge prototype is not included in this source tree. The published runtime uses fixtures and mocked transport.

| Dimension | Guiding question | Verified capability and current status | Qualification boundary |
|---|---|---|---|
| Cognitive Governance | What can ARIA remember? | Bounded volatile session memory, OFF by default; OFF and shutdown clear history. Verified offline. | Persistent cognitive memory and provider-owned conversational continuity remain disabled. |
| Authority Governance | What is ARIA authorized to do? | Explicit capability and execution grants; model output cannot grant tool authority. Verified offline. | Voice, autonomous retrieval, specialist execution and external actions remain disabled in the ARIA runtime. Synthetic edge fixtures grant no production authority. |
| Resource Governance | How much can ARIA consume? | Bounded requests and output, synthetic reservations, validated settlement evidence and consumed single-use grants. Accepted offline. | Real costs, account entitlement, effective pricing, provider controls and reconciliation remain unvalidated. |
| Temporal Governance | When is authority valid? | F01 accepted only for the measured synthetic clock sequence: expiration before actual reader entry yields zero reads and posts. | Physical-time preemption and revocation after the budget snapshot remain unresolved. Atomic real-time authorization is not established. |
| Spatial Governance | Where can ARIA operate? | F02 accepted only for ordinary-file storage boundaries in both recovered native AMD64 fixture roles: read-only root, ordinary writes under `/dev` denied, exactly 16 MiB scratch. | Separate device mounts remain usable. This establishes neither complete filesystem/kernel isolation nor OpenShell enforcement. |
| Trusted Execution | Who ultimately enforces authority? | **P1C-R1-G01 OPEN**: independent enforcement remains a mandatory live activation gate. | Protected freshness, trusted time, trusted credential and dispatch enforcement, entitlement, effective pricing, provider controls, reconciliation and separate human authorization are still required. |

### Historical offline verification

These are independently verified historical results from the accepted evidence, **not dynamic CI metrics or newly executed tests for this documentation change**. The fixture and broker totals belong to the separately preserved edge experiment.

| Suite | Historical result |
|---|---|
| Runtime regression | 113/113 |
| Active fixture tests | 21/21 |
| Independent broker controls | 17/17 |

| Lifecycle or authorization | Recorded status |
|---|---|
| PHASE_0 | FROZEN |
| PHASE_1C_OFFLINE | ACCEPTED_AND_FROZEN |
| EDGE_002A_OFFLINE | ACCEPTED_AND_FROZEN |
| P1C-R1-G01 | OPEN |
| LIVE_INFERENCE | NOT_AUTHORIZED |
| VEHICLE_OPERATION | NOT_AUTHORIZED |

| Qualification | Status |
|---|---|
| OpenShell enforcement | NOT_EXECUTED |
| Policy Prover | NOT_EXECUTED |
| Native ARM64 execution | NOT_EXECUTED |
| Physical Jetson qualification | NOT_EXECUTED |

The native fixture also retains read-write procfs, seccomp mode 0, shared namespaces, inherited host capture descriptors and broad Python interpreter network attribution. OpenShell scratch enforcement is unverified. The prototype is **not a qualified OpenShell deployment**. Offline acceptance does not waive the [live activation gates](docs/TECHNICAL_DEBT.md).

The limited EDGE-002A human acceptance and administrative freeze are recorded in private local evidence. The historical failures and versioned test expectations remain preserved. Public identity anchors (SHA-256):

- EDGE-002A closure package: `04367423cbdedfa80adfba46b739c73cf25a1253931c75659729dc416326e808`.
- Accepted 113-file R2 candidate: `20e363108ce0087764973946390ac4bb90af89fce7a3c39d609d889c014558f0`.

## Vehicle Health Intelligence

ARIA's [Vehicle Health Intelligence research](research/vehicle-health/README.md) compares anomaly detectors on reproducible synthetic telemetry. In [MVE-001](research/vehicle-health/mve-001/REPORT.md), EWMA failed the preregistered advantage criterion after increasing false alarms. In [MVE-002](research/vehicle-health/mve-002/REPORT.md), the hybrid met the frozen criterion on 120 fresh synthetic trips. Recall improved by **6.25 percentage points** over fixed thresholds, with a **95% family-cluster interval of 0–14.58 points**. The hybrid also produced one pre-onset alarm and three wrong-indicator alarms. Population superiority and real-world predictive maintenance remain unproven.

## Offline runtime

ARIA is Nova Labs Research’s provider-independent assistant. The terminal runs a deterministic text fixture. Session memory starts OFF. The operator can enable a bounded in-memory conversation and clear it at any time.

**This revision contains the offline provider integrity and resource governance. Live inference and vehicle operation are unauthorized and unvalidated.** The vehicle module classifies supplied samples for advisory use. It has no hardware connection.

## Try the fixture

From the repository root with Python 3.11 or later, run the command for your platform. The terminal and tests use the Python standard library. Python 3.13.7 is the configured CI interpreter.

| Task | Windows PowerShell | Linux |
|---|---|---|
| Start the offline terminal | `py -3.13 -E -s -B -m aria --config config/aria.toml` | `python3 -E -s -B -m aria --config config/aria.toml` |
| Run all 113 regression tests | `py -3.13 -I -B tools/check_offline.py` | `python3 -I -B tools/check_offline.py` |

Type a message, then use `/status` to inspect the provider and memory mode. `/memory session` enables bounded history, `/memory off` clears it, and `/quit` closes the session. The test command creates a temporary environment without pip, exercises fixture credentials and mocked provider responses, and checks the exact pass count and I/O tripwire.

## Review the boundaries

- [Architecture](docs/ARCHITECTURE.md) and [threat model](docs/THREAT_MODEL.md)
- [Technical debt](docs/TECHNICAL_DEBT.md), [documentation corrections](docs/ERRATA.md) and [development roadmap](docs/ROADMAP.md)
- [Component provenance](docs/COMPONENT_MANIFEST.json), [third-party notices](docs/THIRD_PARTY.md) and [security reporting](SECURITY.md)

The publication baseline for this revision is `898bd32b9791bcca5b0ebda70f97ace088cf875b739bfa9aed98ea7b4bc896fa` (SHA-256 of the accepted file set). The publication adds documentation, licensing and CI. The accepted source hash list and the publication changes are recorded in [the publication manifest](docs/PUBLICATION-MANIFEST.json).

Nova Labs Research’s original material is distributed under the [MIT License](LICENSE). The adapted Project-Aria confidence check retains its [upstream attribution and MIT notice](docs/THIRD_PARTY.md).
