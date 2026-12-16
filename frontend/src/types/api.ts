export type Ingestion = {
  id: string;
  state: "queued" | "running" | "completed" | "skipped" | "failed";
  stage: string | null;
  completed_files: number;
  total_files: number | null;
  error_message: string | null;
};
export type Repository = { id: string; name: string; status: string; ingestion?: Ingestion | null };
export type Citation = { path: string; startLine: number; endLine: number; url: string };
export type SourceFile = { path: string; commitSha: string; content: string };
export type RequestedMode = "traditional" | "agent";
export type ExecutionEvent = {
  event: string;
  request_id: string;
  elapsed_ms: number;
  [property: string]: string | number | null | undefined;
};
export type Execution = {
  request_id: string;
  requested_mode: RequestedMode;
  actual_mode: RequestedMode | "rag_fallback";
  repository_id: string;
  commit_sha: string | null;
  model: string | null;
  planner_model?: string | null;
  answer_model?: string | null;
  fallback_model?: string | null;
  first_event_ms: number;
  precommit_ms: number;
  total_duration_ms?: number;
  tool_budget: number | null;
  fallback_reason: string | null;
  citation_count: number;
  citation_validation: string;
  events: ExecutionEvent[];
};
export type AgentAvailability = { available: boolean; reason: string | null };
export type ModelAvailability = Record<RequestedMode, AgentAvailability & { model: string }>;
export type Message = {
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  execution?: Execution | null;
};
export type Conversation = { title: string; messages: Message[] };
