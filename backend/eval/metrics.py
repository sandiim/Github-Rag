"""Pure retrieval metrics over chunk-level gold spans. No database or model access.

A retrieved chunk is a *hit* for a gold span when at least HIT_THRESHOLD of the gold
span's lines fall inside the chunk's inclusive line range (same file only).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

HIT_THRESHOLD = 0.5


@dataclass(frozen=True)
class Span:
    path: str
    start_line: int
    end_line: int


def gold_overlap(gold: Span, chunk: Span) -> float:
    """Fraction of the gold span's lines that the chunk contains (0.0 for other files)."""
    if gold.path != chunk.path:
        return 0.0
    shared = min(gold.end_line, chunk.end_line) - max(gold.start_line, chunk.start_line) + 1
    if shared <= 0:
        return 0.0
    return shared / (gold.end_line - gold.start_line + 1)


def covered_gold(chunk: Span, gold: list[Span]) -> list[int]:
    """Indexes of gold spans that this chunk counts as a hit for."""
    return [i for i, span in enumerate(gold) if gold_overlap(span, chunk) >= HIT_THRESHOLD]


def hit_at_k(ranked: list[Span], gold: list[Span], k: int) -> float:
    """1.0 if any of the top-k chunks hits any gold span, else 0.0."""
    return 1.0 if any(covered_gold(chunk, gold) for chunk in ranked[:k]) else 0.0


def recall_at_k(ranked: list[Span], gold: list[Span], k: int) -> float:
    """Share of gold spans hit by at least one of the top-k chunks."""
    if not gold:
        raise ValueError("recall is undefined without gold spans")
    found: set[int] = set()
    for chunk in ranked[:k]:
        found.update(covered_gold(chunk, gold))
    return len(found) / len(gold)


def reciprocal_rank(ranked: list[Span], gold: list[Span]) -> float:
    """1 / rank of the first chunk that hits any gold span, over the ranked list given."""
    for rank, chunk in enumerate(ranked, start=1):
        if covered_gold(chunk, gold):
            return 1.0 / rank
    return 0.0


def first_hit_rank(ranked: list[Span], gold: list[Span]) -> int | None:
    """1-based rank of the first chunk that hits any gold span, or None if nothing hits."""
    for rank, chunk in enumerate(ranked, start=1):
        if covered_gold(chunk, gold):
            return rank
    return None


def ndcg_at_k(ranked: list[Span], gold: list[Span], k: int) -> float:
    """Binary-relevance nDCG@k.

    A chunk is relevant when it hits a gold span that no earlier chunk has already
    credited, so duplicate chunks for the same span earn nothing. The ideal ranking
    places min(k, len(gold)) relevant chunks first.
    """
    if not gold:
        raise ValueError("nDCG is undefined without gold spans")
    credited: set[int] = set()
    dcg = 0.0
    for rank, chunk in enumerate(ranked[:k], start=1):
        fresh = [i for i in covered_gold(chunk, gold) if i not in credited]
        if fresh:
            credited.add(fresh[0])
            dcg += 1.0 / math.log2(rank + 1)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(k, len(gold)) + 1))
    return dcg / ideal


def retrieved_lines(ranked: list[Span]) -> int:
    """Total lines across all returned chunks (overlapping lines count twice)."""
    return sum(chunk.end_line - chunk.start_line + 1 for chunk in ranked)


def context_precision(ranked: list[Span], gold: list[Span]) -> float:
    """Distinct gold lines covered by the returned chunks / total returned lines.

    A gold line counts as covered when some returned chunk in the same file contains it.
    Returns 0.0 when nothing is returned.
    """
    total = retrieved_lines(ranked)
    if total == 0:
        return 0.0
    covered: set[tuple[str, int]] = set()
    for span in gold:
        for chunk in ranked:
            if chunk.path != span.path:
                continue
            for line in range(max(span.start_line, chunk.start_line), min(span.end_line, chunk.end_line) + 1):
                covered.add((span.path, line))
    return len(covered) / total


def score_question(ranked: list[Span], gold: list[Span], ks: tuple[int, ...] = (1, 3, 6)) -> dict[str, float]:
    """All answerable-question metrics for one ranked result list."""
    row: dict[str, float] = {"mrr": reciprocal_rank(ranked, gold)}
    for k in ks:
        row[f"hit@{k}"] = hit_at_k(ranked, gold, k)
        row[f"recall@{k}"] = recall_at_k(ranked, gold, k)
        row[f"ndcg@{k}"] = ndcg_at_k(ranked, gold, k)
    row["context_precision"] = context_precision(ranked, gold)
    return row


def mean(values: list[float]) -> float:
    if not values:
        raise ValueError("mean of an empty list")
    return sum(values) / len(values)


def holm_bonferroni(pvalues: list[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values, returned in the input order."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adjusted[i] = running
    return adjusted


def bootstrap_ci(values: list[float], resamples: int = 1000, seed: int = 0,
                 alpha: float = 0.05) -> tuple[float, float]:
    """Percentile bootstrap confidence interval for the mean (default 95%)."""
    if not values:
        raise ValueError("bootstrap needs at least one value")
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    lo = means[int((alpha / 2) * resamples)]
    hi = means[min(resamples - 1, int((1 - alpha / 2) * resamples) - 1)]
    return lo, hi


def paired_bootstrap_pvalue(a: list[float], b: list[float], resamples: int = 1000, seed: int = 0) -> float:
    """Two-sided paired bootstrap p-value for mean(a) - mean(b) == 0.

    The per-question differences are centred on zero and resampled. The p-value is the
    share of resampled |mean| values at least as large as the observed |mean|, with +1
    smoothing so it is never exactly 0.
    """
    if len(a) != len(b) or not a:
        raise ValueError("paired samples must be non-empty and equal length")
    diffs = [x - y for x, y in zip(a, b, strict=True)]
    n = len(diffs)
    observed = sum(diffs) / n
    centred = [d - observed for d in diffs]
    rng = random.Random(seed)
    extreme = 0
    for _ in range(resamples):
        resampled_mean = sum(centred[rng.randrange(n)] for _ in range(n)) / n
        if abs(resampled_mean) >= abs(observed):
            extreme += 1
    return (extreme + 1) / (resamples + 1)
