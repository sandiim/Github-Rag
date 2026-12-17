import math

import pytest

from eval.ragas_stats import (
    group_stats,
    least_faithful,
    pearson,
    select_answered_in_scope,
    strip_citation_markers,
)


def test_strip_markers_and_whitespace():
    assert strip_citation_markers("Escapes text [1] and more [2][3].") == "Escapes text and more ."


def test_pearson_perfect_and_constant():
    assert pearson([1, 2, 3], [2, 4, 6]) == pytest.approx(1.0)
    assert pearson([1, 2, 3], [3, 2, 1]) == pytest.approx(-1.0)
    assert math.isnan(pearson([1, 1, 1], [0, 1, 0]))
    assert math.isnan(pearson([1], [1]))


def test_out_of_scope_rows_without_phase2b_fields_are_not_validated():
    old_oos = {"repo": "m", "id": "O01", "in_scope": False, "outcome": "gate_refused"}
    current = {"repo": "m", "id": "F01", "in_scope": True, "outcome": "answered",
               "retrieved": [{"text": "c"}], "gold": [], "question": "q", "answer": "a", "gold_hit": True}
    assert [r["id"] for r in select_answered_in_scope([old_oos, current])] == ["F01"]


def test_last_row_per_question_wins():
    base = {"repo": "m", "id": "F01", "in_scope": True, "outcome": "answered", "question": "q",
            "answer": "a", "gold_hit": True, "gold": []}
    old = dict(base)  # an older row without retrieved: superseded by the re-run below
    new = dict(base, retrieved=[{"text": "c"}])
    selected = select_answered_in_scope([old, new])
    assert len(selected) == 1 and selected[0]["retrieved"] == [{"text": "c"}]


def test_select_keeps_answered_in_scope_only():
    base = {"retrieved": [{"text": "x"}], "gold": [], "question": "q", "answer": "a", "gold_hit": True,
            "outcome": "answered", "in_scope": True}
    rows = [dict(base, id="a"), dict(base, id="b", outcome="insufficient"),
            dict(base, id="c", in_scope=False), dict(base, id="d", retrieved=[])]
    assert [r["id"] for r in select_answered_in_scope(rows)] == ["a"]


def test_select_rejects_rows_without_phase_2b_fields():
    with pytest.raises(ValueError):
        select_answered_in_scope([{"repo": "m", "id": "x", "in_scope": True, "outcome": "answered"}])


def test_least_faithful_skips_nan_and_sorts():
    rows = [{"repo": "m", "id": "a", "faithfulness": 0.9},
            {"repo": "m", "id": "b", "faithfulness": 0.2},
            {"repo": "m", "id": "c", "faithfulness": float("nan")},
            {"repo": "m", "id": "d", "faithfulness": 0.5}]
    assert [r["id"] for r in least_faithful(rows, 2)] == ["b", "d"]


def test_group_stats_per_group_with_ci():
    rows = [{"type": "factual", "faithfulness": v} for v in (1.0, 0.5, 0.75)] + \
           [{"type": "paraphrase", "faithfulness": float("nan")}]
    stats = group_stats(rows, "faithfulness", "type")
    assert stats["factual"]["n"] == 3
    assert stats["factual"]["mean"] == pytest.approx(0.75)
    assert stats["factual"]["ci_lo"] <= 0.75 <= stats["factual"]["ci_hi"]
    assert "paraphrase" not in stats  # all NaN, so skipped
