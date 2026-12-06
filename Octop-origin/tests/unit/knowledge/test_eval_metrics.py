"""Evaluation metric pure functions and the bundled T2Ranking case set."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from octop.infra.knowledge.citations import CITATIONS_MARKER_PREFIX, CITATIONS_MARKER_SUFFIX
from octop.infra.knowledge.evaluation.metrics import (
    aggregate,
    load_cases,
    parse_citations,
    score_case,
)

ROOT = Path(__file__).resolve().parents[3]
EVAL_JSONL = ROOT / "eval" / "t2ranking.jsonl"
EVAL_CORPUS = ROOT / "eval" / "t2ranking_corpus"


def _marker(citations: list[dict[str, object]]) -> str:
    return f"{CITATIONS_MARKER_PREFIX}{json.dumps(citations, ensure_ascii=False)}{CITATIONS_MARKER_SUFFIX}"


def test_parse_citations_reads_the_dashboard_marker() -> None:
    text = "正文" + _marker([{"kb_id": "k", "doc_id": "d", "filename": "160.md", "page": 3}])
    rows = parse_citations(text)
    assert rows == [{"kb_id": "k", "doc_id": "d", "filename": "160.md", "page": 3}]


def test_parse_citations_tolerates_garbage() -> None:
    assert parse_citations("") == []
    assert parse_citations("no marker here") == []
    assert parse_citations(f"{CITATIONS_MARKER_PREFIX}not-json{CITATIONS_MARKER_SUFFIX}") == []


def test_score_case_measures_recall_and_mrr() -> None:
    case = {"id": "c1", "query": "q", "expect": [{"filename": "a.md"}, {"filename": "b.md"}]}
    citations = [
        {"filename": "a.md"},
        {"filename": "wrong.md"},
        {"filename": "b.md"},
    ]
    result = score_case(case, citations, k=3)
    assert result["recall"] == pytest.approx(1.0)
    assert result["mrr"] == pytest.approx(1.0)
    assert result["passed"] is True


def test_score_case_counts_a_partially_matched_multi_document_case() -> None:
    case = {"id": "c2", "query": "q", "expect": [{"filename": "a.md"}, {"filename": "b.md"}]}
    result = score_case(case, [{"filename": "b.md"}], k=1)
    assert result["recall"] == pytest.approx(0.5)
    assert result["passed"] is True


def test_score_case_fails_when_nothing_expected_is_returned() -> None:
    case = {"id": "c3", "query": "q", "expect": [{"filename": "a.md"}]}
    result = score_case(case, [{"filename": "wrong.md"}], k=1)
    assert result["recall"] == 0.0
    assert result["mrr"] == 0.0
    assert result["passed"] is False


def test_anchor_hit_requires_every_pinned_position() -> None:
    case = {
        "id": "c4",
        "query": "q",
        "expect": [{"filename": "a.md", "anchor": "§1"}, {"filename": "b.md", "anchor": "§2"}],
    }
    partial = score_case(case, [{"filename": "a.md", "anchor": "§1"}], k=1)
    assert partial["anchor_hit"] is False
    assert partial["passed"] is False
    full = score_case(
        case,
        [{"filename": "a.md", "anchor": "§1"}, {"filename": "b.md", "anchor": "§2"}],
        k=2,
    )
    assert full["anchor_hit"] is True


def test_rejection_case_passes_on_empty_retrieval() -> None:
    case = {"id": "r1", "query": "q", "expect": [], "answers": False}
    refused = score_case(case, [], k=8)
    assert refused["passed"] is True
    guessing = score_case(case, [{"filename": "a.md"}], k=8)
    assert guessing["passed"] is False


def test_top_k_is_respected() -> None:
    case = {"id": "c5", "query": "q", "expect": [{"filename": "z.md"}]}
    result = score_case(case, [{"filename": "a.md"}, {"filename": "z.md"}], k=1)
    assert result["passed"] is False


def test_aggregate_splits_categories_and_rejection() -> None:
    results = [
        {
            "category": "anchor",
            "answers": True,
            "recall": 1.0,
            "mrr": 1.0,
            "anchor_hit": True,
            "predicted": [{"filename": "a"}],
            "passed": True,
        },
        {
            "category": "anchor",
            "answers": True,
            "recall": 0.0,
            "mrr": 0.0,
            "anchor_hit": None,
            "predicted": [{"filename": "b"}],
            "passed": False,
        },
        {
            "category": "reject",
            "answers": False,
            "recall": None,
            "mrr": 0.0,
            "anchor_hit": None,
            "predicted": [],
            "passed": True,
        },
    ]
    report = aggregate(results)
    assert report["overall"]["cases"] == 3
    assert report["overall"]["passed"] == 2
    assert report["overall"]["recall"] == pytest.approx(0.5)
    assert report["overall"]["rejection_accuracy"] == pytest.approx(1.0)
    assert report["by_category"]["anchor"]["cases"] == 2
    assert report["by_category"]["reject"]["passed"] == 1


def test_load_cases_skips_comments_and_requires_ids(tmp_path: Path) -> None:
    path = tmp_path / "cases.jsonl"
    path.write_text(
        '# a comment\n\n{"id": "c1", "query": "第一问"}\n{"id": "", "query": "no id"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="missing id"):
        load_cases(str(path))

    good = tmp_path / "ok.jsonl"
    good.write_text('{"id": "c1", "query": "第一问"}\n', encoding="utf-8")
    assert [case["id"] for case in load_cases(str(good))] == ["c1"]


def test_t2ranking_cases_reference_corpus_files() -> None:
    """Every expected filename must exist in the bundled corpus directory."""
    if not EVAL_JSONL.exists() or not EVAL_CORPUS.exists():
        pytest.skip("T2Ranking evaluation data is not present (gitignored corpus)")
    cases = load_cases(str(EVAL_JSONL))
    assert len(cases) == 100
    assert all(case.get("answers", True) for case in cases)
    missing = [
        (case["id"], row["filename"])
        for case in cases
        for row in case.get("expect", [])
        if not (EVAL_CORPUS / str(row["filename"])).exists()
    ]
    assert not missing, f"{len(missing)} expectations point outside the corpus"
