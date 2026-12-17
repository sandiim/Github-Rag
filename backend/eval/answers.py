"""Pure helpers for the end-to-end answer evaluation (Phase 2B). No database or model access."""

from __future__ import annotations

import json
import random

from eval.metrics import mean

INSUFFICIENT_TEXT = "There is not enough information in the provided repository context to answer."
VARIANTS: tuple[str, ...] = ("v1", "v2")  # v1 = lexical gate, v2 = lexical AND similarity >= 0.50


def stratified_sample(items: list[dict], n: int, seed: int) -> list[dict]:
    """Pick n items with per-type quotas proportional to type counts, using a fixed seed.

    Quotas are floor(n * count / total); the remainder goes to the types with the largest
    fractional parts (ties by type name). Requires n < total so every quota fits its pool.
    """
    if not 0 < n < len(items):
        raise ValueError("sample size must be between 1 and len(items) - 1")
    types = sorted({q["type"] for q in items})
    counts = {t: sum(1 for q in items if q["type"] == t) for t in types}
    total = len(items)
    quota = {t: n * counts[t] // total for t in types}
    remainder = n - sum(quota.values())
    for t in sorted(types, key=lambda t: (-(n * counts[t] % total), t))[:remainder]:
        quota[t] += 1
    rng = random.Random(seed)
    chosen: list[dict] = []
    for t in types:
        pool = sorted((q for q in items if q["type"] == t), key=lambda q: q["id"])
        chosen.extend(rng.sample(pool, quota[t]))
    return chosen


def classify_outcome(body: bytes | None, text: str) -> tuple[str, bool]:
    """Classify one completion call. Returns (outcome, parse_failure).

    body is the raw HTTP body captured from the model call, or None when no call was made
    (the lexical gate refused inside CompletionClient.answer).
    outcome is one of: gate_refused, parse_failure, insufficient, rejected, answered.
    - parse_failure: the body or the JSON sections did not parse. completion.py turns this
      into INSUFFICIENT silently, so it is recorded here separately.
    - insufficient: the model returned an empty sections array.
    - rejected: the model returned sections, but none survived the citation or identifier
      checks, so the user sees INSUFFICIENT.
    """
    if body is None:
        return "gate_refused", False
    try:
        sections = json.loads(json.loads(body)["choices"][0]["message"]["content"])["sections"]
    except (KeyError, IndexError, TypeError, ValueError):
        return "parse_failure", True
    if not isinstance(sections, list):
        return "parse_failure", True
    if not sections:
        return "insufficient", False
    if text == INSUFFICIENT_TEXT:
        return "rejected", False
    return "answered", False


def gate_refused(row: dict, variant: str) -> bool:
    return row["gate_v1_refused"] if variant == "v1" else row["gate_v2_refused"]


def final_refused(row: dict, variant: str) -> bool:
    """User-visible refusal: the gate refused, or the completion did not answer."""
    return gate_refused(row, variant) or row["outcome"] != "answered"


def variant_metrics(rows: list[dict], variant: str) -> dict[str, float]:
    oos = [r for r in rows if not r["in_scope"]]
    ins = [r for r in rows if r["in_scope"]]
    nan = float("nan")
    passed = [r for r in oos if not gate_refused(r, variant)]
    answered_ins = [r for r in ins if r["outcome"] == "answered"]
    answered_all = [r for r in rows if r["outcome"] == "answered"]
    emitted = sum(r["emitted_markers"] for r in answered_all)
    valid = sum(r["valid_markers"] for r in answered_all)
    return {
        "n_oos": len(oos),
        "n_in_scope": len(ins),
        "oos_final_refusal": mean([float(final_refused(r, variant)) for r in oos]) if oos else nan,
        "in_scope_final_false_refusal": mean([float(final_refused(r, variant)) for r in ins]) if ins else nan,
        "oos_passed_gate": len(passed),
        "llm_only_oos_refusal": (mean([float(r["outcome"] != "answered") for r in passed])
                                 if passed else nan),
        "citation_validity": valid / emitted if emitted else nan,
        "in_scope_gold_hit": (mean([float(bool(r["gold_hit"])) for r in answered_ins])
                              if answered_ins else nan),
        "parse_failures": sum(1 for r in rows if r["parse_failure"]),
        "parse_failures_in_scope": sum(1 for r in ins if r["parse_failure"]),
    }
