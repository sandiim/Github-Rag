import { useEffect, useState } from "react";
import type { Execution, ExecutionEvent } from "../../types/api";

const labels: Record<string, string> = {
  agent_request_start: "Request started",
  agent_snapshot_pinned: "Repository snapshot pinned",
  agent_mcp_discovered: "MCP tools discovered",
  agent_plan_start: "Planning",
  agent_decision: "Planner decision",
  agent_planner_correction: "Planner correction",
  agent_duplicate_rejected: "Repeated tool rejected",
  agent_host_recovery: "Host recovery",
  agent_followup_context: "Previous user topic loaded",
  agent_completion_ready: "Grounded answer ready",
  agent_comparison_check: "Comparison source check",
  agent_evidence_grounded: "Source spans verified",
  agent_structure_grounded: "Indexed directory metadata verified",
  manifest_evidence_grounded: "Indexed manifest evidence",
  agent_deterministic_answer: "Deterministic answer",
  agent_completion_skipped: "Model skipped due to insufficient evidence",
  agent_answer_start: "Generating answer",
  agent_fallback_start: "Falling back to Traditional RAG",
  agent_llm_invocation: "Model invocation",
  agent_request_complete: "Request finished",
  rag_request_start: "Request started",
  rag_retrieval: "Retrieved evidence",
  rag_first_answer_delta: "First draft text",
  rag_generation: "Answer generation",
  citation_validation: "Source citation validation",
};

const humanize = (value: string) => value.replaceAll("_", " ");
const milliseconds = (value: unknown) => typeof value === "number" ? value.toFixed(1) + " ms" : "Unavailable";
const modes = { traditional: "Traditional RAG", agent: "Agentic RAG", rag_fallback: "RAG fallback" };

function label(event: ExecutionEvent) {
  if (event.event === "agent_tool_execution") return String(event.tool) + " · " + event.status;
  return labels[event.event] ?? humanize(event.event);
}

function eventDetail(event: ExecutionEvent) {
  const values = [
    typeof event.model === "string" ? event.model : null,
    event.event === "agent_fallback_start" && typeof event.agent_model === "string"
      ? "Agent route " + event.agent_model : null,
    event.event === "agent_llm_invocation" ? event.status : null,
    typeof event.iteration === "number" ? "Iteration " + event.iteration : null,
    typeof event.attempt === "number" ? "Attempt " + event.attempt : null,
    ["agent_decision", "agent_host_recovery", "agent_duplicate_rejected"].includes(event.event)
      ? [event.tool, event.decision, event.selected_by].filter(Boolean).map(value => humanize(String(value))).join(" · ")
      : null,
    typeof event.remaining_tool_calls === "number" ? event.remaining_tool_calls + " tools left" : null,
    typeof event.remaining_planner_retries === "number" ? event.remaining_planner_retries + " corrections left" : null,
    typeof event.alternatives === "string" && event.alternatives ? "Alternatives: " + event.alternatives.split(",").join(", ") : null,
    typeof event.duration_ms === "number" ? milliseconds(event.duration_ms) : null,
    typeof event.result_count === "number" ? event.result_count + " results" : null,
    typeof event.evidence_count === "number" ? event.evidence_count + " spans" : null,
    typeof event.structure_count === "number" ? event.structure_count + " verified listings" : null,
    typeof event.manifest_count === "number" ? event.manifest_count + " manifests" : null,
    event.event === "agent_comparison_check" ? event.status : null,
    typeof event.method === "string" ? humanize(event.method) : null,
    typeof event.citation_count === "number" ? event.citation_count + " citations" : null,
    typeof event.reason === "string" ? humanize(event.reason) : null,
    typeof event.error_type === "string" ? event.error_type : null,
  ];
  return values.filter(Boolean).join(" · ");
}

function Timeline({ events }: { events: ExecutionEvent[] }) {
  return <ol className="execution-timeline">
    {events.map((event, index) => <li key={index}>
      {event.event === "agent_tool_execution" ? <details>
        <summary>{label(event)}{typeof event.duration_ms === "number" ? " · " + milliseconds(event.duration_ms) : ""}</summary>
        <p>{eventDetail(event)}</p>
        <p>{[
          typeof event.limit === "number" ? "Limit " + event.limit : null,
          typeof event.start_line === "number" ? "From line " + event.start_line : null,
          typeof event.end_line === "number" ? "Through line " + event.end_line : null,
        ].filter(Boolean).join(" · ")}</p>
        <small>{milliseconds(event.elapsed_ms)} since start</small>
      </details> : <><strong>{label(event)}</strong> <small>{milliseconds(event.elapsed_ms)}</small>
        {eventDetail(event) && <p>{eventDetail(event)}</p>}</>}
    </li>)}
  </ol>;
}

export function LiveExecution({ events, startedAt }: { events: ExecutionEvent[]; startedAt: number }) {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const tick = () => setElapsed((performance.now() - startedAt) / 1000);
    tick();
    const timer = window.setInterval(tick, 200);
    return () => window.clearInterval(timer);
  }, [startedAt]);
  const recent = events.at(-1);
  return <div className="execution">
    <p><span role="status">{recent ? label(recent) : "Connecting to agent"}</span> · {elapsed.toFixed(1)}s</p>
    <details open><summary>Live execution timeline</summary><Timeline events={events} /></details>
  </div>;
}

