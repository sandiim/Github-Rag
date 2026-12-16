# Agent streaming and execution reports

The default MCP lifecycle is updated by [ADR 0011](0011-api-managed-mcp.md).

- Status: Accepted
- Date: 2026-12-16
- Updates: ADR 0009 transport and frontend deferral. ADR 0008 remains the MCP boundary.

## Decision

Keep the existing bounded LangGraph and non-streaming POST route. Add an NDJSON stream over the same graph. The API fans out structured request events to the stream and retains a bounded report. Agent answer text is buffered until grounding, citation resolution, and commit succeed. Traditional chat retains its existing draft and citation checkpoint behavior.

Save the report in a nullable messages.execution JSON column in the same transaction as the assistant message and citations. Older rows have no report. Record latency available before commit in the durable report. The live complete event additionally carries the server duration after commit. Keeping these measurements distinct avoids claiming a post-commit duration inside the transaction.

The browser asks the API about availability for its selected repository. The API reads one MCP availability resource, and the new streaming request repeats that check using its own connection. The resource returns a single decision. The MCP process still owns an explicit operator-configured allowlist and checks it on every repository tool call. A known denial ends the new stream without persisting a turn. Connection failures during a request can use the pre-persistence fallback and identify it explicitly. Keep MCP startup under operator control.

The async response owns and cancels its agent producer. Synchronous generation already dispatched to a worker can finish after disconnect, but cancellation blocks commit if the worker has not crossed its commit guard. A commit already in progress can finish. The browser reconciles with saved history after a stop or uncertain completion.

## Consequences

The graph and four-call budget stay in one implementation. Execution reports include host-generated fields, counts, timings, error categories, and bounded numeric tool parameters. Queries, file paths from model arguments, raw results, secrets, and reasoning are excluded. Adding repositories to the MCP allowlist still requires a process restart. History can show metrics without replaying model or tool calls.

See [Phase 3.4 validation](../PHASE34_VALIDATION.md) for the wire format, duration definitions, and UAT steps.
