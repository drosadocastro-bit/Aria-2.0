# Settlement decision contract · revision 6

Nova Labs Research · 1 December 2026 · Offline candidate specification

The locally authorized request is a completed text-only exchange with no tools or external resources. The post and credential reader are synthetic. This contract orders evidence after a committed handoff. Existing admission, revocation, deadline and model checks still apply.

| Order | Evidence | Funded caller and SESSION | Durable state and funds | Unfunded diagnostic |
|---|---|---|---|---|
| 1 · Structural rejection | Invalid envelope, lifecycle, model, final text, known counter structure, arithmetic or subset. | Typed invalid_response. Exclude both turn halves. | Dispatched, awaiting_evidence, full hold and zero spend. | Reject and exclude. |
| 2 · CONTRADICTORY | A validated visible answer under a valid zero submitted or returned output ceiling. Known output over either valid ceiling. Visible output exhausted by reasoning. Nonempty input with zero known input. A definite required tool invocation on the completed tool-free exchange. | Typed accounting_integrity. Exclude both halves from the next serialized request. | Dispatched, contradictory_usage, full hold and zero spend. | May return validated diagnostic text labeled contradictory_usage. Exclude both halves. |
| 3 · INSUFFICIENT | Missing, unpriced, malformed or unknown settlement evidence with an otherwise valid answer. Includes nonempty or malformed output-text annotations, an unverified tariff, unsupported selection policy or absent usage. | Return validated answer labeled insufficient_evidence. Normal SESSION policy may retain user and final text only. | Dispatched, insufficient_evidence, full hold and zero spend. | Return the same labeled answer and apply ordinary session policy. |
| 4 · ELIGIBLE | Affirmatively established priced profile and consistent usage, with compatible effective tools, program, tier, hosted activity, provenance and bounds. | Return eligible answer. Normal SESSION policy applies. | Settled once at the approved disjoint-token estimate. Release unused funds. | Return eligible diagnostic answer. |

A consumed durable grant always denies replay before a second synthetic credential read or post. A fresh approval or grant for a separately authorized follow-up is distinct from replay. Volatile funds follow the same monetary rules within their own budget. Exactly one decision controls both funded consumers.

## Evidence that survives missing usage

The decoder establishes at least one nonblank visible final answer. A validated zero ceiling permits zero output. These two facts suffice for contradiction, independently of usage, annotations or service tier. A positive ceiling or an omitted/null returned ceiling alone cannot prove a contradiction when usage is unknown. A malformed bound supplies no numeric proof. Total reported output includes reasoning. Character length supplies no token estimate.

## Returned selection policy

Explicit none, auto and the historical omission are compatible when every other requirement holds. Scalar required forces at least one invocation. Recognized direct selectors include a named function or custom tool, a labeled MCP server with an absent, null or nonblank tool name, and the pinned hosted type selectors: file_search, web_search_preview, computer, computer_use_preview, computer_use, web_search_preview_2025_03_11, image_generation and code_interpreter. These selectors contradict the completed tool-free exchange. A nonblank selector name or label is required where applicable. Existing forcing discriminators remain evidence even when unrelated extension properties are present.

A restricted allowed_tools object with mode required and a nonempty list of recognizable tool references expressly requires an invocation. Every reference must identify its tool coherently. The named, MCP and hosted references above are recognized, as are shell and apply_patch references inside the restricted list. The list of allowed tools is a set of references, never authority to execute. Malformed, empty or unknown lists, other modes and unsupported choices remain insufficient unless independent contradictory evidence exists. The pinned standalone shell and apply_patch descriptions condition their choice on executing a tool call. Their standalone selector is treated conservatively as insufficient. New selectors outside the pin remain unpriced. R5-N01 was a caller/history ambiguity with a full monetary hold.

The pin is the installed official openai 2.31.0 generated Responses schema. The public reference describes required mode and tool-choice types. Recognition only classifies a returned receipt. [OpenAI Responses reference](https://developers.openai.com/api/reference/resources/responses/methods/create)
