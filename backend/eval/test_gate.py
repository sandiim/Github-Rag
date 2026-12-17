import pytest

from eval.gate import (
    THRESHOLDS,
    GateRow,
    at_threshold,
    choose_threshold,
    rates,
    refused,
    sweep,
)


def row(rid, in_scope, sim, lexical):
    return GateRow(id=rid, repo="r", subtype="in-scope" if in_scope else "easy",
                   in_scope=in_scope, similarity=sim, lexical=lexical)


def test_threshold_grid_is_030_to_090_step_001():
    assert len(THRESHOLDS) == 61
    assert THRESHOLDS[0] == 0.30 and THRESHOLDS[-1] == 0.90
    assert THRESHOLDS[1] == 0.31


def test_similarity_refuses_below_threshold_only():
    r = row("x", True, 0.50, True)
    assert refused("similarity", r, 0.50) is False  # equal to threshold passes
    assert refused("similarity", r, 0.51) is True


def test_lexical_and_similarity_refuses_if_either_fails():
    assert refused("lexical_and_similarity", row("a", True, 0.9, False), 0.3) is True
    assert refused("lexical_and_similarity", row("b", True, 0.2, True), 0.3) is True
    assert refused("lexical_and_similarity", row("c", True, 0.9, True), 0.3) is False


def test_lexical_baseline_ignores_similarity():
    assert refused("lexical", row("a", False, 0.99, True), 0.9) is False
    assert refused("lexical", row("b", False, 0.01, False), 0.9) is True


def test_rates_split_oos_and_in_scope():
    rows = [row("i1", True, 0.8, True), row("i2", True, 0.2, True),
            row("o1", False, 0.7, False), row("o2", False, 0.1, False)]
    oos_ref, false_ref = rates(rows, "similarity", 0.5)
    assert oos_ref == pytest.approx(0.5)  # o1 (0.7) passes the similarity gate, o2 (0.1) is refused
    assert false_ref == pytest.approx(0.5)  # i2 (0.2) is refused, i1 (0.8) passes


def test_sweep_is_monotone_for_similarity():
    rows = [row("i", True, 0.8, True), row("o", False, 0.4, False)]
    points = sweep(rows, "similarity")
    oos = [p["oos_refusal"] for p in points]
    false = [p["false_refusal"] for p in points]
    assert oos == sorted(oos)  # higher threshold refuses more
    assert false == sorted(false)


def test_choose_threshold_respects_false_refusal_limit():
    sweep_rows = [
        {"threshold": 0.4, "oos_refusal": 0.9, "false_refusal": 0.20},  # too many false refusals
        {"threshold": 0.5, "oos_refusal": 0.7, "false_refusal": 0.04},
        {"threshold": 0.6, "oos_refusal": 0.8, "false_refusal": 0.05},
        {"threshold": 0.7, "oos_refusal": 0.8, "false_refusal": 0.10},
    ]
    chosen = choose_threshold(sweep_rows)
    assert chosen["threshold"] == 0.6  # best OOS refusal within the 5% limit


def test_choose_threshold_ties_go_to_lower_threshold():
    sweep_rows = [
        {"threshold": 0.5, "oos_refusal": 0.8, "false_refusal": 0.0},
        {"threshold": 0.6, "oos_refusal": 0.8, "false_refusal": 0.0},
    ]
    assert choose_threshold(sweep_rows)["threshold"] == 0.5


def test_choose_threshold_falls_back_to_lowest_false_refusal():
    sweep_rows = [
        {"threshold": 0.5, "oos_refusal": 0.9, "false_refusal": 0.30},
        {"threshold": 0.6, "oos_refusal": 0.5, "false_refusal": 0.20},
    ]
    assert choose_threshold(sweep_rows)["threshold"] == 0.6


def test_at_threshold_finds_grid_point():
    points = sweep([row("i", True, 0.8, True)], "similarity")
    assert at_threshold(points, 0.5)["threshold"] == 0.5
