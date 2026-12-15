"""Skill page-tab permissions and shared-expert built-in skill toggles."""

from __future__ import annotations

from typing import Any

import pytest

from tests.support.auth import create_user


@pytest.fixture
async def env(env_with_provider):
    yield env_with_provider


async def test_skill_builtin_and_market_permissions_match_frontend_tabs(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, srv, admin_auth = env
    builtin_only = await create_user(
        client, admin_auth, username="skill_builtin_only", permissions=["skill_builtin"]
    )
    market_only = await create_user(
        client, admin_auth, username="skill_market_only", permissions=["skill_market"]
    )

    created = await client.post(
        "/api/agents",
        headers=admin_auth,
        json={"name": "shared-builtin-perm"},
    )
    assert created.status_code == 201, created.text
    agent_id = created.json()["agent_id"]
    published = await client.post(
        f"/api/agents/{agent_id}/publish-expert",
        headers=admin_auth,
        json={"name": "shared-builtin-perm"},
    )
    assert published.status_code == 201, published.text

    skills = (
        await client.get(f"/api/agents/{agent_id}/skills", headers=builtin_only)
    ).json()
    builtin_slug = next(
        row["slug"] for row in skills if row.get("kind") == "builtin"
    )

    # skill_builtin-only can toggle built-in skills on an accessible shared expert.
    disabled = await client.post(
        f"/api/agents/{agent_id}/skills/{builtin_slug}/disable",
        headers=builtin_only,
    )
    assert disabled.status_code == 204, disabled.text
    cfg = srv.app_runtime.agent_registry.get_config(agent_id)
    assert builtin_slug in set(cfg.get("skills_disabled") or [])

    enabled = await client.post(
        f"/api/agents/{agent_id}/skills/{builtin_slug}/enable",
        headers=builtin_only,
    )
    assert enabled.status_code == 204, enabled.text
    cfg = srv.app_runtime.agent_registry.get_config(agent_id)
    assert builtin_slug not in set(cfg.get("skills_disabled") or [])

    from octop.infra.skills import skillhub_market

    async def fake_download(_slug: str):
        return [
            (
                "SKILL.md",
                b"---\nname: market-skill\ndescription: d\n---\n# Market\n",
            )
        ]

    monkeypatch.setattr(skillhub_market, "download_skillhub_package", fake_download)

    # skill_market-only can install a market skill into their user library.
    installed = await client.post(
        "/api/users/me/skills/hub/install",
        headers=market_only,
        json={"skill_name": "market-skill"},
    )
    assert installed.status_code == 201, installed.text
    assert installed.json()["slug"] == "market-skill"

    # skill_builtin-only cannot use market install (tab not granted).
    denied = await client.post(
        "/api/users/me/skills/hub/install",
        headers=builtin_only,
        json={"skill_name": "market-skill"},
    )
    assert denied.status_code == 403, denied.text
