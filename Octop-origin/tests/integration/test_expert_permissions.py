"""Module permission (``experts``) and creation validation for expert write APIs."""

from __future__ import annotations

from typing import Any

import pytest

from tests.support.auth import create_user, resolve_user_id


@pytest.fixture
async def env(env_with_provider):
    yield env_with_provider


async def test_experts_permission_gates_write_endpoints_not_reads(env: Any) -> None:
    c, srv, admin_auth = env
    no_experts = await create_user(
        c, admin_auth, username="no_experts_user", permissions=["browser"]
    )
    user_id = await resolve_user_id(c, admin_auth, "no_experts_user")

    # Read endpoints stay open (chat / shared-expert use is not gated).
    assert (await c.get("/api/agents", headers=no_experts)).status_code == 200
    assert (await c.get("/api/experts/published", headers=no_experts)).status_code == 200

    denied_posts = [
        ("/api/agents", {"name": "blocked-agent"}),
        ("/api/agents/from-expert/default", {"name": "blocked-default"}),
        ("/api/teams", {"name": "blocked-team", "member_ids": []}),
        (
            "/api/managed-agents",
            {"name": "blocked-managed", "runner": "missing", "workspace_dir": "/tmp/x"},
        ),
    ]
    for url, body in denied_posts:
        res = await c.post(url, headers=no_experts, json=body)
        assert res.status_code == 403, (url, res.text)
        assert res.json()["error"]["code"] == "FORBIDDEN"

    # Publishing / installing a published template are write actions too.
    srv.services.agent_repo.create(
        agent_id="NOPERM", user_id=user_id, name="no-experts-owned"
    )
    publish = await c.post(
        "/api/agents/NOPERM/publish-expert",
        headers=no_experts,
        json={"name": "blocked-publish"},
    )
    assert publish.status_code == 403, publish.text

    admin_agent = await c.post(
        "/api/agents",
        headers=admin_auth,
        json={"name": "admin-published"},
    )
    assert admin_agent.status_code == 201, admin_agent.text
    published = await c.post(
        f"/api/agents/{admin_agent.json()['agent_id']}/publish-expert",
        headers=admin_auth,
        json={"name": "admin-published"},
    )
    assert published.status_code == 201, published.text
    install = await c.post(
        f"/api/experts/published/{published.json()['id']}/install",
        headers=no_experts,
        json={"name": "blocked-install"},
    )
    assert install.status_code == 403, install.text


async def test_create_agent_validates_skill_packages_and_backend(env: Any) -> None:
    c, _srv, admin_auth = env
    missing = await c.post(
        "/api/agents",
        headers=admin_auth,
        json={"name": "bad-package-agent", "skill_package_ids": ["MISSING"]},
    )
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "SKILL_PACKAGE_NOT_FOUND"
    listed = await c.get("/api/agents", headers=admin_auth)
    assert "bad-package-agent" not in {row["name"] for row in listed.json()}

    package = await c.post(
        "/api/skill-packages",
        headers=admin_auth,
        json={"name": "Create validation package"},
    )
    assert package.status_code == 200, package.text
    package_id = package.json()["id"]

    unsupported = await c.post(
        "/api/agents",
        headers=admin_auth,
        json={
            "name": "unsupported-backend-package",
            "skill_package_ids": [package_id],
            "config": {"backend": {"type": "docker"}},
        },
    )
    assert unsupported.status_code == 400, unsupported.text
    assert unsupported.json()["error"]["code"] == "SKILL_PACKAGE_BACKEND_UNSUPPORTED"
    listed = await c.get("/api/agents", headers=admin_auth)
    assert "unsupported-backend-package" not in {row["name"] for row in listed.json()}
