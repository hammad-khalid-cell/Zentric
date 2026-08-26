"""Scoring for the RAG retrieval evaluation.

The eval is only worth running if its arithmetic is right, so the pure half is tested
like any other deterministic logic. No network: `run_cases`/`retrieve` are the impure
boundary and are not exercised here.
"""
import pytest

from app.tools.eval_retrieval import (
    group_by_language,
    rank_of,
    score_results,
    separation,
)


def row(expected, retrieved, language="english", top_distance=None):
    return {"expected_id": expected, "retrieved_ids": retrieved,
            "language": language, "top_distance": top_distance}


def test_rank_is_one_based_because_rank_zero_means_nothing_to_a_reader():
    assert rank_of("faq-002", ["faq-002", "faq-003"]) == 1
    assert rank_of("faq-003", ["faq-002", "faq-003"]) == 2


def test_a_document_that_was_never_retrieved_has_no_rank():
    """None, not a sentinel like 0 or 999 — those quietly become numbers in an average."""
    assert rank_of("faq-099", ["faq-001", "faq-002"]) is None


def test_hit_at_1_and_hit_at_3_measure_different_things():
    """The failure this separates: a retriever that always ranks the answer second
    scores 0% Hit@1 and 100% Hit@3. Reporting only one of them hides it."""
    rows = [row("faq-002", ["faq-001", "faq-002", "faq-003"]) for _ in range(4)]
    scores = score_results(rows)
    assert scores["hit_at_1"] == 0.0
    assert scores["hit_at_3"] == 1.0
    assert scores["mrr"] == pytest.approx(0.5)


def test_a_perfect_retriever_scores_one_across_the_board():
    rows = [row("faq-001", ["faq-001"]), row("faq-002", ["faq-002"])]
    assert score_results(rows) == {"n": 2, "hit_at_1": 1.0, "hit_at_3": 1.0, "mrr": 1.0}


def test_a_complete_miss_contributes_zero_not_an_error():
    rows = [row("faq-001", ["faq-001"]), row("faq-099", ["faq-001", "faq-002"])]
    scores = score_results(rows)
    assert scores["n"] == 2
    assert scores["hit_at_3"] == 0.5
    assert scores["mrr"] == pytest.approx(0.5)


def test_uncovered_cases_are_excluded_from_accuracy():
    """A question no FAQ answers has no right document, so scoring it as a miss would
    punish the system for correctly having nothing to say."""
    rows = [row("faq-001", ["faq-001"]), row(None, ["faq-070"])]
    assert score_results(rows)["n"] == 1


def test_an_empty_set_scores_zero_rather_than_dividing_by_zero():
    assert score_results([])["n"] == 0
    assert score_results([row(None, ["faq-070"])])["n"] == 0


def test_languages_are_scored_separately():
    """Roman Urdu against English source documents is the part that can genuinely fail,
    so an average across both would hide exactly the number worth knowing."""
    rows = [
        row("faq-001", ["faq-001"], "english"),
        row("faq-002", ["faq-009", "faq-002"], "roman_urdu"),
    ]
    by_lang = group_by_language(rows)
    assert by_lang["english"]["hit_at_1"] == 1.0
    assert by_lang["roman_urdu"]["hit_at_1"] == 0.0
    assert by_lang["roman_urdu"]["hit_at_3"] == 1.0


def test_separation_reports_a_negative_gap_when_the_two_overlap():
    """A negative gap means answerable and unanswerable questions cannot be told apart
    by distance — so no confidence threshold is safe, which is a finding, not a bug."""
    rows = [
        row("faq-001", ["faq-001"], top_distance=0.80),
        row(None, ["faq-070"], top_distance=0.65),
    ]
    gap = separation(rows)
    assert gap["gap"] == pytest.approx(-0.15)
    assert gap["covered_worst"] == 0.80
    assert gap["uncovered_best"] == 0.65


def test_separation_is_empty_without_both_kinds_of_case():
    assert separation([row("faq-001", ["faq-001"], top_distance=0.5)]) == {}
