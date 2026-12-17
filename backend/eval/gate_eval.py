"""Phase 2A: score-based gate vs lexical gate, with a cross-repo threshold check.

Usage (from backend/, after Phase 1 created the eval-local c80-o10 indexes):
    .\\.venv\\Scripts\\python.exe -m eval.gate_eval

Reads the existing eval-local/<repo>-c80-o10 indexes only. Nothing is rebuilt.

Per question it records:
- similarity: best dense cosine similarity (1 - cosine distance) on the c80-o10 index.
- lexical: has_direct_evidence on the hybrid top-6 chunks (the same path Phase 1 used).

The threshold is chosen on one repo and tested on the other, in both directions.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import Settings
from app.persistence.models import Chunk, Repository, SourceFile
from app.persistence.session import create_session_factory
from app.rag.grounding import has_direct_evidence
from app.rag.ollama import EmbeddingClient
from eval.eval_retrieval import (
    DEFAULT_DATA_ROOT,
    EVAL_PREFIX,
    REPOS,
    RepoSpec,
    indexable_files,
    load_golden,
    retrieve,
    validate_gold,
    verify_checkout,
)
from eval.gate import (
    GATE_TYPES,
    MAX_FALSE_REFUSAL,
    GateRow,
    at_threshold,
    choose_threshold,
    rates,
    sweep,
)

DEFAULT_OUT = Path(r"D:\dev\eval-data\gate")
GATE_INDEX_SUFFIX = "-c80-o10"
GATE_EXPERIMENT = "rag-gate-eval"
LEXICAL_K = 6  # matches the Phase 1 hybrid run at c80-o10
TABLE_THRESHOLDS = (0.40, 0.50, 0.60, 0.70, 0.80)
SUBTYPE_ORDER = ("in-scope", "original", "easy", "near")


def find_index(session: Session, repo_name: str) -> tuple:
    full_name = f"{EVAL_PREFIX}{repo_name}{GATE_INDEX_SUFFIX}"
    repository = session.scalar(select(Repository).where(Repository.full_name == full_name))
    if repository is None or repository.active_index_version is None:
        raise SystemExit(f"{full_name} is missing. Run eval.eval_retrieval first. This script never rebuilds.")
    return repository.id, repository.active_index_version


def best_similarity(session: Session, embeddings: EmbeddingClient, repository_id, index_version,
                    question: str) -> float:
    """Highest cosine similarity between the question and any chunk of the index.

    Duplicates the distance expression used by dense_only in eval_retrieval.py.
    """
    distance = Chunk.embedding.cosine_distance(embeddings.embed([question])[0])
    best = session.scalar(
        select(func.min(distance))
        .select_from(Chunk)
        .join(SourceFile, Chunk.source_file_id == SourceFile.id)
        .where(SourceFile.repository_id == repository_id, SourceFile.index_version == index_version)
    )
    return 1.0 - float(best)


def score_repo(spec: RepoSpec, factory: sessionmaker[Session], embeddings: EmbeddingClient) -> list[GateRow]:
    verify_checkout(DEFAULT_DATA_ROOT / spec.name, spec.commit)
    questions = load_golden(spec.golden)
    validate_gold(questions, indexable_files(DEFAULT_DATA_ROOT / spec.name), spec.name)
    rows = []
    with factory() as session:
        repository_id, index_version = find_index(session, spec.name)
        for q in questions:
            in_scope = q["type"] != "out-of-scope"
            similarity = best_similarity(session, embeddings, repository_id, index_version, q["question"])
            chunks = retrieve("hybrid", session, embeddings, repository_id, q["question"], LEXICAL_K)
            lexical = has_direct_evidence(q["question"], chunks)
            session.rollback()
            subtype = "in-scope" if in_scope else q.get("subtype", "original")
            rows.append(GateRow(id=q["id"], repo=spec.name, subtype=subtype, in_scope=in_scope,
                                similarity=similarity, lexical=lexical))
    return rows


def cross_repo(sweeps: dict[str, dict[str, list[dict]]], names: list[str]) -> list[dict]:
    """Choose a threshold on one repo, then report its refusal rates on the other repo."""
    out = []
    for tune in names:
        for test in names:
            if tune == test:
                continue
            for gate in GATE_TYPES:
                chosen = choose_threshold(sweeps[tune][gate])
                held = at_threshold(sweeps[test][gate], chosen["threshold"])
                out.append({"tune": tune, "test": test, "gate": gate, "threshold": chosen["threshold"],
                            "tune_oos": chosen["oos_refusal"], "tune_false": chosen["false_refusal"],
                            "held_oos": held["oos_refusal"], "held_false": held["false_refusal"]})
    return out


def _pct(value: float) -> str:
    return f"{value:.1%}"


def write_sweep_csv(path: Path, sweeps: dict[str, dict[str, list[dict]]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["repo", "gate", "threshold", "oos_refusal", "false_refusal"])
        writer.writeheader()
        for repo, gates in sweeps.items():
            for gate, points in gates.items():
                for p in points:
                    writer.writerow({"repo": repo, "gate": gate, **{k: p[k] for k in
                                     ("threshold", "oos_refusal", "false_refusal")}})


def write_questions_csv(path: Path, rows: list[GateRow]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["repo", "id", "subtype", "in_scope", "similarity", "lexical"])
        writer.writeheader()
        for r in rows:
            writer.writerow({"repo": r.repo, "id": r.id, "subtype": r.subtype, "in_scope": int(r.in_scope),
                             "similarity": round(r.similarity, 4), "lexical": int(r.lexical)})


def plot(path: Path, sweeps: dict[str, dict[str, list[dict]]], lexical: dict[str, tuple[float, float]]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = list(sweeps)
    fig, axes = plt.subplots(1, len(names), figsize=(6 * len(names), 5), squeeze=False)
    for ax, name in zip(axes[0], names, strict=True):
        for gate in GATE_TYPES:
            points = sweeps[name][gate]
            ax.plot([p["false_refusal"] for p in points], [p["oos_refusal"] for p in points],
                    marker=".", label=f"{gate} (0.30-0.90)")
        oos_ref, false_ref = lexical[name]
        ax.scatter([false_ref], [oos_ref], marker="*", s=160, color="black", label="lexical only")
        ax.axvline(MAX_FALSE_REFUSAL, color="grey", linestyle="--", linewidth=1)
        ax.set_title(f"{name} (c80-o10)")
        ax.set_xlabel("in-scope false refusal rate")
        ax.set_ylabel("out-of-scope refusal rate")
        ax.set_xlim(-0.02, 1.02)
        ax.set_ylim(-0.02, 1.02)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8, loc="lower right")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def score_table(rows: list[GateRow]) -> list[str]:
    lines = ["| repo | subtype | n | min | median | max |", "|---|---|---|---|---|---|"]
    for name in dict.fromkeys(r.repo for r in rows):
        for subtype in SUBTYPE_ORDER:
            sims = [r.similarity for r in rows if r.repo == name and r.subtype == subtype]
            if not sims:
                continue
            lines.append(f"| {name} | {subtype} | {len(sims)} | {min(sims):.3f} | "
                         f"{statistics.median(sims):.3f} | {max(sims):.3f} |")
    return lines


def worst_cases(rows: list[GateRow], n: int = 5) -> tuple[list[GateRow], list[GateRow]]:
    oos = sorted((r for r in rows if not r.in_scope), key=lambda r: -r.similarity)[:n]
    ins = sorted((r for r in rows if r.in_scope), key=lambda r: r.similarity)[:n]
    return oos, ins


def markdown(rows, sweeps, lexical, cross, worst, scores_table, question_text) -> str:
    lines = ["# Gate evaluation (Phase 2A)", "",
             f"Similarity = best dense cosine similarity on the eval-local c80-o10 index. "
             f"Lexical = has_direct_evidence on hybrid top-{LEXICAL_K}. "
             f"Thresholds 0.30 to 0.90 in steps of 0.01. Selection: highest OOS refusal with in-scope false "
             f"refusal <= {MAX_FALSE_REFUSAL:.0%}, ties to the lower threshold.", "",
             f"Questions: {len(rows)} total. Out-of-scope counts are small (about 16 per repo), so treat "
             "single-question changes as noise.", "",
             "## Tradeoff at selected thresholds", "",
             "| repo | gate | threshold | OOS refusal | in-scope false refusal |",
             "|---|---|---|---|---|"]
    for name, gates in sweeps.items():
        oos_l, false_l = lexical[name]
        lines.append(f"| {name} | lexical only | - | {_pct(oos_l)} | {_pct(false_l)} |")
        for gate in GATE_TYPES:
            for t in TABLE_THRESHOLDS:
                p = at_threshold(gates[gate], t)
                lines.append(f"| {name} | {gate} | {t:.2f} | {_pct(p['oos_refusal'])} | {_pct(p['false_refusal'])} |")
    lines += ["", "## Cross-repo check (tune on one repo, test on the other)", "",
              "| tuned on | tested on | gate | chosen threshold | tuning OOS / false | held-out OOS / false |",
              "|---|---|---|---|---|---|"]
    for c in cross:
        lines.append(f"| {c['tune']} | {c['test']} | {c['gate']} | {c['threshold']:.2f} | "
                     f"{_pct(c['tune_oos'])} / {_pct(c['tune_false'])} | "
                     f"{_pct(c['held_oos'])} / {_pct(c['held_false'])} |")
    lines += ["", "## Similarity by question group", ""] + scores_table
    oos_worst, ins_worst = worst
    lines += ["", "## Worst cases", "",
              "Out-of-scope questions with the highest similarity (most likely to pass a similarity gate):", "",
              "| repo | id | similarity | lexical gate | question |", "|---|---|---|---|---|"]
    for r in oos_worst:
        lines.append(f"| {r.repo} | {r.id} | {r.similarity:.3f} | {int(r.lexical)} | {question_text[r.id]} |")
    lines += ["", "In-scope questions with the lowest similarity (most likely to be refused):", "",
              "| repo | id | similarity | lexical gate | question |", "|---|---|---|---|---|"]
    for r in ins_worst:
        lines.append(f"| {r.repo} | {r.id} | {r.similarity:.3f} | {int(r.lexical)} | {question_text[r.id]} |")
    lines += ["", "## Notes", "",
              "- `best_similarity` duplicates the cosine-distance expression of `dense_only` (eval_retrieval.py). "
              "Update it if the app's vector query changes.",
              "- The lexical gate uses `retrieve(\"hybrid\")`, which calls the production RetrievalService.",
              "- No eval index was rebuilt. The script only reads eval-local c80-o10 indexes."]
    return "\n".join(lines) + "\n"


def log_mlflow(tracking_uri: str | None, run_name: str, params: dict, metrics: dict, artifacts: list[Path]) -> None:
    try:
        import mlflow
    except ImportError:
        print("[mlflow] not installed, skipping")
        return
    if tracking_uri:
        mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(GATE_EXPERIMENT)
    with mlflow.start_run(run_name=run_name):
        mlflow.log_params(params)
        mlflow.log_metrics({k.replace("@", "_at"): float(v) for k, v in metrics.items()})
        for artifact in artifacts:
            mlflow.log_artifact(str(artifact))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--mlflow-uri", default=None)
    parser.add_argument("--no-mlflow", action="store_true")
    args = parser.parse_args()

    settings = Settings()
    factory = create_session_factory(settings.database_url)
    embeddings = EmbeddingClient(settings.ollama_base_url, settings.effective_embedding_model)

    rows: list[GateRow] = []
    for spec in REPOS:
        repo_rows = score_repo(spec, factory, embeddings)
        print(f"[{spec.name}] scored {len(repo_rows)} questions")
        rows.extend(repo_rows)

    names = [spec.name for spec in REPOS]
    by_repo = {name: [r for r in rows if r.repo == name] for name in names}
    sweeps = {name: {gate: sweep(by_repo[name], gate) for gate in GATE_TYPES} for name in names}
    lexical = {name: rates(by_repo[name], "lexical") for name in names}
    cross = cross_repo(sweeps, names)

    questions = {}
    for spec in REPOS:
        for q in load_golden(spec.golden):
            questions[q["id"]] = q["question"]

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = args.out / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    write_sweep_csv(out_dir / "gate_sweep.csv", sweeps)
    write_questions_csv(out_dir / "gate_scores.csv", rows)
    plot(out_dir / "gate_plot.png", sweeps, lexical)
    summary = markdown(rows, sweeps, lexical, cross, worst_cases(rows), score_table(rows), questions)
    summary_path = out_dir / "gate_summary.md"
    summary_path.write_text(summary, encoding="utf-8")
    (out_dir / "gate_summary.json").write_text(json.dumps({"cross": cross, "lexical": lexical}, indent=2),
                                               encoding="utf-8")
    print(f"Wrote {summary_path}")

    if not args.no_mlflow:
        for c in cross:
            run = f"tune-{c['tune']}-test-{c['test']}-{c['gate']}"
            metrics = {"held_oos_refusal": c["held_oos"], "held_false_refusal": c["held_false"],
                       "tune_oos_refusal": c["tune_oos"], "tune_false_refusal": c["tune_false"]}
            log_mlflow(args.mlflow_uri, run, {"tune_repo": c["tune"], "test_repo": c["test"], "gate": c["gate"],
                                              "threshold": c["threshold"], "max_false_refusal": MAX_FALSE_REFUSAL},
                       metrics, [summary_path, out_dir / "gate_plot.png"])


if __name__ == "__main__":
    main()
