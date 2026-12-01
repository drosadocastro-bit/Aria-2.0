# Architecture

The terminal passes ordinary operator text to `Runtime`. Runtime loads the packaged ARIA identity, evaluates configured capabilities, captures a session grant and serializes turns. Model output is displayed as text. Only operator input reaches the terminal command parser.

The provider receives a bounded request and returns a typed reply or failure. Runtime resolves session context at dispatch and checks the original generation before retaining a turn. OFF and shutdown clear volatile history. Persistent cognitive memory and provider-owned conversation continuity are outside the runtime profile.

The default fixture uses no credential. OpenAI request construction is exercised with synthetic inputs and mocked transport. The command line has no operational network transport. Configuration and response fields cannot grant external actions.

The music interface returns advice subject to a confidence floor. The vehicle interface classifies synthetic or supplied telemetry. Missing or stale information gives no driving authority. The technical interface permits sourced excerpts and abstention. Voice, autonomous retrieval, specialist execution and device actuation remain disabled.
