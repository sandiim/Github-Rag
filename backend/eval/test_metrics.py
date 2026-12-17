import math

import pytest

from eval.metrics import (
    Span,
    bootstrap_ci,
    context_precision,
    first_hit_rank,
    gold_overlap,
    holm_bonferroni,
    paired_bootstrap_pvalue,
    hit_at_k,
    mean,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
    retrieved_lines,
    score_question,
)

GOLD_A = Span("a.py", 10, 19)  # 10 lines
GOLD_B = Span("b.py", 1, 4)


def test_overlap_is_fraction_of_gold_lines():
    assert gold_overlap(GOLD_A, Span("a.py", 1, 80)) == 1.0
    assert gold_overlap(GOLD_A, Span("a.py", 15, 80)) == pytest.approx(0.5)
    assert gold_overlap(GOLD_A, Span("a.py", 20, 30)) == 0.0


def test_overlap_is_zero_for_other_file():
    assert gold_overlap(GOLD_A, Span("b.py", 10, 19)) == 0.0


def test_chunk_below_half_overlap_is_not_a_hit():
    # Shares 4 of 10 gold lines (40%) -> miss.
    ranked = [Span("a.py", 16, 40)]
    assert hit_at_k(ranked, [GOLD_A], 1) == 0.0


def test_chunk_at_exact_half_overlap_is_a_hit():
    ranked = [Span("a.py", 15, 40)]  # shares 5 of 10 lines
    assert hit_at_k(ranked, [GOLD_A], 1) == 1.0


def test_hit_at_k_respects_cutoff():
    ranked = [Span("x.py", 1, 5), Span("a.py", 10, 19)]
    assert hit_at_k(ranked, [GOLD_A], 1) == 0.0
    assert hit_at_k(ranked, [GOLD_A], 2) == 1.0


def test_recall_counts_distinct_gold_spans():
    ranked = [Span("a.py", 10, 19), Span("b.py", 1, 4), Span("a.py", 10, 19)]
    assert recall_at_k(ranked, [GOLD_A, GOLD_B], 3) == 1.0
    assert recall_at_k(ranked, [GOLD_A, GOLD_B], 1) == 0.5


def test_recall_requires_gold():
    with pytest.raises(ValueError):
        recall_at_k([], [], 3)


def test_reciprocal_rank_first_hit():
    ranked = [Span("x.py", 1, 5), Span("y.py", 1, 5), Span("a.py", 10, 19)]
    assert reciprocal_rank(ranked, [GOLD_A]) == pytest.approx(1 / 3)
    assert reciprocal_rank(ranked[:2], [GOLD_A]) == 0.0


def test_ndcg_perfect_ranking_is_one():
    ranked = [Span("a.py", 10, 19), Span("b.py", 1, 4)]
    assert ndcg_at_k(ranked, [GOLD_A, GOLD_B], 2) == pytest.approx(1.0)


def test_ndcg_single_gold_at_rank_two():
    ranked = [Span("x.py", 1, 5), Span("a.py", 10, 19)]
    expected = (1 / math.log2(3)) / (1 / math.log2(2))
    assert ndcg_at_k(ranked, [GOLD_A], 2) == pytest.approx(expected)


def test_ndcg_duplicate_chunk_for_same_span_earns_nothing():
    ranked = [Span("a.py", 10, 19), Span("a.py", 10, 19)]
    dcg = 1.0
    assert ndcg_at_k(ranked, [GOLD_A], 2) == pytest.approx(dcg / 1.0)


def test_ndcg_ideal_uses_min_of_k_and_gold_count():
    # Two gold spans, k=1: ideal is just the first position, so one hit is perfect.
    ranked = [Span("a.py", 10, 19)]
    assert ndcg_at_k(ranked, [GOLD_A, GOLD_B], 1) == pytest.approx(1.0)


def test_ndcg_no_hits_is_zero():
    assert ndcg_at_k([Span("x.py", 1, 5)], [GOLD_A], 3) == 0.0


