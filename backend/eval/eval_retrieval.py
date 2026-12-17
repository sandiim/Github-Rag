"""Phase 1 retrieval evaluation: repos x chunk configs x retrieval modes over golden sets.

Usage (from backend/, after migrations and with Ollama + nomic-embed-text running):
    .\\.venv\\Scripts\\python.exe -m eval.eval_retrieval
    .\\.venv\\Scripts\\python.exe -m eval.eval_retrieval --repos itsdangerous --cleanup

Design notes:
- Each (repo, chunk config) is indexed into its own *eval* repository row named
  eval-local/<repo>-c{max}-o{overlap}. The real repositories and their active indexes are
  never modified, so no app code changes are needed.
- Each chunk config has an equal-budget k (CHUNK_CONFIGS). Bigger chunks get fewer slots.
- Hybrid mode calls RetrievalService.retrieve (the production path).
- Dense-only and keyword-only mode fuse a single candidate list with fuse_ranked_chunks.
  Their candidate SQL mirrors retrieval.py and is duplicated here, because
  RetrievalService does not expose its two candidate lists.
- Every question also runs has_direct_evidence (the app's grounding gate) on the returned
  chunks. A False result is a refusal.
- Index building mirrors IndexingService._persist_file, which hard-codes the chunk
  defaults, so chunk_file is called with explicit parameters here.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import subprocess
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, func, literal_column, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import Settings
from app.persistence.models import Chunk, IngestionJob, Repository, SourceFile
from app.persistence.session import create_session_factory
from app.rag.chunker import chunk_file
from app.rag.file_filter import INDEX_POLICY_VERSION, should_index
from app.rag.grounding import has_direct_evidence
from app.rag.ollama import EmbeddingClient
from app.rag.retrieval import RetrievalService, RetrievedChunk, fuse_ranked_chunks
from eval.metrics import (
    HIT_THRESHOLD,
    Span,
    bootstrap_ci,
    mean,
    paired_bootstrap_pvalue,
    retrieved_lines,
    score_question,
)

EVAL_PREFIX = "eval-local/"
OUT_OF_SCOPE = "out-of-scope"
MODES: tuple[str, ...] = ("dense", "keyword", "hybrid")
KS: tuple[int, ...] = (1, 3, 6)
SCORE_KEYS = ("hit@1", "hit@3", "hit@6", "mrr", "ndcg@1", "ndcg@3", "ndcg@6", "recall@6", "context_precision")
# (max_lines, overlap_lines, k). k is the equal-budget result count: roughly 480 lines each.
CHUNK_CONFIGS: tuple[tuple[int, int, int], ...] = ((40, 5, 12), (80, 10, 6), (120, 20, 4))
DEFAULT_DATA_ROOT = Path(r"D:\dev\eval-data")
GOLDEN_DIR = Path(__file__).parent / "golden"
DEFAULT_OUT = Path(r"D:\dev\eval-data\results")
EXPERIMENT = "rag-retrieval-eval"
CI_METRICS: tuple[str, ...] = ("hit@1", "mrr", "ndcg@3")  # headline metrics
BOOTSTRAP_RESAMPLES = 1000
BOOTSTRAP_SEED = 20260101  # fixed so the CIs and p-values are reproducible
COMPARISON_CHUNK = "c80-o10"  # the paired tests run only at this config
COMPARISONS: tuple[tuple[str, str], ...] = (("hybrid", "dense"), ("hybrid", "keyword"))


@dataclass(frozen=True)
class RepoSpec:
    name: str
    commit: str
    golden: Path


REPOS: tuple[RepoSpec, ...] = (
    RepoSpec("markupsafe", "4e111271b1494995708a9e878a10829b5e10c7ba", GOLDEN_DIR / "markupsafe.jsonl"),
    RepoSpec("itsdangerous", "672971d66a2ef9f85151e53283113f33d642dabd", GOLDEN_DIR / "itsdangerous.jsonl"),
)


# ---------- golden set and checkout ----------

def load_golden(path: Path) -> list[dict]:
    questions = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [q["id"] for q in questions]
    if len(ids) != len(set(ids)):
        raise SystemExit(f"{path.name}: duplicate question ids")
    for q in questions:
        if q["type"] == OUT_OF_SCOPE and q["gold"]:
            raise SystemExit(f"{q['id']}: out-of-scope questions must have no gold spans")
        if q["type"] != OUT_OF_SCOPE and not q["gold"]:
            raise SystemExit(f"{q['id']}: answerable questions need gold spans")
    return questions


def verify_checkout(repo: Path, commit: str) -> None:
    head = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True,
    ).stdout.strip()
    if head != commit:
        raise SystemExit(f"{repo} is at {head}, expected pinned {commit}")


def indexable_files(repo: Path) -> list[tuple[str, str]]:
    tracked = subprocess.run(
        ["git", "-C", str(repo), "ls-files"], capture_output=True, text=True, check=True,
    ).stdout.split()
    files = []
    for path in tracked:
        content = (repo / path).read_bytes().decode("utf-8", errors="replace")
        if should_index(path, content):
            files.append((path, content))
    return files


def validate_gold(questions: list[dict], files: list[tuple[str, str]], name: str) -> None:
    """Every gold span must point at an indexed file and an in-range line range."""
    line_counts = {path: len(content.splitlines()) for path, content in files}
    for q in questions:
        for g in q["gold"]:
            n = line_counts.get(g["path"])
            if n is None:
                raise SystemExit(f"{name} {q['id']}: gold path {g['path']} is not indexed by the file filter")
            if not 1 <= g["start_line"] <= g["end_line"] <= n:
                raise SystemExit(f"{name} {q['id']}: span {g['start_line']}-{g['end_line']} out of range "
                                 f"for {g['path']} ({n} lines)")


# ---------- eval indexes (separate repositories, active index of real repos untouched) ----------

def ensure_eval_index(session: Session, embeddings: EmbeddingClient, spec: RepoSpec,
                      files: list[tuple[str, str]], max_lines: int, overlap: int, rebuild: bool) -> uuid.UUID:
    full_name = f"{EVAL_PREFIX}{spec.name}-c{max_lines}-o{overlap}"
    repository = session.scalar(select(Repository).where(Repository.full_name == full_name))
    if repository is not None and repository.active_index_version is not None and not rebuild:
        return repository.id
    if repository is None:
        repository = Repository(
            url=f"https://github.com/{full_name}", full_name=full_name,
            default_branch="main", status="pending",
        )
        session.add(repository)
        session.flush()
    else:
        source_ids = select(SourceFile.id).where(SourceFile.repository_id == repository.id)
        session.execute(delete(Chunk).where(Chunk.source_file_id.in_(source_ids)))
        session.execute(delete(SourceFile).where(SourceFile.repository_id == repository.id))

    index_version = uuid.uuid4()
    for path, content in files:
        source = SourceFile(
            repository_id=repository.id, index_version=index_version,
            commit_sha=spec.commit, path=path, content=content,
        )
        session.add(source)
        session.flush()
        drafts = chunk_file(content, max_lines=max_lines, overlap_lines=overlap)
        vectors = embeddings.embed([draft.text for draft in drafts])
        if len(vectors) != len(drafts):
            raise SystemExit(f"Embedding count mismatch for {path}")
        session.add_all(
            Chunk(source_file_id=source.id, text=draft.text, start_line=draft.start_line,
                  end_line=draft.end_line, embedding=vector)
            for draft, vector in zip(drafts, vectors, strict=True)
        )
    repository.active_commit_sha = spec.commit
    repository.active_index_version = index_version
    repository.active_index_policy_version = INDEX_POLICY_VERSION
    repository.status = "ready"
    session.commit()
    return repository.id


def chunk_count(session: Session, repository_id: uuid.UUID) -> int:
    return session.scalar(
        select(func.count(Chunk.id)).join(SourceFile, Chunk.source_file_id == SourceFile.id)
        .where(SourceFile.repository_id == repository_id)
    ) or 0


def cleanup_eval_repos(session: Session) -> int:
    """Delete every eval-local repository with its ingestion jobs, source files and chunks."""
    repo_ids = select(Repository.id).where(Repository.full_name.like(f"{EVAL_PREFIX}%"))
    count = session.scalar(select(func.count()).select_from(Repository).where(
        Repository.full_name.like(f"{EVAL_PREFIX}%")))
    source_ids = select(SourceFile.id).where(SourceFile.repository_id.in_(repo_ids))
    session.execute(delete(Chunk).where(Chunk.source_file_id.in_(source_ids)))
    session.execute(delete(SourceFile).where(SourceFile.repository_id.in_(repo_ids)))
    session.execute(delete(IngestionJob).where(IngestionJob.repository_id.in_(repo_ids)))
    session.execute(delete(Repository).where(Repository.id.in_(repo_ids)))
    session.commit()
    return count or 0


# ---------- retrieval modes ----------

def _candidate_limit(k: int) -> int:
    return max(16, k * 4)  # mirrors RetrievalService.retrieve


def _to_chunks(rows, score_of) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(path=source.path, text=chunk.text, start_line=chunk.start_line,
                       end_line=chunk.end_line, commit_sha=source.commit_sha, score=score_of(value))
        for chunk, source, value in rows
    ]


def dense_only(session: Session, embeddings: EmbeddingClient, repository_id: uuid.UUID,
               index_version: uuid.UUID, question: str, k: int) -> list[RetrievedChunk]:
    # Mirrors the vector candidate query in retrieval.py.
    query_vector = embeddings.embed([question])[0]
    distance = Chunk.embedding.cosine_distance(query_vector).label("distance")
    rows = session.execute(
        select(Chunk, SourceFile, distance)
        .join(SourceFile, Chunk.source_file_id == SourceFile.id)
        .where(SourceFile.repository_id == repository_id, SourceFile.index_version == index_version)
        .order_by(distance).limit(_candidate_limit(k))
    ).all()
    hits = _to_chunks(rows, lambda d: 1.0 - float(d))
    return fuse_ranked_chunks(hits, [], k)


def keyword_only(session: Session, repository_id: uuid.UUID, index_version: uuid.UUID,
                 question: str, k: int) -> list[RetrievedChunk]:
    # Mirrors the full-text candidate query in retrieval.py.
    terms = list(dict.fromkeys(re.findall(r"[A-Za-z_][A-Za-z0-9_.-]*", question)))[:12]
    if not terms:
        return []
    query = func.websearch_to_tsquery("english", " OR ".join(terms))
    path_text = func.regexp_replace(SourceFile.path, r"[^[:alnum:]_]+", " ", "g")
    searchable = func.setweight(func.to_tsvector("english", path_text), literal_column("'A'")).op("||")(
        func.setweight(func.to_tsvector("english", Chunk.text), literal_column("'D'"))
    )
    rank = func.ts_rank_cd(searchable, query).label("rank")
    rows = session.execute(
        select(Chunk, SourceFile, rank)
        .join(SourceFile, Chunk.source_file_id == SourceFile.id)
        .where(SourceFile.repository_id == repository_id, SourceFile.index_version == index_version,
               searchable.op("@@")(query))
        .order_by(rank.desc()).limit(_candidate_limit(k))
    ).all()
    hits = _to_chunks(rows, float)
    return fuse_ranked_chunks([], hits, k)


def retrieve(mode: str, session: Session, embeddings: EmbeddingClient, repository_id: uuid.UUID,
             question: str, k: int) -> list[RetrievedChunk]:
    if mode == "hybrid":
        return RetrievalService(session, embeddings).retrieve(repository_id, question, limit=k)
    repository = session.get(Repository, repository_id)
    if mode == "dense":
        return dense_only(session, embeddings, repository_id, repository.active_index_version, question, k)
    if mode == "keyword":
        return keyword_only(session, repository_id, repository.active_index_version, question, k)
    raise ValueError(f"unknown mode {mode}")


# ---------- evaluation loop ----------

def evaluate(session_factory: sessionmaker[Session], embeddings: EmbeddingClient,
             repository_id: uuid.UUID, questions: list[dict], mode: str, k: int) -> list[dict]:
    rows = []
    with session_factory() as session:
        for q in questions:
            started = time.perf_counter()
            chunks = retrieve(mode, session, embeddings, repository_id, q["question"], k)
            latency_ms = (time.perf_counter() - started) * 1000
            session.rollback()  # release the read transaction between questions
            ranked = [Span(c.path, c.start_line, c.end_line) for c in chunks]
            gate_pass = has_direct_evidence(q["question"], chunks)
            row = {"id": q["id"], "type": q["type"], "question": q["question"],
                   "gate_pass": int(gate_pass), "retrieved_lines": retrieved_lines(ranked),
                   "latency_ms": round(latency_ms, 2), "top_paths": ";".join(c.path for c in chunks)}
            if q["type"] != OUT_OF_SCOPE:
                gold = [Span(g["path"], g["start_line"], g["end_line"]) for g in q["gold"]]
                row.update(score_question(ranked, gold, KS))
            rows.append(row)
    return rows


def summarize(rows: list[dict]) -> dict[str, float]:
    answerable = [r for r in rows if r["type"] != OUT_OF_SCOPE]
    oos = [r for r in rows if r["type"] == OUT_OF_SCOPE]
    nan = float("nan")
    summary: dict[str, float] = {"n": len(rows), "n_answerable": len(answerable), "n_oos": len(oos)}
    for key in SCORE_KEYS:
        summary[key] = mean([r[key] for r in answerable]) if answerable else nan
    summary["retrieved_lines_mean"] = mean([r["retrieved_lines"] for r in rows])
    summary["latency_ms_mean"] = mean([r["latency_ms"] for r in rows])
    # False refusal: the grounding gate blocked an in-scope question.
    summary["false_refusal_rate"] = mean([1 - r["gate_pass"] for r in answerable]) if answerable else nan
    # Refusal: the grounding gate blocked an out-of-scope question (correct behaviour).
    summary["oos_refusal_rate"] = mean([1 - r["gate_pass"] for r in oos]) if oos else nan
    return summary


def by_type(rows: list[dict]) -> dict[str, dict[str, float]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["type"]].append(row)
    return {kind: summarize(items) for kind, items in groups.items()}


# ---------- outputs ----------

def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _fmt(value: float) -> str:
    return "-" if value != value else f"{value:.3f}"


def _interval(pair: tuple[float, float]) -> str:
    return f"{_fmt(pair[0])} to {_fmt(pair[1])}"


def comparison_rows(answerable_rows: dict[tuple[str, str, str], list[dict]], repos: list[str]) -> list[dict]:
    """Paired bootstrap tests for hybrid vs dense and hybrid vs keyword at COMPARISON_CHUNK."""
    out = []
    for repo in repos:
        for left, right in COMPARISONS:
            a_rows = answerable_rows[(repo, COMPARISON_CHUNK, left)]
            b_rows = answerable_rows[(repo, COMPARISON_CHUNK, right)]
            for metric in CI_METRICS:
                a = [r[metric] for r in a_rows]
                b = [r[metric] for r in b_rows]
                out.append({"repo": repo, "comparison": f"{left} vs {right}", "metric": metric,
                            "delta": mean(a) - mean(b),
                            "p": paired_bootstrap_pvalue(a, b, BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED)})
    return out


def markdown_summary(results: list[dict], commits: dict[str, str], comparisons: list[dict]) -> str:
    lines = [
        "# Retrieval evaluation (Phase 1)", "",
        "Pinned commits: " + ", ".join(f"`{name}` `{sha[:12]}`" for name, sha in commits.items()), "",
        f"Hit rule: chunk covers >= {HIT_THRESHOLD:.0%} of a gold span's lines (same file).",
        "Headline metrics: Hit@1, MRR, nDCG@3. Hit@6 is secondary. Each config uses an equal-budget k "
        "(k=12 for 40/5, k=6 for 80/10, k=4 for 120/20), so every config returns about 480 lines. "
        "Hit@6 on the k=4 config is effectively Hit@4.", "",
        "## Overall", "",
        "| repo | chunk | k | mode | chunks | n | hit@1 | mrr | ndcg@3 | hit@6 | ctx precision | "
        "avg lines | oos refusal | false refusal | latency ms |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        s = r["summary"]
        lines.append(
            f"| {r['repo']} | {r['chunk']} | {r['k']} | {r['mode']} | {r['n_chunks']} | {s['n_answerable']} | "
            f"{_fmt(s['hit@1'])} | {_fmt(s['mrr'])} | {_fmt(s['ndcg@3'])} | {_fmt(s['hit@6'])} | "
            f"{_fmt(s['context_precision'])} | {s['retrieved_lines_mean']:.0f} | "
            f"{_fmt(s['oos_refusal_rate'])} | {_fmt(s['false_refusal_rate'])} | {s['latency_ms_mean']:.1f} |")
    lines += ["", "## By question type", "",
              "| repo | chunk | k | mode | type | n | hit@1 | mrr | ndcg@3 | hit@6 | ctx precision | "
              "avg lines | oos refusal | false refusal |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        for kind, s in sorted(r["by_type"].items()):
            lines.append(
                f"| {r['repo']} | {r['chunk']} | {r['k']} | {r['mode']} | {kind} | {s['n']} | "
                f"{_fmt(s['hit@1'])} | {_fmt(s['mrr'])} | {_fmt(s['ndcg@3'])} | {_fmt(s['hit@6'])} | "
                f"{_fmt(s['context_precision'])} | {s['retrieved_lines_mean']:.0f} | "
                f"{_fmt(s['oos_refusal_rate'])} | {_fmt(s['false_refusal_rate'])} |")
    lines += ["", f"## 95% bootstrap confidence intervals (mean over answerable questions; "
              f"{BOOTSTRAP_RESAMPLES} resamples, seed {BOOTSTRAP_SEED})", "",
              "| repo | chunk | k | mode | Hit@1 | MRR | nDCG@3 |",
              "|---|---|---|---|---|---|---|"]
    for r in results:
        ci = r["ci"]
        lines.append(f"| {r['repo']} | {r['chunk']} | {r['k']} | {r['mode']} | "
                     f"{_interval(ci['hit@1'])} | {_interval(ci['mrr'])} | {_interval(ci['ndcg@3'])} |")
    lines += ["", f"## Paired bootstrap tests at {COMPARISON_CHUNK} "
              f"({BOOTSTRAP_RESAMPLES} resamples, seed {BOOTSTRAP_SEED})", "",
              "delta = first mode minus second mode. Two-sided p-value. "
              f"There are {len(comparisons)} tests in total and the p-values are not corrected for multiple comparisons.", "",
              "| repo | comparison | metric | delta | p |",
              "|---|---|---|---|---|"]
    for c in comparisons:
        lines.append(f"| {c['repo']} | {c['comparison']} | {c['metric']} | {c['delta']:+.3f} | {c['p']:.3f} |")
    lines += [
        "", "## Notes", "",
        "- Refusal = `has_direct_evidence(question, chunks)` returned False on the retrieved chunks. "
        "oos refusal is the share of out-of-scope questions refused (higher is better). "
        "false refusal is the share of in-scope questions refused (lower is better).",
        "- Out-of-scope questions are excluded from hit, MRR, nDCG and context precision.",
        "- Context precision = distinct gold lines covered / total returned lines, averaged over questions.",
        "- **Duplicated SQL:** dense-only and keyword-only modes copy the candidate queries from "
        "`app/rag/retrieval.py` (`dense_only` and `keyword_only` in `eval/eval_retrieval.py`), because "
        "`RetrievalService` does not expose its two candidate lists. Hybrid mode calls the production "
        "`RetrievalService.retrieve` directly. If the SQL in `retrieval.py` changes, update the copies "
        "and rerun.",
        "- Eval indexes are stored as `eval-local/*` repositories in the app database. They appear in the "
        "app UI until `--cleanup` removes them.",
    ]
    return "\n".join(lines) + "\n"


def _mlflow_key(name: str) -> str:
    return name.replace("@", "_at")  # MLflow metric names cannot contain '@'


def log_to_mlflow(tracking_uri: str | None, run_name: str, params: dict, metrics: dict[str, float],
                  artifacts: list[Path]) -> None:
    try:
        import mlflow
    except ImportError:
        print(f"  [mlflow] not installed, skipping MLflow logging for {run_name}")
        return
    if tracking_uri:
        mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(EXPERIMENT)
    clean = {_mlflow_key(k): float(v) for k, v in metrics.items() if v == v and not math.isinf(v)}  # skip NaN
    with mlflow.start_run(run_name=run_name):
        mlflow.log_params(params)
        mlflow.log_metrics(clean)
        for artifact in artifacts:
            mlflow.log_artifact(str(artifact))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT,
                        help="folder holding one pinned checkout per repo (<root>/<repo name>)")
    parser.add_argument("--repos", default=",".join(r.name for r in REPOS),
                        help="comma-separated subset of: " + ", ".join(r.name for r in REPOS))
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--rebuild", action="store_true", help="re-create the eval indexes")
    parser.add_argument("--cleanup", action="store_true",
                        help="delete all eval-local/* repositories and their data after the run")
    parser.add_argument("--no-mlflow", action="store_true")
    parser.add_argument("--mlflow-uri", default=None, help="defaults to MLflow's local ./mlruns store")
    args = parser.parse_args()

    wanted = {name.strip() for name in args.repos.split(",") if name.strip()}
    selected = [spec for spec in REPOS if spec.name in wanted]
    if not selected:
        raise SystemExit(f"No known repo in --repos {args.repos!r}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = args.out / stamp
    settings = Settings()
    factory = create_session_factory(settings.database_url)
    embeddings = EmbeddingClient(settings.ollama_base_url, settings.effective_embedding_model)

    results: list[dict] = []
    commits: dict[str, str] = {}
    answerable_rows: dict[tuple[str, str, str], list[dict]] = {}
    try:
        for spec in selected:
            repo_path = args.data_root / spec.name
            verify_checkout(repo_path, spec.commit)
            commits[spec.name] = spec.commit
            questions = load_golden(spec.golden)
            files = indexable_files(repo_path)
            validate_gold(questions, files, spec.name)
            n_types = {t: sum(1 for q in questions if q["type"] == t) for t in dict.fromkeys(q["type"] for q in questions)}
            print(f"[{spec.name}] {len(questions)} questions {n_types}, {len(files)} indexable files at {spec.commit[:12]}")

            for max_lines, overlap, k in CHUNK_CONFIGS:
                with factory() as session:
                    repository_id = ensure_eval_index(session, embeddings, spec, files, max_lines, overlap, args.rebuild)
                    n_chunks = chunk_count(session, repository_id)
                chunk_label = f"c{max_lines}-o{overlap}"
                print(f"  [{chunk_label} k={k}] index ready: {n_chunks} chunks")
                for mode in MODES:
                    rows = evaluate(factory, embeddings, repository_id, questions, mode, k)
                    run = f"{chunk_label}-k{k}-{mode}"
                    write_csv(out_dir / spec.name / f"{run}.csv", rows)
                    summary = summarize(rows)
                    answerable = [r for r in rows if r["type"] != OUT_OF_SCOPE]
                    answerable_rows[(spec.name, chunk_label, mode)] = answerable
                    ci = {m: bootstrap_ci([r[m] for r in answerable], BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED)
                          for m in CI_METRICS}
                    result = {"repo": spec.name, "chunk": chunk_label, "k": k, "mode": mode,
                              "n_chunks": n_chunks, "summary": summary, "by_type": by_type(rows), "ci": ci}
                    results.append(result)
                    print(f"    {mode}: hit@1={_fmt(summary['hit@1'])} mrr={_fmt(summary['mrr'])} "
                          f"ndcg@3={_fmt(summary['ndcg@3'])} ctx_prec={_fmt(summary['context_precision'])} "
                          f"lines={summary['retrieved_lines_mean']:.0f} "
                          f"oos_refusal={_fmt(summary['oos_refusal_rate'])} "
                          f"false_refusal={_fmt(summary['false_refusal_rate'])} "
                          f"latency={summary['latency_ms_mean']:.1f}ms")
                    if not args.no_mlflow:
                        params = {"repo": spec.name, "chunk_max_lines": max_lines,
                                  "chunk_overlap_lines": overlap, "k": k, "mode": mode,
                                  "k_values": ",".join(map(str, KS)), "commit": spec.commit,
                                  "embedding_model": settings.effective_embedding_model,
                                  "n_chunks": n_chunks, "golden_questions": len(questions),
                                  "golden_file": spec.golden.name}
                        metrics = dict(summary)
                        for kind, s in result["by_type"].items():
                            metrics.update({f"{kind}_{key}": s[key] for key in ("hit@1", "mrr", "ndcg@3")})
                        log_to_mlflow(args.mlflow_uri, f"{spec.name}-{run}", params, metrics,
                                      [out_dir / spec.name / f"{run}.csv"])
    finally:
        if args.cleanup:
            with factory() as session:
                removed = cleanup_eval_repos(session)
            print(f"Cleanup: removed {removed} eval-local repositories and their data")

    out_dir.mkdir(parents=True, exist_ok=True)
    comparisons = comparison_rows(answerable_rows, [spec.name for spec in selected])
    summary_path = out_dir / "summary.md"
    summary_path.write_text(markdown_summary(results, commits, comparisons), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    print(f"Wrote {summary_path}")


if __name__ == "__main__":
    main()
