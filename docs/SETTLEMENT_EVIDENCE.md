# Offline settlement evidence contract

Nova Labs Research · ARIA-2.0-P1C-PREFLIGHT-001-R6-IMP · 1 December 2026

A dispatched request keeps its full reservation until the local classifier verifies the supported text-only pricing profile. The provider supplies evidence. Budget authority and the decision to release funds remain local.

Revision 6 applies structural rejection, semantic contradiction, insufficient evidence and affirmative eligibility, in that order. A visible final answer conflicts with a valid zero ceiling even when usage is missing. The adapter reduces annotations across the output tree, including earlier phases and opaque extensions, to a single plain-text pricing fact. This treatment applies to structured provenance. Ordinary visible text may itself contain a URL. The diagnostic semantic class CONTRADICTORY is exposed as contradictory_usage. [Decision precedence](R6-DECISION-PRECEDENCE-CONTRACT.md) · [Evidence preservation](R6-EVIDENCE-PRESERVATION-CONTRACT.md)

## Handoff and classification

The adapter checks explicit cloud selection and requires its fixed data-only replay pair. For a durable rehearsal, reserve worst-case funds before credential lookup and recheck the active approval and single-use grant at handoff. The volatile rehearsal has one owning loop and reserves immediately before its simulated post.

At handoff, compose the authorized request once, snapshot its transmitted output-token bound and make one bounded post. Decode the returned model, lifecycle, output and usage, then classify that reply against the actual request, transmitted bound and effective response fields. The adapter applies the result to both funded paths. Neither consumer accepts bare counters as settlement authority. The public fixture never supplies a real transport or credential.

| Disposition | Caller and session behavior | Funded effect |
|---|---|---|
| ELIGIBLE, reported as `eligible` | Return validated text. Normal session enrollment applies. | Settle the local integer estimate once and release the unused reserve. |
| INSUFFICIENT, reported as `insufficient_evidence` | Return otherwise validated final text with its uncertainty label. Normal session enrollment applies. | Retain the full reserve. The durable row remains dispatched and records the fixed reason. |
| CONTRADICTORY, recorded under the existing `contradictory_usage` code | Funded calls return typed `accounting_integrity`. Neither half enters session history. Unfunded replay may return diagnostic text and raw usage with the contradiction label. Neither half of that diagnostic turn enters later serialized context. | Retain the full reserve. A durable execution remains consumed and cannot initiate another read or post. |
| Structural validation failure | Return `invalid_response` and exclude the turn. | A committed handoff retains the full reserve with `awaiting_evidence` when no classification was committed. |

An expressly required or recognized forced call conflicts with this request and its completed, tool-free text output. An unrecognized choice cannot prove a priced profile. Omitted tool choice preserves the historical compatible projection. An omitted or null effective maximum supplies no extra ceiling. For numeric bounds, compare total reported output against each bound independently. Reasoning is already included. A larger returned value never grants permission to exceed the transmitted maximum. [Receipt consistency matrix](R6-RECEIPT-CONSISTENCY-MATRIX.md) · [OpenAI Responses contract](https://developers.openai.com/api/reference/resources/responses/methods/create)

## Persistence and authority

The ledger records only fixed dispositions, grant and approval references and local accounting amounts. The existing witnessed SQLite transactions, old-schema compatibility, revocation, expiry, one-shot transitions and crash recovery remain in force. An unresolved completion cannot restore spendable funds through the ordinary receipt path. A process interruption can leave a conservative outstanding reservation. Ambiguous charges require separately authorized reconciliation. The local witness and clock share the host trust domain.

P1C-R1-G01 is a mandatory live activation blocker. Before real spending, independently establish protected freshness, trusted time, a trusted credential/dispatch boundary, authorized project/model entitlement, actual prices and tier, provider-side spending controls and reconciliation, independently verified real broker/transport behavior and specific human first-request authorization. OpenShell qualification remains separate. All charges here use synthetic units. Phase 0 is frozen, Phase 1 awaits acceptance and live inference is unauthorized.
