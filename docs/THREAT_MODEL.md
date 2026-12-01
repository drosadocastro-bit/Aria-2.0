# Threat model

| Boundary | Offline control | Residual exposure |
|---|---|---|
| Provider output and operator commands | Only operator input reaches the command parser. Returned text and selection metadata grant no execution authority. | Host code and display clients are trusted. |
| Session privacy | New sessions start OFF. A generation grant controls retention across queued turns, mode changes and shutdown. | Callers can retain their own copies. Clearing RAM history cannot recall a payload already handed off. |
| Credentials and transport | The default fixture requires no secret. Provider tests use instrumented local mocks with bounded payloads and deadlines. | Production secret handling, account access, network enforcement and real diagnostics need independent qualification. |
| Vehicle and other external actions | The action allowlist is empty. Vehicle observations are advisory. | Sensor authenticity, safety and operation on real hardware have not been validated. |
| Upstream source | The component manifest records selection, upstream commits and blob hashes. The sole adaptation carries its MIT notice. | Upstream material outside the selected license scope requires a separate rights determination. |

The regression harness checks Python I/O events in a cooperative process. On Windows it permits the interpreter’s loopback event-loop wakeup. An untrusted interpreter or administrator is outside this boundary. See [documentation corrections](ERRATA.md).

## Spending authority

P1C-R1-G01 remains OPEN and mandatory before live activation. Restoring both a ledger and its local witness together can restore obsolete authority. A trusted time source, independently protected freshness and an enforced dispatch boundary are required. Local accounting cannot enforce a provider-side cap. The replay-only session uses synthetic charges, exact grant identity and full holds for unresolved receipts. [Technical debt and live gates](TECHNICAL_DEBT.md)
