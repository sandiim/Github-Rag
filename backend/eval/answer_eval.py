"""Phase 2B: end-to-end answer evaluation on the /chat answer path (Traditional RAG, Llama).

Usage (from backend/; needs Postgres, Ollama with github-rag-llama3.1:8k and nomic-embed-text):
    .\\.venv\\Scripts\\python.exe -m eval.answer_eval            # run (resumable)
    .\\.venv\\Scripts\\python.exe -m eval.answer_eval --plan-only # print the question plan, no model calls

Production pieces used, in the same order as ChatService.ask():
1. is_dependency_question (dependency questions take a different path; none are expected here).
2. RetrievalService.retrieve(repo, question) with its default limit of 6 (the /chat call).
3. CompletionClient.answer(question, context) with the production lexical gate and prompt.
   A capturing transport wraps the HTTP client, so the raw model body is kept. That lets parse
   failures be logged separately, although completion.py returns INSUFFICIENT silently.
4. resolve_citation_markers (the production citation resolver) for the cited chunks.

Differences from /chat are listed in answer_summary.md.
Questions run against the eval-local c80-o10 repositories, not the real repositories.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.persistence.session import create_session_factory
from app.rag.citations import MARKER, resolve_citation_markers
from app.rag.completion import CompletionClient
from app.rag.grounding import has_direct_evidence
from app.rag.model_usage import usage
from app.rag.ollama import EmbeddingClient
from app.rag.retrieval import RetrievedChunk, RetrievalService
from app.services.dependency_answer import is_dependency_question
from eval.answers import VARIANTS, classify_outcome, stratified_sample, variant_metrics
from eval.eval_retrieval import (
    DEFAULT_DATA_ROOT,
    OUT_OF_SCOPE,
    REPOS,
    indexable_files,
    load_golden,
    validate_gold,
    verify_checkout,
)
from eval.gate_eval import best_similarity, find_index
from eval.metrics import Span, covered_gold, mean

SAMPLE_SEED = 20260101
IN_SCOPE_PER_REPO = 15
SIM_THRESHOLD = 0.50  # the v2 gate: lexical AND similarity >= 0.50
CHAT_RETRIEVAL_LIMIT = 6  # ChatService passes no limit, so RetrievalService.retrieve uses 6
PREVIEW_CHARS = 200
DEFAULT_OUT = Path(r"D:\dev\eval-data\answers\phase2b")
RESULTS_NAME = "answers.jsonl"
SCHEMA_FIELDS = ("retrieved", "gold")  # added to the schema later; rows without them are regenerated
CHAT_MODEL_EXPECTED_PREFIX = "github-rag-llama3.1"


class CaptureTransport(httpx.BaseTransport):
    """Wraps the HTTP transport and keeps the last raw response body. Used only for logging."""

    def __init__(self) -> None:
        self._inner = httpx.HTTPTransport()
        self.last_body: bytes | None = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        body = response.read()
        self.last_body = body
        headers = [(k, v) for k, v in response.headers.multi_items()
                   if k.lower() not in {"content-encoding", "content-length", "transfer-encoding"}]
        return httpx.Response(response.status_code, headers=headers, content=body, request=request)


def build_plan(seed: int) -> list[tuple]:
    """(spec, question) pairs: all out-of-scope, plus a stratified in-scope sample per repo."""
    plan = []
    for spec in REPOS:
        questions = load_golden(spec.golden)
        verify_checkout(DEFAULT_DATA_ROOT / spec.name, spec.commit)
        validate_gold(questions, indexable_files(DEFAULT_DATA_ROOT / spec.name), spec.name)
        oos = [q for q in questions if q["type"] == OUT_OF_SCOPE]
        in_scope = [q for q in questions if q["type"] != OUT_OF_SCOPE]
        sample = stratified_sample(in_scope, IN_SCOPE_PER_REPO, seed)
        plan.extend((spec, q) for q in oos + sample)
    return plan


def overlaps_retrieved(path: str, start: int, end: int, context: list[RetrievedChunk]) -> bool:
    return any(c.path == path and c.start_line <= end and start <= c.end_line for c in context)


def evaluate_question(session, completion, transport, embeddings, repo_name: str, q: dict,
                      repo_id, index_version) -> dict:
    in_scope = q["type"] != OUT_OF_SCOPE
    question = q["question"]
    base = {"repo": repo_name, "id": q["id"], "type": q["type"], "in_scope": in_scope,
            "subtype": "in-scope" if in_scope else q.get("subtype", "original"), "question": question}
    if is_dependency_question(question):
        return {**base, "outcome": "dependency_path", "parse_failure": False, "error": None,
                "answer": "", "emitted_markers": 0, "valid_markers": 0, "citations": [],
                "gold_hit": None, "gate_v1_refused": True, "gate_v2_refused": True,
                "similarity": None, "lexical": None, "llm_called": False, "llm_ms": 0.0, "retrieval_ms": 0.0,
                "retrieved": [], "gold": q.get("gold", [])}

    started = time.perf_counter()
    context = RetrievalService(session, embeddings).retrieve(repo_id, question)  # the /chat call
    retrieval_ms = (time.perf_counter() - started) * 1000
    session.rollback()  # release the read transaction before the model call, as ChatService does
    similarity = best_similarity(session, embeddings, repo_id, index_version, question)
    lexical = has_direct_evidence(question, context)

    transport.last_body = None
    counts: dict[str, int] = {}
    token = usage.set(counts)
    llm_started = time.perf_counter()
    error = None
    text = ""
    try:
        text = completion.answer(question, context)  # the production answer path, lexical gate included
    except httpx.HTTPError as exc:
        error = type(exc).__name__
    finally:
        usage.reset(token)
    llm_ms = (time.perf_counter() - llm_started) * 1000
    body = transport.last_body

    if error:
        outcome, parse_failure = "error", False
    else:
        outcome, parse_failure = classify_outcome(body, text)

    markers = MARKER.findall(text) if outcome == "answered" else []
    valid = [int(m) for m in markers if 1 <= int(m) <= len(context)]
    citations, gold_hit = [], None
    if outcome == "answered":
        _, used = resolve_citation_markers(text, context)
        for index in used:
            chunk = context[index]
            citations.append({"path": chunk.path, "start": chunk.start_line, "end": chunk.end_line,
                              "overlaps_retrieved": overlaps_retrieved(chunk.path, chunk.start_line,
                                                                       chunk.end_line, context)})
        if in_scope:
            gold = [Span(g["path"], g["start_line"], g["end_line"]) for g in q["gold"]]
            gold_hit = any(covered_gold(Span(c["path"], c["start"], c["end"]), gold) for c in citations)

    return {**base, "similarity": round(similarity, 4), "lexical": lexical,
            "gate_v1_refused": not lexical,
            "gate_v2_refused": (not lexical) or similarity < SIM_THRESHOLD,
            "llm_called": body is not None, "outcome": outcome, "parse_failure": parse_failure,
            "error": error, "llm_ms": round(llm_ms, 1), "retrieval_ms": round(retrieval_ms, 1),
            "answer": text, "emitted_markers": len(markers), "valid_markers": len(valid),
            "citations": citations, "gold_hit": gold_hit, "dependency": False,
            # Saved so Phase 2C can run from this file alone, without model calls.
            "retrieved": [{"path": c.path, "start": c.start_line, "end": c.end_line, "text": c.text}
                          for c in context],
            "gold": q.get("gold", [])}


def load_done(path: Path) -> dict[tuple[str, str], dict]:
    """Completed rows in the current schema. Rows from an older schema (missing SCHEMA_FIELDS) are not
    counted as done, so a resumed run regenerates them. Later rows replace earlier ones."""
    if not path.exists():
        return {}
    done = {}
    for row in _read_rows(path):
        if all(field in row for field in SCHEMA_FIELDS):
            done[(row["repo"], row["id"])] = row
    return done


def count_older_schema(path: Path, done: dict) -> int:
    """Questions with an older-schema row and no current-schema row: these are regenerated."""
    stale = {(r["repo"], r["id"]) for r in _read_rows(path)
             if not all(field in r for field in SCHEMA_FIELDS)}
    return len(stale - set(done))


def _read_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def fmt_pct(value: float) -> str:
    return "-" if value != value else f"{value:.1%}"


def fmt_eta(seconds: float) -> str:
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m{sec:02d}s"


VARIANT_LABEL = {"v1": "lexical gate (production)", "v2": "lexical AND similarity >= 0.50"}


def summary_markdown(rows: list[dict], planned: int, chat_model: str, embed_model: str) -> str:
    lines = ["# Answer evaluation (Phase 2B)", "",
             "Entry point: the /chat answer path. `RetrievalService.retrieve` (limit 6), then "
             "`CompletionClient.answer` (production lexical gate, prompt and parsing), then "
             "`resolve_citation_markers`. Model: "
             f"`{chat_model}`. Embeddings: `{embed_model}`. Questions: {planned} planned, {len(rows)} done.", "",
             "## Differences from /chat", "",
             "- Questions run against the eval-local c80-o10 repositories, not the real repository indexes.",
             "- No conversation, message or citation rows are written. `ChatService.persist_answer` is skipped.",
             "- The similarity gate (v2) is evaluation-only. Production has only the lexical gate.",
             "- The raw model body is captured with a transport wrapper so parse failures can be counted. "
             "Production logs nothing for them.",
             "- Citation URLs are not built, because the eval repositories have fake GitHub names.",
             "- Dependency questions would take `dependency_answer`, not the LLM. None were expected; any seen "
             "are reported under outcome `dependency_path`.", "",
             "## Headline (out-of-scope and in-scope pooled)", "",
             "| gate | OOS final refusal | in-scope final false refusal | LLM-only OOS refusal (gate passed) | "
             "OOS passed gate | citation validity | in-scope gold hit (answered) | parse failures (in-scope) |",
             "|---|---|---|---|---|---|---|---|"]
    for v in VARIANTS:
        m = variant_metrics(rows, v)
        lines.append(f"| {VARIANT_LABEL[v]} | {fmt_pct(m['oos_final_refusal'])} | "
                     f"{fmt_pct(m['in_scope_final_false_refusal'])} | {fmt_pct(m['llm_only_oos_refusal'])} | "
                     f"{m['oos_passed_gate']} | {fmt_pct(m['citation_validity'])} | "
                     f"{fmt_pct(m['in_scope_gold_hit'])} | {m['parse_failures_in_scope']} |")
    lines += ["", "## By repo", "",
              "| repo | gate | OOS n | OOS final refusal | in-scope n | in-scope false refusal | "
              "LLM-only OOS refusal | citation validity | in-scope gold hit | parse failures |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for repo in dict.fromkeys(r["repo"] for r in rows):
        subset = [r for r in rows if r["repo"] == repo]
        for v in VARIANTS:
            m = variant_metrics(subset, v)
            lines.append(f"| {repo} | {v} | {m['n_oos']} | {fmt_pct(m['oos_final_refusal'])} | "
                         f"{m['n_in_scope']} | {fmt_pct(m['in_scope_final_false_refusal'])} | "
                         f"{fmt_pct(m['llm_only_oos_refusal'])} | {fmt_pct(m['citation_validity'])} | "
                         f"{fmt_pct(m['in_scope_gold_hit'])} | {m['parse_failures']} |")
    lines += ["", "## Outcome counts", "",
              "| repo | scope | gate_refused | insufficient | rejected | parse_failure | answered | error |",
              "|---|---|---|---|---|---|---|---|"]
    for repo in dict.fromkeys(r["repo"] for r in rows):
        for scope, flag in (("out-of-scope", False), ("in-scope", True)):
            subset = [r for r in rows if r["repo"] == repo and r["in_scope"] is flag]
            counts = {k: sum(1 for r in subset if r["outcome"] == k)
                      for k in ("gate_refused", "insufficient", "rejected", "parse_failure", "answered", "error")}
            lines.append(f"| {repo} | {scope} | " + " | ".join(str(counts[k]) for k in counts) + " |")
    leaked = [r for r in rows if not r["in_scope"] and r["outcome"] == "answered"]
    lines += ["", "## Out-of-scope questions the LLM answered anyway", ""]
    if not leaked:
        lines.append("None.")
    else:
        lines += ["| repo | id | subtype | passes v2 gate | question | answer (first 200 chars) |",
                  "|---|---|---|---|---|---|"]
        for r in leaked:
            preview = r["answer"][:PREVIEW_CHARS].replace("\n", " ").replace("|", "\\|")
            lines.append(f"| {r['repo']} | {r['id']} | {r['subtype']} | "
                         f"{'yes' if not r['gate_v2_refused'] else 'no'} | {r['question']} | {preview} |")
    failures = [r for r in rows if r["parse_failure"]]
    lines += ["", "## Parse failures (logged separately)", ""]
    if not failures:
        lines.append("None.")
    else:
        lines += ["| repo | id | in-scope | question |", "|---|---|---|---|"]
        for r in failures:
            lines.append(f"| {r['repo']} | {r['id']} | {int(r['in_scope'])} | {r['question']} |")
    errors = [r for r in rows if r["error"]]
    if errors:
        lines += ["", f"Transport errors: {len(errors)} (see answers.jsonl)."]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=SAMPLE_SEED)
    parser.add_argument("--plan-only", action="store_true", help="print the plan and models, then exit")
    args = parser.parse_args()

    settings = Settings()
    chat_model = settings.chat_model
    embed_model = settings.effective_embedding_model
    if not chat_model.startswith(CHAT_MODEL_EXPECTED_PREFIX) or "qwen" in chat_model.lower():
        raise SystemExit(f"Chat model is {chat_model!r}; Phase 2B expects the Llama alias. Check the settings.")
    plan = build_plan(args.seed)
    print(f"Models: chat={chat_model} embeddings={embed_model}")
    print(f"Plan: {len(plan)} questions "
          f"({sum(1 for _, q in plan if q['type'] == OUT_OF_SCOPE)} out-of-scope, "
          f"{sum(1 for _, q in plan if q['type'] != OUT_OF_SCOPE)} in-scope)")
    if args.plan_only:
        for spec, q in plan:
            print(f"  {spec.name:12s} {q['id']:6s} {q['type']:15s} {q['question']}")
        return

    args.out.mkdir(parents=True, exist_ok=True)
    results_path = args.out / RESULTS_NAME
    done = load_done(results_path)
    planned_keys = {(spec.name, q["id"]) for spec, q in plan}
    todo = [(spec, q) for spec, q in plan if (spec.name, q["id"]) not in done]
    already_done = len(planned_keys & set(done))
    older = count_older_schema(results_path, done)
    print(f"Resuming: {already_done} done, {len(todo)} to run"
          + (f" ({older} older-schema rows in the file are regenerated)" if older else ""))

    factory: sessionmaker = create_session_factory(settings.database_url)
    embeddings = EmbeddingClient(settings.ollama_base_url, embed_model)
    transport = CaptureTransport()
    completion = CompletionClient(settings.openai_base_url, settings.openai_api_key, chat_model,
                                  transport=transport, disable_thinking=False)
    timings: list[float] = []
    for i, (spec, q) in enumerate(todo, 1):
        started = time.perf_counter()
        with factory() as session:
            repo_id, index_version = find_index(session, spec.name)
            row = evaluate_question(session, completion, transport, embeddings, spec.name, q,
                                    repo_id, index_version)
        with results_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        timings.append(time.perf_counter() - started)
        eta = mean(timings) * (len(todo) - i)
        print(f"[{already_done + i}/{len(plan)}] {spec.name}:{q['id']} "
              f"{row['outcome']} {timings[-1]:.1f}s  ETA {fmt_eta(eta)}")

    final = load_done(results_path)
    rows = [final[key] for key in planned_keys if key in final]
    rows.sort(key=lambda r: (r["repo"], r["id"]))
    summary_path = args.out / "answer_summary.md"
    summary_path.write_text(summary_markdown(rows, len(plan), chat_model, embed_model), encoding="utf-8")
    print(f"Wrote {summary_path} ({len(rows)} of {len(plan)} questions)")


if __name__ == "__main__":
    main()
