"""Bundled skill market: catalog, search, rankings, and offline packages."""

from __future__ import annotations

import socket

import pytest

from octop.infra.skills import skillhub_market as market


@pytest.fixture(autouse=True)
def _fresh_catalog() -> None:
    market.clear_local_cache()


def test_catalog_is_bundled_and_scene_tagged() -> None:
    import asyncio

    items = asyncio.run(market.search_skillhub("", limit=100))
    assert len(items) == 100
    scenes = {item["scene"] for item in items}
    assert scenes == {"office", "docs", "general"}
    for item in items:
        assert item["labels"]["requires_api_key"] == "false"
        assert item["package"].startswith("bundled:packages/")
        if item["icon_url"]:
            assert item["icon_url"].startswith("/skills/market/")


def test_search_filters_and_sorts_by_downloads() -> None:
    import asyncio

    hits = asyncio.run(market.search_skillhub("excel", limit=10))
    assert hits
    downloads = [item["downloads"] for item in hits]
    assert downloads == sorted(downloads, reverse=True)


def test_search_ignores_summary_and_description_blurbs() -> None:
    import asyncio

    # 健康 appears in teacher-prep-skill / wechatanalyzer only inside their
    # summary/description blurbs (体育与健康、关系健康度); the query must not
    # surface them, while actual health skills still match by name/slug.
    hits = asyncio.run(market.search_skillhub("健康", limit=50))
    slugs = {item["slug"] for item in hits}
    assert "teacher-prep-skill" not in slugs
    assert "wechatanalyzer" not in slugs
    assert "health-coach-pro" in slugs

    # Name matches keep working.
    name_hits = asyncio.run(market.search_skillhub("备课", limit=10))
    assert "teacher-prep-skill" in {item["slug"] for item in name_hits}


def test_rankings_payload_shape() -> None:
    import asyncio

    payload = asyncio.run(market.fetch_skillhub_rankings("all"))
    rankings = payload["rankings"]
    assert set(rankings) == {"hot", "featured", "newest", "recommended", "trending", "paid"}
    assert rankings["paid"]["skills"] == []
    for name in ("hot", "featured", "newest"):
        assert rankings[name]["skills"], name


def test_package_reads_from_disk_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("bundled skill market must not open a socket")

    monkeypatch.setattr(socket, "create_connection", boom)
    files = asyncio.run(market.download_skillhub_package("ppt-generator-skill"))
    assert any(name == "SKILL.md" for name, _ in files)


def test_unknown_package_is_not_found() -> None:
    import asyncio

    with pytest.raises(market.SkillHubSkillNotFound):
        asyncio.run(market.download_skillhub_package("no-such-skill-xyz"))
