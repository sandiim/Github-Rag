import json

import pytest

from eval.answers import INSUFFICIENT_TEXT, classify_outcome, stratified_sample, variant_metrics


def body(content):
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


def test_no_body_means_gate_refused():
    assert classify_outcome(None, INSUFFICIENT_TEXT) == ("gate_refused", False)


def test_bad_outer_json_is_parse_failure():
    assert classify_outcome(b"not json", INSUFFICIENT_TEXT) == ("parse_failure", True)


def test_bad_inner_json_is_parse_failure():
    assert classify_outcome(body("{not json"), INSUFFICIENT_TEXT) == ("parse_failure", True)


def test_sections_not_a_list_is_parse_failure():
    assert classify_outcome(body(json.dumps({"sections": "x"})), INSUFFICIENT_TEXT) == ("parse_failure", True)


def test_empty_sections_is_model_insufficient():
    assert classify_outcome(body(json.dumps({"sections": []})), INSUFFICIENT_TEXT) == ("insufficient", False)


def test_sections_dropped_by_guards_is_rejected():
    assert classify_outcome(body(json.dumps({"sections": [{"text": "x", "source_ids": []}]})),
                            INSUFFICIENT_TEXT) == ("rejected", False)


def test_rendered_sections_are_answered():
    assert classify_outcome(body(json.dumps({"sections": [{"text": "x", "source_ids": [1]}]})),
                            "x [1]") == ("answered", False)


def test_stratified_sample_size_and_determinism():
    items = [{"id": f"a{i}", "type": "factual"} for i in range(10)] + \
            [{"id": f"b{i}", "type": "implementation"} for i in range(6)] + \
            [{"id": f"c{i}", "type": "paraphrase"} for i in range(4)]
    first = stratified_sample(items, 5, seed=7)
    assert len(first) == 5
    assert [q["id"] for q in first] == [q["id"] for q in stratified_sample(items, 5, seed=7)]


def test_stratified_sample_quotas_are_proportional():
    items = [{"id": f"a{i}", "type": "factual"} for i in range(10)] + \
            [{"id": f"b{i}", "type": "implementation"} for i in range(10)]
    picked = stratified_sample(items, 4, seed=1)
    kinds = [q["type"] for q in picked]
    assert kinds.count("factual") == 2 and kinds.count("implementation") == 2


def test_stratified_sample_rejects_full_sample():
    items = [{"id": "a", "type": "factual"}, {"id": "b", "type": "factual"}]
    with pytest.raises(ValueError):
        stratified_sample(items, 2, seed=0)


def test_variant_metrics_refusal_and_llm_only_rates():
    def r(rid, in_scope, lex_pass, sim_pass, outcome, gold_hit=False, emitted=0, valid=0):
        return {"id": rid, "in_scope": in_scope, "gate_v1_refused": not lex_pass,
                "gate_v2_refused": (not lex_pass) or (not sim_pass), "outcome": outcome,
                "parse_failure": outcome == "parse_failure", "gold_hit": gold_hit,
                "emitted_markers": emitted, "valid_markers": valid}

    rows = [
        r("o1", False, False, False, "gate_refused"),                 # gate refuses: final refused
        r("o2", False, True, True, "answered", emitted=2, valid=2),   # LLM answers OOS: a leak
        r("o3", False, True, False, "insufficient"),                  # passes v1, refused by sim gate in v2
        r("i1", True, True, True, "answered", gold_hit=True, emitted=1, valid=1),
        r("i2", True, True, True, "parse_failure"),
    ]
    v1 = variant_metrics(rows, "v1")
    assert v1["oos_final_refusal"] == pytest.approx(2 / 3)  # o1 gate, o3 insufficient; o2 answered
    assert v1["llm_only_oos_refusal"] == pytest.approx(1 / 2)  # of o2, o3 passed, one refused
    assert v1["in_scope_final_false_refusal"] == pytest.approx(1 / 2)
    assert v1["parse_failures"] == 1 and v1["parse_failures_in_scope"] == 1
    assert v1["citation_validity"] == pytest.approx(1.0)
    assert v1["in_scope_gold_hit"] == pytest.approx(1.0)
    v2 = variant_metrics(rows, "v2")
    assert v2["oos_final_refusal"] == pytest.approx(2 / 3)  # o1 gate, o3 now refused by the similarity gate
    assert v2["oos_passed_gate"] == 1


def test_resume_skips_older_schema_rows(tmp_path):
    from eval.answer_eval import count_older_schema, load_done

    path = tmp_path / "answers.jsonl"
    old = {"repo": "markupsafe", "id": "O01", "in_scope": False, "outcome": "gate_refused"}
    current = {"repo": "markupsafe", "id": "F01", "in_scope": True, "outcome": "answered",
               "retrieved": [], "gold": []}
    path.write_text("\n".join(json.dumps(r) for r in [old, current]) + "\n", encoding="utf-8")
    done = load_done(path)
    assert set(done) == {("markupsafe", "F01")}
    assert count_older_schema(path, done) == 1
