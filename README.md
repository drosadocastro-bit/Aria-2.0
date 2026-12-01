# ARIA 2.0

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