export function ExecutionDetails({ execution }: { execution: Execution }) {
  const [copy, setCopy] = useState("");
  const events = execution.events;
  const last = (name: string) => events.filter(event => event.event === name).at(-1);
  const calls = events.filter(event => event.event === "agent_llm_invocation");
  const planner = calls.filter(event => event.kind === "plan");
  const answers = calls.filter(event => event.kind !== "plan" && event.kind !== "comparison_verification");
  const comparisons = calls.filter(event => event.kind === "comparison_verification");
  const tools = events.filter(event => event.event === "agent_tool_execution" && event.status !== "running");
  const sum = (items: ExecutionEvent[], key: string) => {
    const measured = items.flatMap(item => typeof item[key] === "number" ? [item[key]] : []);
    return measured.length ? measured.reduce((total, value) => total + value, 0) : undefined;
  };
  const tokenEvents = [...calls, ...events.filter(event => event.event === "rag_generation")];
  const invokedModels = new Set(tokenEvents.flatMap(event =>
    typeof event.model === "string" ? [event.model] : []));
  const perModel: [string, string][] = Array.from(invokedModels, model => {
    const invocations = tokenEvents.filter(event => event.model === model);
    const count = (field: string) => {
      const measured = invocations.filter(event => typeof event[field] === "number").length;
      return measured ? `${sum(invocations, field)} (${measured}/${invocations.length} calls)` : "unavailable";
    };
    return [model, `Input ${count("prompt_tokens")} · Output ${count("completion_tokens")} · ${milliseconds(sum(invocations, "duration_ms"))}`];
  });
  const tokenCount = (key: string) => {
    const count = sum(tokenEvents, key);
    return count === undefined ? "Unavailable" :
      count + " across " + tokenEvents.filter(call => typeof call[key] === "number").length + "/" + tokenEvents.length + " invocations";
  };
  const entries: [string, string | number | null | undefined][] = [
    ["Request ID", execution.request_id],
    ["Requested mode", modes[execution.requested_mode]],
    ["Actual mode", modes[execution.actual_mode]],
    ["Repository ID", execution.repository_id],
    ["Pinned commit", execution.commit_sha],
    ["Task category", last("agent_request_start")?.category],
    ["Host recovery", last("agent_host_recovery")?.tool ?? "Not used"],
    ["Completion reason", last("agent_completion_ready")?.reason ?? last("agent_decision")?.decision],
    [execution.answer_model ? "Answer route model" : "Configured model", execution.model],
    ["Configured planner model", execution.planner_model],
    ["Configured answer model", execution.answer_model],
    ["Configured fallback model", execution.fallback_model],
    ...perModel,
    ["Server total", milliseconds(execution.total_duration_ms)],
    ["Through evidence validation", milliseconds(execution.precommit_ms)],
    ["First execution event (server)", milliseconds(execution.first_event_ms)],
    ["First model token", "Unavailable"],
    ["First draft text", milliseconds(last("rag_first_answer_delta")?.elapsed_ms)],
    ["Traditional retrieval", milliseconds(last("rag_retrieval")?.duration_ms)],
    ["Planner calls", milliseconds(sum(planner, "duration_ms"))],
    ["MCP tool calls", milliseconds(sum(tools, "duration_ms"))],
    ["Agent model invocations", calls.length],
    ["Answer model calls", answers.length],
    ["Comparison checks", comparisons.length],
    ["Answer model time", answers.length ? milliseconds(sum(answers, "duration_ms")) : "Not invoked"],
    ["Traditional streaming generation", milliseconds(last("rag_generation")?.duration_ms)],
    ["Deterministic answer", last("agent_deterministic_answer")?.method ?? "Not used"],
    ["Reported input tokens", tokenCount("prompt_tokens")],
    ["Reported output tokens", tokenCount("completion_tokens")],
    ["Model load / prompt eval / tokens per second", "Unavailable"],
    ["Source-code evidence spans", last("manifest_evidence_grounded") ? 0 :
      last("rag_retrieval")?.evidence_count ?? last("agent_evidence_grounded")?.evidence_count ?? 0],
    ["Structural evidence results", last("agent_structure_grounded")?.structure_count ?? 0],
    ["Structural metadata validation", last("agent_structure_grounded") ? "Verified in active index" : "Not used"],
    ["Manifest evidence", last("manifest_evidence_grounded")?.manifest_count ?? 0],
    ["Source citations", execution.citation_count],
    ["Source citation validation", execution.citation_count ? execution.citation_validation : "No source citations required"],
    ["Final status", "Committed"],
    ["Tools used / budget", execution.tool_budget == null ? "Not applicable" : tools.length + " / " + execution.tool_budget],
    ["Planner retries", execution.tool_budget == null ? "Not applicable" :
      events.filter(event => event.event === "agent_planner_correction").length],
    ["Fallback", execution.fallback_reason ? humanize(execution.fallback_reason) : "None"],
  ];
  return <div className="execution">
    <span className="execution-mode">{modes[execution.actual_mode]}</span>
    {execution.fallback_reason && <p>Fallback reason · {humanize(execution.fallback_reason)}</p>}
    {execution.requested_mode === "agent" && <details>
      <summary>Execution timeline</summary><Timeline events={events} />
    </details>}
    <details>
      <summary>Execution details</summary>
      <dl>{entries.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value ?? "Unavailable"}</dd></div>)}</dl>
      <button type="button" onClick={async () => {
        try {
          await navigator.clipboard.writeText(JSON.stringify(execution, null, 2));
          setCopy("Report copied");
        } catch { setCopy("Could not copy report"); }
      }}>Copy execution report</button> <span role="status">{copy}</span>
    </details>
  </div>;
}
