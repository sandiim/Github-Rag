"""Pure helpers for Phase 2C (RAGAS). No RAGAS, model or database access."""

from __future__ import annotations

import math
import random
import re

from eval.metrics import bootstrap_ci, mean

CITATION_MARKER = re.compile(r"\[\d+\]")
BOOTSTRAP_RESAMPLES = 1000
BOOTSTRAP_SEED = 20260101

REQUIRED_FIELDS = ("retrieved", "gold", "question", "answer", "gold_hit", "outcome", "in_scope")


def strip_citation_markers(text: str) -> str:
    """Remove the model's [n] source markers so the judge sees plain answer text."""
    return re.sub(r"\s+", " ", CITATION_MARKER.sub("", text)).strip()


def select_answered_in_scope(rows: list[dict]) -> list[dict]:
    """Answered in-scope rows from Phase 2B. Refusals are already measured in 2B.

    Rows are filtered first and only the selected rows are validated: out-of-scope and refused rows
    are not used here, so they may lack the Phase 2B fields. If the file holds several rows for one
    repo and id (a re-run appends), the last one wins.
    """
    latest: dict[tuple, dict] = {}
    for row in rows:
        latest[(row.get("repo"), row.get("id"))] = row
    selected = [r for r in latest.values() if r.get("in_scope") and r.get("outcome") == "answered"]
    for row in selected:
        missing = [f for f in REQUIRED_FIELDS if f not in row]
        if missing:
            raise ValueError(f"{row.get('repo')}:{row.get('id')} lacks {missing}; re-run Phase 2B to add them")
    return [r for r in selected if r["retrieved"]]


def pearson(xs: list[float], ys: list[float]) -> float:
    """Pearson correlation. NaN when fewer than two points or when one side is constant."""
    if len(xs) != len(ys):
        raise ValueError("series must have equal length")
    n = len(xs)
    if n < 2:
        return float("nan")
    mx, my = mean(xs), mean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return float("nan")
    return sxy / math.sqrt(sxx * syy)


def sanity_sample(rows: list[dict], n: int, seed: int) -> list[dict]:
    pool = sorted(rows, key=lambda r: (r["repo"], r["id"]))
    return random.Random(seed).sample(pool, min(n, len(pool)))


def least_faithful(rows: list[dict], n: int) -> list[dict]:
    scored = [r for r in rows if r.get("faithfulness") is not None and not math.isnan(r["faithfulness"])]
    return sorted(scored, key=lambda r: (r["faithfulness"], r["repo"], r["id"]))[:n]


def group_stats(rows: list[dict], metric: str, key: str) -> dict[str, dict[str, float]]:
    """Mean and 95% bootstrap CI of one metric, per group value of key. NaN values are skipped."""
    groups: dict[str, list[float]] = {}
    for row in rows:
        value = row.get(metric)
        if value is None or math.isnan(value):
            continue
        groups.setdefault(row[key], []).append(value)
    out = {}
    for name, values in sorted(groups.items()):
        lo, hi = bootstrap_ci(values, BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED)
        out[name] = {"n": len(values), "mean": mean(values), "ci_lo": lo, "ci_hi": hi}
    return out
