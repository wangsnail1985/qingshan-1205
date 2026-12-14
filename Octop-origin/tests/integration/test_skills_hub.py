"""Integration tests for GET /api/agents/{id}/skills/hub/search
and POST /api/agents/{id}/skills/hub/install."""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture
async def env(env_with_main_agent):
    yield env_with_main_agent


# --- auth guard tests -------------------------------------------------------


async def test_hub_search_requires_auth(env: Any) -> None:
    c, _srv, _auth, aid = env
    r = await c.get(f"/api/agents/{aid}/skills/hub/search")
    assert r.status_code not in (200,), f"Expected auth failure, got {r.status_code}"


async def test_hub_install_requires_auth(env: Any) -> None:
    c, _srv, _auth, aid = env
    r = await c.post(
        f"/api/agents/{aid}/skills/hub/install",
        json={"skill_name": "file-reader", "enable": True},
    )
    assert r.status_code not in (200, 201), f"Expected auth failure, got {r.status_code}"


# --- authenticated search tests ---------------------------------------------


async def test_hub_search_returns_list(
    env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Authenticated GET returns direct HTTP search results."""
    from octop.infra.skills import skillhub_market

    async def fake_search(
        query: str,
        *,
        limit: int = 50,
        host: str | None = None,
        timeout: float = 10.0,
    ) -> list[dict[str, Any]]:
        # Router default is q="" (browse the whole bundled catalog).
        assert query == ""
        assert limit == 50
        assert host is None
        assert timeout == 10.0
        return []

    monkeypatch.setattr(skillhub_market, "search_skillhub", fake_search)

    c, _srv, auth, aid = env
    r = await c.get(f"/api/agents/{aid}/skills/hub/search", headers=auth)
    assert r.status_code == 200
    assert r.json() == []


async def test_hub_search_with_query(
    env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Authenticated GET passes its query to the HTTP client."""
    from octop.infra.skills import skillhub_market

    async def fake_search(
        query: str,
        *,
        limit: int = 50,
        host: str | None = None,
        timeout: float = 10.0,
    ) -> list[dict[str, Any]]:
        assert query == "file-reader"
        return [
            {
                "slug": "file-reader",
                "name": "文件读取",
                "description": "读取文件",
                "version": "1.0.0",
            }
        ]

    monkeypatch.setattr(skillhub_market, "search_skillhub", fake_search)

    c, _srv, auth, aid = env
    r = await c.get(
        f"/api/agents/{aid}/skills/hub/search",
        headers=auth,
        params={"q": "file-reader"},
    )
    assert r.status_code == 200
    assert r.json()[0]["name"] == "文件读取"


async def test_hub_rankings_returns_dict(
    env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Authenticated GET rankings returns the direct HTTP client payload."""
    from octop.infra.skills import skillhub_market

    async def fake_fetch_rankings(
        ranking_type: str,
        *,
        host: str | None = None,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        assert ranking_type == "hot"
        assert host is None
        assert timeout == 10.0
        return {"section": "hot_downloads", "skills": [], "total": 0}

    monkeypatch.setattr(
        skillhub_market,
        "fetch_skillhub_rankings",
        fake_fetch_rankings,
    )

    c, _srv, auth, aid = env
    r = await c.get(
        f"/api/agents/{aid}/skills/hub/rankings",
        headers=auth,
        params={"type": "hot"},
    )
    assert r.status_code == 200
    assert r.json() == {"section": "hot_downloads", "skills": [], "total": 0}


# --- authenticated install tests --------------------------------------------


async def test_hub_install_unknown_skill(env: Any) -> None:
    """POST with a nonexistent skill → client/upstream error (not success)."""
    c, _srv, auth, aid = env
    r = await c.post(
        f"/api/agents/{aid}/skills/hub/install",
        headers=auth,
        json={"skill_name": "nonexistent-xyz-skill-abc123", "enable": True},
    )
    # 400 bad name; 404 skill/agent not found; 409 agent not running;
    # 500 agent failed to start (no models in bare setup); 502/504 CLI/network.
    assert r.status_code != 200, f"Expected non-200, got {r.status_code}"
    assert r.status_code in (400, 404, 409, 500, 502, 504), (
        f"Unexpected status {r.status_code}: {r.text}"
    )


async def test_hub_install_persists_market_name_and_icon(
    env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from octop.infra.skills import skillhub_market
    from tests.support.auth import create_agent, seed_openai_provider

    async def fake_download(
        slug: str,
        *,
        host: str | None = None,
        timeout: float = 30.0,
    ) -> list[tuple[str, bytes]]:
        assert slug == "stable-english-slug"
        return [
            (
                "SKILL.md",
                (
                    "---\n"
                    "name: english-package-name\n"
                    "description: English description\n"
                    "metadata:\n"
                    "  openclaw:\n"
                    "    emoji: '📦'\n"
                    "---\n\n"
                    "# Body\n"
                ).encode(),
            )
        ]

    monkeypatch.setattr(skillhub_market, "download_skillhub_package", fake_download)

    c, _srv, auth, _main_aid = env
    await seed_openai_provider(c, auth)
    aid = await create_agent(c, auth)
    icon_url = "https://cdn.example.com/skill.png"
    r = await c.post(
        f"/api/agents/{aid}/skills/hub/install",
        headers=auth,
        json={
            "skill_name": "stable-english-slug",
            "enable": True,
            "display_name": "中文展示名称",
            "icon_url": icon_url,
            "label": {"zh": "中文展示名称", "en": "Friendly Name"},
            "summary": {"zh": "中文短描述", "en": "Short description"},
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["transport"] == "http"

    detail = await c.get(
        f"/api/agents/{aid}/skills/stable-english-slug",
        headers=auth,
    )
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["slug"] == "stable-english-slug"
    assert payload["name"] == "中文展示名称"
    assert payload["icon_url"] == icon_url
    assert payload["emoji"] == "📦"
    assert payload["frontmatter"]["name"] == "english-package-name"
    assert payload["frontmatter"]["metadata"]["octop"] == {
        "source": "skillhub",
        "icon_url": icon_url,
        "label": {"zh": "中文展示名称", "en": "Friendly Name"},
        "summary": {"zh": "中文短描述", "en": "Short description"},
    }


async def test_hub_install_reports_http_failure(
    env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from octop.infra.skills import skillhub_market
    from tests.support.auth import create_agent, seed_openai_provider

    async def failed_download(
        _slug: str,
        *,
        host: str | None = None,
        timeout: float = 30.0,
    ) -> list[tuple[str, bytes]]:
        raise skillhub_market.SkillHubMarketError("upstream unavailable")

    monkeypatch.setattr(skillhub_market, "download_skillhub_package", failed_download)

    c, _srv, auth, _main_aid = env
    await seed_openai_provider(c, auth)
    aid = await create_agent(c, auth)
    r = await c.post(
        f"/api/agents/{aid}/skills/hub/install",
        headers=auth,
        json={"skill_name": "fallback-skill", "enable": True},
    )

    assert r.status_code == 502, r.text
    assert r.json()["detail"] == "upstream unavailable"


async def test_hub_install_reports_package_validation_failure(
    env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from octop.infra.skills import skillhub_market
    from tests.support.auth import create_agent, seed_openai_provider

    async def invalid_download(
        _slug: str,
        *,
        host: str | None = None,
        timeout: float = 30.0,
    ) -> list[tuple[str, bytes]]:
        raise skillhub_market.SkillHubPackageError("unsafe zip path entry")

    monkeypatch.setattr(skillhub_market, "download_skillhub_package", invalid_download)

    c, _srv, auth, _main_aid = env
    await seed_openai_provider(c, auth)
    aid = await create_agent(c, auth)
    r = await c.post(
        f"/api/agents/{aid}/skills/hub/install",
        headers=auth,
        json={"skill_name": "unsafe-package", "enable": True},
    )

    assert r.status_code == 502
    assert r.json()["detail"] == "unsafe zip path entry"


# --- shared-expert member browse (regression: spurious 403) -------------------


async def test_hub_browse_allows_shared_expert_member(
    env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A non-owner member browsing a shared expert's market gets 200, not 403.

    The market catalog is global read-only data; only install requires the
    owner. Regression for the SkillHub tab 403 shown to shared-expert members.
    """
    from tests.support.auth import ensure_users

    client, srv, admin_auth, aid = env
    users = await ensure_users(client, admin_auth, "alice", "bob")
    # alice owns an expert shared to everyone. §12.41: the audience field on
    # the create body is ignored — sharing now comes from publishing.
    r = await client.post(
        "/api/agents",
        headers=users["alice"],
        json={
            "name": "alice-shared-skillhub",
            "visibility": "all",
            "config": {"providers": ["openai"]},
        },
    )
    assert r.status_code == 201, r.text
    shared_aid = r.json()["agent_id"]
    published = await client.post(
        f"/api/agents/{shared_aid}/publish-expert",
        headers=users["alice"],
        json={"name": "alice-shared-skillhub"},
    )
    assert published.status_code == 201, published.text
    row = await client.get(f"/api/agents/{shared_aid}", headers=users["alice"])
    assert row.json()["is_shared"] is True, row.text

    async def fake_fetch_rankings(
        ranking_type: str,
        *,
        host: str | None = None,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        return {"section": "hot", "skills": [], "total": 0}

    monkeypatch.setattr(
        "octop.infra.skills.skillhub_market.fetch_skillhub_rankings",
        fake_fetch_rankings,
    )

    # bob (neither owner nor admin) browses rankings and search → 200.
    r = await client.get(
        f"/api/agents/{shared_aid}/skills/hub/rankings",
        headers=users["bob"],
    )
    assert r.status_code == 200, r.text
    r = await client.get(
        f"/api/agents/{shared_aid}/skills/hub/search",
        headers=users["bob"],
        params={"q": ""},
    )
    assert r.status_code == 200, r.text

    # Install still requires the owner.
    r = await client.post(
        f"/api/agents/{shared_aid}/skills/hub/install",
        headers=users["bob"],
        json={"skill_name": "file-reader", "enable": True},
    )
    assert r.status_code == 403, r.text
