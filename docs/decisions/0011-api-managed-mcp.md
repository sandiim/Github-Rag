# Manage repository MCP inside the API

- Status: Accepted
- Updates ADR 0008 and the lifecycle decision in ADR 0010.

## Options considered

| Option | Implications |
| --- | --- |
| Docker Compose MCP service | Compose can supervise the process. A separate network hop, API and Ollama routing, and an authorization policy that updates as indexes change are still needed. |
| API-managed subprocess | Can preserve the loopback transport. Process ownership, port conflicts, restart supervision, and shutdown across workers add complexity. |
| Central standalone MCP service | Useful for multiple trusted consumers. It would need an authenticated interface, deployment ownership, and a dynamic authorization source. |
| MCP SDK in-memory transport owned by the API | Uses the existing MCP adapters and tool schemas without starting a listener or subprocess. The database and the API already provide the necessary repository scope. |

## Decision

Default to MCP_MODE=managed. The API initializes one MCP adapter, engine, and model clients per application lifespan on first agent use. Each agent request opens and closes its own in-memory SDK session. Shutdown closes the API-owned clients and engine. The availability endpoint opens an independent short-lived MCP session to check the selected repository. A failed session can be retried without restarting the API.

The managed allowlist is the set of backend repository records with both an active index version and an active commit. The MCP server checks that database state on each availability check and tool invocation. An explicit MCP_ALLOWED_REPOSITORY_IDS list further restricts the managed allowlist if configured. The browser supplies no allowlist, transport address, or policy. The backend also binds the MCP client to the validated route UUID for each run. A tool call with a different UUID fails before dispatch.

Keep the standalone loopback CLI with its mandatory operator allowlist. Use MCP_MODE=external to opt the API into that transport. Both agent POST routes enforce the authorization check. External service downtime is visible in the availability endpoint, and the next check uses a fresh connection after a restart. Both transports keep the existing repository tools, path validation, snapshot checks, citations, and four-tool budget.

## Boundaries

The app remains a single-user local application. Database eligibility is a service policy, not a multi-user entitlement system. Managed mode does not expose a browser-facing MCP listener or provide a separate process failure boundary. The API process owns recovery from a process restart. An optional explicit list remains a deliberate operator restriction that must be updated when its policy changes.
