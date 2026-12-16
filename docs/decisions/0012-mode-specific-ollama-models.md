# Mode-specific Ollama models

- Status: Accepted
- Date: 2026-12-16
- Updates: ADR 0004 model routing and ADR 0010 execution reports.

## Decision

Traditional RAG uses the configured chat model for buffered and streaming answers. Agentic RAG uses the configured agent model for planning, correction, synthesis, and verification. A pre-persistence Traditional RAG fallback uses its own chat-model client for generation and any comparison check. Deterministic inventory and manifest paths keep their existing no-generation behavior.

`OLLAMA_CHAT_MODEL`, `OLLAMA_AGENT_MODEL`, and `OLLAMA_EMBEDDING_MODEL` override legacy `LLM_MODEL` and `EMBEDDING_MODEL` for their respective roles. The standard local settings select the existing Llama, Qwen, and Nomic aliases. Each client keeps its configured model for its lifetime. The Qwen alias sets `reasoning_effort: "none"` on chat-completion requests, including planning and verification.

Use Ollama's native residency and request queue. The application neither preloads models at startup nor sends forced-unload requests. Availability checks read the generation server's installed-model list and are independent of MCP authorization. An installed model can still fail to load or time out. Measure native Ollama load time separately from API invocation time. [Ollama lifecycle and concurrency](https://docs.ollama.com/faq)

Keep the existing graph and pre-persistence fallback boundary. Reports identify configured roles and annotate actual invocation events with the model, observed duration, and any provider-reported token counts. The legacy single model field remains readable in historical reports. A fallback report identifies the Llama route even if a local evidence gate skipped model generation. Its timeline distinguishes that case from an actual Llama invocation.

## Consequences

The browser selects a RAG mode and displays its configured model availability separately from repository MCP status. Llama remains usable when only Qwen is missing. Cold switches add latency, and Qwen load failures can trigger a real cross-model fallback. The application retains the established request deadlines and lets Ollama decide which models can remain resident.
