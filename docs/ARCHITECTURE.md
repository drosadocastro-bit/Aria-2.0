# Architecture

The terminal passes ordinary operator text to `Runtime`. Runtime loads the packaged ARIA identity, evaluates configured capabilities, captures a session grant and serializes turns. Model output is displayed as text. Only operator input reaches the terminal command parser.

The provider receives a bounded request and returns a typed reply or failure. Runtime resolves session context at dispatch and checks the original generation before retaining a turn. OFF and shutdown clear volatile history. Persistent cognitive memory and provider-owned conversation continuity are outside the runtime profile.

The default fixture uses no credential. OpenAI request construction is exercised with synthetic inputs and mocked transport. The command line has no operational network transport. Configuration and response fields cannot grant external actions.

The music interface returns advice subject to a confidence floor. The vehicle interface classifies synthetic or supplied telemetry. Missing or stale information gives no driving authority. The technical interface permits sourced excerpts and abstention. Voice, autonomous retrieval, specialist execution and device actuation remain disabled.

## Accounted replay

The accepted Phase 1C simulation binds an exact local replay object, an explicitly configured provider and, for durable accounting, an approval and single-use execution grant. The adapter records the submitted bound and validates the response, model, usage, effective settings and pricing provenance. Structural failures come first, followed by contradictions, insufficiency and eligibility. Eligible receipts settle once at the synthetic rate. A contradiction retains the reservation and excludes the turn from subsequent input. An otherwise valid insufficient answer can contribute ordinary text under SESSION while the entire reserve stays held.

The ledger persists synthetic spending authority separately from conversational memory. A consumed grant denies replay before another synthetic read or post. See the [settlement contract](SETTLEMENT_EVIDENCE.md) and [decision precedence](R6-DECISION-PRECEDENCE-CONTRACT.md).
