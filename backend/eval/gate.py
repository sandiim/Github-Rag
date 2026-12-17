"""Pure gate-threshold logic: no database or model access.

A gate decides whether to refuse a question. A refusal means "the repo cannot answer this".
Two gate families are swept:
- similarity: refuse when the best dense cosine similarity is below the threshold.
- lexical_and_similarity: refuse when has_direct_evidence fails OR similarity is below the threshold.
The lexical gate alone is reported as a single baseline point (it has no threshold).
"""

from __future__ import annotations

from dataclasses import dataclass

from eval.metrics import mean

GATE_TYPES: tuple[str, ...] = ("similarity", "lexical_and_similarity")
MAX_FALSE_REFUSAL = 0.05  # selection constraint: in-scope refusal must stay at or below this
THRESHOLDS: tuple[float, ...] = tuple(round(0.30 + 0.01 * i, 2) for i in range(61))  # 0.30 .. 0.90


@dataclass(frozen=True)
class GateRow:
    id: str
    repo: str
    subtype: str  # "in-scope", "original", "easy" or "near"
    in_scope: bool
    similarity: float  # best dense cosine similarity on the c80-o10 index
    lexical: bool  # has_direct_evidence on hybrid top-6 chunks


def refused(gate: str, row: GateRow, threshold: float) -> bool:
    if gate == "similarity":
        return row.similarity < threshold
    if gate == "lexical_and_similarity":
        return (not row.lexical) or row.similarity < threshold
    if gate == "lexical":
        return not row.lexical
    raise ValueError(f"unknown gate {gate}")


def rates(rows: list[GateRow], gate: str, threshold: float | None = None) -> tuple[float, float]:
    """(out-of-scope refusal rate, in-scope false refusal rate)."""
    t = threshold if threshold is not None else 0.0
    oos = [float(refused(gate, r, t)) for r in rows if not r.in_scope]
    ins = [float(refused(gate, r, t)) for r in rows if r.in_scope]
    nan = float("nan")  # an empty group has no rate
    return (mean(oos) if oos else nan), (mean(ins) if ins else nan)


def sweep(rows: list[GateRow], gate: str) -> list[dict]:
    out = []
    for t in THRESHOLDS:
        oos_ref, false_ref = rates(rows, gate, t)
        out.append({"gate": gate, "threshold": t, "oos_refusal": oos_ref, "false_refusal": false_ref})
    return out


def choose_threshold(sweep_rows: list[dict], max_false_refusal: float = MAX_FALSE_REFUSAL) -> dict:
    """Highest OOS refusal among thresholds whose in-scope false refusal is within the limit.

    Ties go to the lower threshold (least strict). If no threshold meets the limit, return the
    one with the lowest false refusal (ties to the lower threshold).
    """
    allowed = [r for r in sweep_rows if r["false_refusal"] <= max_false_refusal + 1e-12]
    if allowed:
        return max(allowed, key=lambda r: (r["oos_refusal"], -r["threshold"]))
    return min(sweep_rows, key=lambda r: (r["false_refusal"], r["threshold"]))


def at_threshold(sweep_rows: list[dict], threshold: float) -> dict:
    return next(r for r in sweep_rows if abs(r["threshold"] - threshold) < 1e-9)
