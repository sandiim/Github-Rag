import { useState } from "react";
import { Info } from "lucide-react";
import type { AgentAvailability, Citation, Message, ModelAvailability, Repository, RequestedMode } from "../../types/api";
import { ChatComposer } from "./ChatComposer";
import { MessageList, type StreamingState } from "./MessageList";

const modelLabels: Record<string, string> = {
  "github-rag-llama3.1:8k": "Llama 3.1 8B",
  "github-rag-qwen:8k": "Qwen 27B",
};

export function ChatPanel({ repository, messages, streaming, conversationLoading = false, onSend, onClear, onRebuild, onCitationClick, mode = "traditional", availability, onModeChange,
  models, modelCheckFailed, onCheckAvailability, onStop }: {
  repository: Repository | null;
  messages: Message[];
  streaming?: StreamingState | null;
  conversationLoading?: boolean;
  mode?: RequestedMode;
  availability?: AgentAvailability | null;
  models?: ModelAvailability | null;
  modelCheckFailed?: boolean;
  onModeChange?: (mode: RequestedMode) => void;
  onCheckAvailability?: () => void;
  onStop?: () => void;
  onSend: (question: string) => Promise<void>;
  onClear: () => void;
  onRebuild: () => Promise<void>;
  onCitationClick: (citation: Citation) => void;
}) {
  const [showJumpToBottom, setShowJumpToBottom] = useState(false);
  const activeModel = models?.[mode];
  const fallbackModel = models?.traditional;
  const activeModelLabel = activeModel && modelLabels[activeModel.model];

  const jumpToBottom = () => {
    const viewport = document.querySelector(".messages-viewport");
    viewport?.scrollTo({ top: viewport.scrollHeight, behavior: "smooth" });
    setShowJumpToBottom(false);
  };

  if (!repository) return (
    <main className="empty-state">
      <div className="empty-state-content">
        <h2>Select a repository</h2>
        <div className="empty-state-grid">
          <div className="empty-state-card">
            <div className="card-icon">📂</div>
            <h3>Add Repository</h3>
            <p>Connect a GitHub repository to begin indexing your codebase.</p>
          </div>
          <div className="empty-state-card">
            <div className="card-icon">💬</div>
            <h3>Ask Questions</h3>
            <p>Ask about architecture, logic, or specific implementation details.</p>
          </div>
          <div className="empty-state-card">
            <div className="card-icon">🔍</div>
            <h3>Verify Sources</h3>
            <p>Every answer includes pinned citations to the exact lines of code.</p>
          </div>
        </div>
      </div>
    </main>
  );

  const job = repository.ingestion;
  const isBusy = job?.state === "queued" || job?.state === "running";
  const rebuildLabel = job?.state === "queued" 
    ? "Queued · Waiting..." 
    : job?.state === "running" 
    ? `${job.stage ?? "Indexing"}...` 
    : "Rebuild Index";

  const busy = Boolean(streaming);
  const retryConnection = mode === "agent" && repository.status === "ready" &&
    availability?.available === false &&
    ["mcp_unavailable", "mcp_connection_error", "mcp_timeout", "availability_request_failed"]
      .includes(availability.reason ?? "");
  const retryModelCheck = !retryConnection && (activeModel?.available === false || modelCheckFailed);
  const availabilityMessage = repository.status !== "ready" ? "Agentic RAG needs an active repository index." :
    !availability ? "Checking agent availability…" :
    availability.available ? "Agent available" :
    availability.reason === "repository_not_allowlisted" ? "Repository is outside the MCP allowlist." :
    availability.reason === "repository_not_ready" ? "Agentic RAG needs an active repository index." :
    availability.reason === "repository_not_found" ? "This repository is no longer available." :
    availability.reason === "mcp_timeout" ? "The MCP connection check timed out." :
    availability.reason === "availability_request_failed" ? "The API could not check agent availability." :
    "MCP is unavailable. Traditional RAG is still available.";

  return (
    <main className="chat-panel-wrapper">
      <header className="chat-header">
        <div className="chat-header-main">
          <div className="header-info">
            <h2 title={repository.name}>{repository.name}</h2>
            <span className={`status-badge ${repository.status}`}>{repository.status}</span>
          </div>
          <div className="header-actions">
            {onModeChange && <div className="rag-modes" role="group" aria-label="Retrieval mode">
              <button type="button" aria-pressed={mode === "traditional"}
                onClick={() => { if (mode !== "traditional") onModeChange("traditional"); }}>Traditional RAG</button>
              <button type="button" aria-pressed={mode === "agent"} disabled={busy}
                onClick={() => { if (mode !== "agent") onModeChange("agent"); }}>Agentic RAG</button>
            </div>}
            <div className="repository-actions">
              <button type="button" className="rebuild-chat-btn" onClick={onRebuild} disabled={isBusy}>
                {rebuildLabel}
              </button>
              <button type="button" className="clear-chat-btn" onClick={onClear} disabled={busy} title="Clear conversation">
                Clear Chat
              </button>
            </div>
          </div>
        </div>
        {onModeChange && <div className="chat-model-status">
          <span role="status" className="chat-model-label">{activeModel ? <>
            <strong>{activeModelLabel ?? activeModel.model}</strong>
            {activeModelLabel && " · 8K context"}
            {mode === "agent" && fallbackModel &&
              <> · Fallback: {modelLabels[fallbackModel.model] ?? fallbackModel.model}
                {!fallbackModel.available && " (unavailable)"}</>}
            {" · "}{activeModel.available ? "Installed" :
              activeModel.reason === "model_missing" ? "Model unavailable" : "Ollama unreachable"}
          </> : modelCheckFailed ? "Could not check model availability." : "Checking model availability…"}</span>
          {activeModel?.model === "github-rag-qwen:8k" && <span className="model-latency-info"
            role="img" aria-label="Higher local inference latency" title="Qwen can take longer to load and answer locally.">
            <Info size={14} aria-hidden="true" />
          </span>}
          {mode === "agent" && <span role="status" className="chat-agent-status"
            data-available={repository.status === "ready" && availability?.available === true}>
            {availabilityMessage}
          </span>}
          {!busy && retryConnection && <button type="button" onClick={onCheckAvailability}>Retry Connection</button>}
          {!busy && retryModelCheck && <button type="button" onClick={onCheckAvailability}>Retry Model Check</button>}
          {streaming?.agentEvents && <button type="button" onClick={onStop}>Stop generation</button>}
        </div>}
      </header>

      <div className="chat-body">
        <MessageList
          messages={messages}
          streaming={streaming}
          onScrollToBottom={setShowJumpToBottom}
          onCitationClick={onCitationClick}
        />
        {showJumpToBottom && (
          <button className="jump-to-bottom-floating" onClick={jumpToBottom}>
            <span className="jump-icon">↓</span> Jump to latest
          </button>
        )}
      </div>
      
      <ChatComposer 
        disabled={busy || conversationLoading}
        submitBlocked={repository.status !== "ready" || activeModel?.available === false ||
          (mode === "agent" && !availability?.available)}
        onSend={onSend} 
      />
    </main>
  );
}
