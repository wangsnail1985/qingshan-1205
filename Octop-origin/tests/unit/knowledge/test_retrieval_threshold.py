"""The two cosine floors turn an unanswerable query into no context.

Uses a stub index so the behaviour is observable without a model: when
nothing clears ``knowledge_retrieval_min_similarity`` the retrieval returns
an empty string (the "reject" outcome), and once the base covers the
question individual vector hits only need the softer hit-level floor.
"""

from __future__ import annotations

from typing import Any

import pytest

from octop.infra.knowledge.index import Hit
from octop.infra.knowledge.params import get_advanced_settings


class _StubIndex:
    def __init__(self, hits: list[Hit]) -> None:
        self._hits = hits

    def search(self, _vector: Any, k: int) -> list[Hit]:
        return self._hits[:k]

    def lexicon_search(self, _query: str, k: int, **_kwargs: Any) -> list[Hit]:
        return []


class _StubPageIndex:
    def search_keyword(self, _query: str, _k: int, **_kwargs: Any) -> list[Any]:
        return []

    def search_llm(self, *_args: Any, **_kwargs: Any) -> None:
        return None


class _StubRepo:
    def __init__(self, base: Any, document: Any) -> None:
        self._base = base
        self._document = document

    def list_visible(self, _user_id: int) -> list[Any]:
        return [self._base]

    def list_documents(self, _kb_id: str) -> list[Any]:
        return [self._document]


class _Row:
    def __init__(self, **kwargs: Any) -> None:
        self.__dict__.update(kwargs)


def _settings(values: dict[str, str] | None = None) -> Any:
    stored = values or {}

    class _Settings:
        @staticmethod
        def get(key: str) -> str | None:
            return stored.get(key)

    return _Settings()


def _services(hits: list[Hit], thresholds: dict[str, str] | None = None) -> Any:
    base = _Row(id="K1", name="制度库")
    document = _Row(id="D1", filename="制度.md", path="制度.md", status="ready", is_dir=False)
    return _Row(
        settings_repo=_settings(thresholds),
        provider_repo=None,
        knowledge_repo=_StubRepo(base, document),
    )


def _hit(score: float) -> Hit:
    return Hit(
        chunk_id="D1:0",
        doc_id="D1",
        ordinal=0,
        text="制度正文内容，用于验证阈值。",
        score=score,
        metadata={},
        anchor="§1 第一节",
    )


@pytest.fixture()
def patched(monkeypatch: pytest.MonkeyPatch):
    from octop.infra.knowledge import retrieve as retrieve_module

    def install(hits: list[Hit], thresholds: dict[str, str] | None = None) -> Any:
        services = _services(hits, thresholds)
        monkeypatch.setattr(retrieve_module, "embed_knowledge_texts", lambda _s, _t: [[1.0]])
        monkeypatch.setattr(
            retrieve_module, "open_knowledge_index", lambda _s, _kb: _StubIndex(hits)
        )
        monkeypatch.setattr(retrieve_module, "open_page_index", lambda _s, _kb: _StubPageIndex())
        monkeypatch.setattr(retrieve_module, "graph_enabled", lambda _s: False)
        monkeypatch.setattr(retrieve_module, "assert_knowledge_usable", lambda *_a, **_k: None)
        monkeypatch.setattr(
            retrieve_module,
            "get_rerank_capability",
            lambda *_a, **_k: {"usable": False},
        )
        return services

    return install


def _retrieve(services: Any) -> str:
    from octop.infra.knowledge.retrieve import _retrieve_context_sync

    return _retrieve_context_sync(
        services,
        user_id=1,
        is_admin=False,
        query="制度正文",
        knowledge_base_ids=["K1"],
        knowledge_base_modes=None,
        k=8,
        char_budget=6000,
        locale="zh",
        visible_bases=None,
    )


def test_unanswerable_query_returns_empty(patched: Any) -> None:
    """Both hits sit below the 0.58 base floor: refuse instead of guessing."""
    services = patched([_hit(0.42), _hit(0.38)])
    assert _retrieve(services) == ""


def test_hit_above_floor_is_returned(patched: Any) -> None:
    from octop.infra.knowledge.citations import CITATIONS_MARKER_PREFIX

    services = patched([_hit(0.81)])
    text = _retrieve(services)
    assert text
    assert "制度正文内容" in text
    assert CITATIONS_MARKER_PREFIX in text


def test_floor_zero_keeps_weak_hits(patched: Any) -> None:
    """``0`` disables the floors: the legacy always-answer behaviour."""
    services = patched(
        [_hit(0.10)],
        {
            "knowledge_retrieval_min_similarity": "0.0",
            "knowledge_retrieval_min_hit_similarity": "0.0",
        },
    )
    assert "制度正文内容" in _retrieve(services)


def test_second_topic_survives_soft_floor(patched: Any) -> None:
    """A multi-topic question keeps the weaker second-topic hit."""
    first = _hit(0.72)
    second = Hit(
        chunk_id="D2:0",
        doc_id="D2",
        ordinal=0,
        text="实验室安全检查每学期两次。",
        score=0.50,
        metadata={},
        anchor="§5 检查与考核",
    )
    services = patched([first, second])
    services.knowledge_repo.list_documents = lambda _kb: [
        services.knowledge_repo._document,
        _Row(id="D2", filename="实验室.md", path="实验室.md", status="ready", is_dir=False),
    ]
    text = _retrieve(services)
    assert "制度正文内容" in text
    assert "实验室安全检查" in text


def test_weak_hit_dropped_when_base_covers(patched: Any) -> None:
    """Once the base clears the gate, hits under the soft floor still go."""
    weak = Hit(
        chunk_id="D2:0",
        doc_id="D2",
        ordinal=0,
        text="完全无关的段落。",
        score=0.20,
        metadata={},
        anchor="§9",
    )
    services = patched([_hit(0.80), weak])
    services.knowledge_repo.list_documents = lambda _kb: [
        services.knowledge_repo._document,
        _Row(id="D2", filename="其他.md", path="其他.md", status="ready", is_dir=False),
    ]
    text = _retrieve(services)
    assert "制度正文内容" in text
    assert "完全无关的段落" not in text


def test_settings_can_raise_the_base_floor(patched: Any) -> None:
    """A stricter stored floor turns a 0.81 hit into a refusal."""
    services = patched([_hit(0.81)], {"knowledge_retrieval_min_similarity": "0.9"})
    assert _retrieve(services) == ""


def test_invalid_setting_falls_back_to_default() -> None:
    knobs = get_advanced_settings(lambda key: "not-a-number" if "similarity" in key else None)
    assert knobs["retrieval_min_similarity"] == pytest.approx(0.58)
    assert knobs["retrieval_min_hit_similarity"] == pytest.approx(0.45)


def test_out_of_range_setting_falls_back_to_default() -> None:
    knobs = get_advanced_settings(
        lambda key: "1.5" if key == "knowledge_retrieval_min_similarity" else None
    )
    assert knobs["retrieval_min_similarity"] == pytest.approx(0.58)