def test_score_question_contains_all_keys():
    row = score_question([Span("a.py", 10, 19)], [GOLD_A])
    expected = {"mrr", "context_precision"} | {f"{m}@{k}" for m in ("hit", "recall", "ndcg") for k in (1, 3, 6)}
    assert set(row) == expected
    assert row["hit@1"] == 1.0 and row["mrr"] == 1.0


def test_mean_rejects_empty():
    assert mean([0.0, 1.0]) == 0.5
    with pytest.raises(ValueError):
        mean([])


def test_first_hit_rank_is_one_based_or_none():
    ranked = [Span("x.py", 1, 5), Span("a.py", 10, 19)]
    assert first_hit_rank(ranked, [GOLD_A]) == 2
    assert first_hit_rank(ranked[:1], [GOLD_A]) is None


def test_holm_matches_hand_computed_example():
    # Sorted: 0.005*4=0.02, 0.01*3=0.03, 0.03*2=0.06, 0.04*1=0.04 -> running max 0.06 at the end.
    adjusted = holm_bonferroni([0.01, 0.04, 0.03, 0.005])
    assert adjusted == [pytest.approx(0.03), pytest.approx(0.06), pytest.approx(0.06), pytest.approx(0.02)]


def test_holm_caps_at_one():
    assert holm_bonferroni([0.9, 0.8]) == [1.0, 1.0]


def test_bootstrap_ci_constant_values_collapse():
    assert bootstrap_ci([0.5] * 20, resamples=200, seed=1) == (0.5, 0.5)


def test_bootstrap_ci_brackets_mean_and_is_seeded():
    values = [1.0] * 12 + [0.0] * 8
    lo, hi = bootstrap_ci(values, resamples=1000, seed=7)
    assert lo < mean(values) < hi
    assert bootstrap_ci(values, resamples=1000, seed=7) == (lo, hi)


def test_bootstrap_ci_rejects_empty():
    with pytest.raises(ValueError):
        bootstrap_ci([], resamples=10)


def test_paired_pvalue_identical_samples_is_one():
    assert paired_bootstrap_pvalue([1.0, 0.0, 1.0], [1.0, 0.0, 1.0], resamples=200) == 1.0


def test_paired_pvalue_clear_difference_is_small():
    a = [1.0] * 10
    b = [0.0] * 10
    assert paired_bootstrap_pvalue(a, b, resamples=1000, seed=3) < 0.01


def test_paired_pvalue_requires_matching_lengths():
    with pytest.raises(ValueError):
        paired_bootstrap_pvalue([1.0], [1.0, 0.0], resamples=10)


def test_retrieved_lines_counts_inclusive_ranges():
    assert retrieved_lines([Span("a.py", 1, 10), Span("b.py", 5, 5)]) == 11
    assert retrieved_lines([]) == 0


def test_precision_is_covered_gold_lines_over_retrieved_lines():
    # Chunk 1..40 (40 lines) covers all 10 gold lines of GOLD_A -> 10 / 40.
    assert context_precision([Span("a.py", 1, 40)], [GOLD_A]) == pytest.approx(10 / 40)


def test_precision_counts_gold_lines_once_across_overlapping_chunks():
    # Two overlapping chunks each cover 15..19; distinct covered gold lines = 10..19 (10 lines).
    ranked = [Span("a.py", 10, 19), Span("a.py", 10, 19)]
    assert context_precision(ranked, [GOLD_A]) == pytest.approx(10 / 20)


def test_precision_zero_when_nothing_retrieved_or_no_overlap():
    assert context_precision([], [GOLD_A]) == 0.0
    assert context_precision([Span("x.py", 1, 5)], [GOLD_A]) == 0.0


def test_precision_penalises_large_chunks_with_little_gold():
    small = context_precision([Span("a.py", 10, 19)], [GOLD_A])
    large = context_precision([Span("a.py", 1, 200)], [GOLD_A])
    assert small == 1.0 and large == pytest.approx(10 / 200)
