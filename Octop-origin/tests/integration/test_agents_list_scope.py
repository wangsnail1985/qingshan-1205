"""Agent list user isolation."""

from __future__ import annotations

import pytest

from tests.support.auth import (
    TEST_PASSWORD,
    _department_manager_auth,
    auth_header,
    create_user,
    ensure_department_role,
)


@pytest.fixture
async def env(env_with_provider):
    yield env_with_provider


async def test_list_agents_default_scope_is_mine_only(env) -> None:
    c, _srv, admin_auth = env
    guest_auth = await create_user(c, admin_auth, username="guest_iso")
    jubaoliang_auth = await create_user(c, admin_auth, username="jubaoliang_iso")

    r = await c.post(
        "/api/agents/from-expert/default",
        headers=guest_auth,
        json={"name": "guest-bot"},
    )
    assert r.status_code == 201, r.text
    guest_agent_id = r.json()["agent_id"]

    r = await c.post(
        "/api/agents/from-expert/default",
        headers=jubaoliang_auth,
        json={"name": "juba-bot"},
    )
    assert r.status_code == 201, r.text

    r = await c.get("/api/agents", headers=jubaoliang_auth)
    assert r.status_code == 200
    rows = r.json()
    ids = {row["agent_id"] for row in rows}
    assert guest_agent_id not in ids
    assert all(row.get("user_id") is not None for row in rows)


async def test_admin_scope_all_lists_every_user(env) -> None:
    c, _srv, admin_auth = env
    guest_auth = await create_user(c, admin_auth, username="guest_all")
    r = await c.post(
        "/api/agents/from-expert/default",
        headers=guest_auth,
        json={"name": "guest-all-bot"},
    )
    assert r.status_code == 201, r.text
    guest_agent_id = r.json()["agent_id"]

    r = await c.get("/api/agents?scope=all", headers=admin_auth)
    assert r.status_code == 200
    ids = {row["agent_id"] for row in r.json()}
    assert guest_agent_id in ids


async def test_admin_can_update_another_users_agent(env) -> None:
    c, _srv, admin_auth = env
    guest_auth = await create_user(c, admin_auth, username="guest_manage")
    other_auth = await create_user(c, admin_auth, username="peer_manage")
    created = await c.post(
        "/api/agents/from-expert/default",
        headers=guest_auth,
        json={"name": "guest-manage-bot"},
    )
    assert created.status_code == 201, created.text
    agent_id = created.json()["agent_id"]
    owner_id = created.json()["user_id"]

    denied = await c.patch(
        f"/api/agents/{agent_id}",
        headers=other_auth,
        json={"description": "nope"},
    )
    assert denied.status_code == 403

    renamed = await c.patch(
        f"/api/agents/{agent_id}",
        headers=admin_auth,
        json={"name": "renamed-by-admin", "description": "admin edit"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "renamed-by-admin"
    assert renamed.json()["description"] == "admin edit"
    assert renamed.json()["user_id"] == owner_id


async def test_non_admin_cannot_use_scope_all(env) -> None:
    c, _srv, admin_auth = env
    user_auth = await create_user(c, admin_auth, username="scope_user")
    r = await c.get("/api/agents?scope=all", headers=user_auth)
    assert r.status_code == 403


async def test_non_admin_cannot_get_other_users_agent(env) -> None:
    c, _srv, admin_auth = env
    guest_auth = await create_user(c, admin_auth, username="guest_get")
    other_auth = await create_user(c, admin_auth, username="other_get")
    r = await c.post(
        "/api/agents/from-expert/default",
        headers=guest_auth,
        json={"name": "guest-only"},
    )
    assert r.status_code == 201, r.text
    guest_agent_id = r.json()["agent_id"]

    r = await c.get(f"/api/agents/{guest_agent_id}", headers=other_auth)
    assert r.status_code == 403


async def test_owner_can_delete_own_agent(env) -> None:
    c, _srv, admin_auth = env
    owner_auth = await create_user(c, admin_auth, username="owner_del")
    r = await c.post(
        "/api/agents/from-expert/default",
        headers=owner_auth,
        json={"name": "deletable-bot"},
    )
    assert r.status_code == 201, r.text
    agent_id = r.json()["agent_id"]

    r = await c.delete(f"/api/agents/{agent_id}", headers=owner_auth)
    assert r.status_code == 204

    r = await c.get(f"/api/agents/{agent_id}", headers=owner_auth)
    assert r.status_code == 404


async def test_non_admin_cannot_delete_shared_agent(env) -> None:
    c, srv, admin_auth = env
    user_auth = await create_user(c, admin_auth, username="shared_guard")
    agent_id = "shared-del-test"
    srv.services.agent_repo.create(agent_id=agent_id, user_id=None, name="shared")

    r = await c.delete(f"/api/agents/{agent_id}", headers=user_auth)
    assert r.status_code == 403

    r = await c.delete(f"/api/agents/{agent_id}", headers=admin_auth)
    assert r.status_code == 204


async def test_regular_user_can_create_and_reload_agent(env) -> None:
    c, _srv, admin_auth = env
    user_auth = await create_user(c, admin_auth, username="agent_owner")
    r = await c.post(
        "/api/agents",
        headers=user_auth,
        json={"name": "user-bot", "config": {}},
    )
    assert r.status_code == 201, r.text
    agent_id = r.json()["agent_id"]

    r = await c.post(f"/api/agents/{agent_id}/reload", headers=user_auth)
    assert r.status_code == 204

    r = await c.post(f"/api/agents/{agent_id}/start", headers=user_auth)
    assert r.status_code == 204


async def test_department_manager_scope_all_is_department_scoped_and_redacted(env) -> None:
    c, _srv, admin_auth = env
    # Two departments: each has its own role, department manager and member.
    role_a = await ensure_department_role(
        c, admin_auth, name="Scope Dept A", permissions=["experts", "browser"]
    )
    role_b = await ensure_department_role(
        c, admin_auth, name="Scope Dept B", permissions=["experts", "browser"]
    )
    mgr_a = await _department_manager_auth(c, admin_auth, role_a, TEST_PASSWORD)
    mgr_b = await _department_manager_auth(c, admin_auth, role_b, TEST_PASSWORD)
    for username, role_id, mgr in (
        ("scope_member_a", role_a, mgr_a),
        ("scope_member_b", role_b, mgr_b),
    ):
        created_user = await c.post(
            "/api/users",
            headers=mgr,
            json={"username": username, "password": TEST_PASSWORD, "role": role_id},
        )
        assert created_user.status_code == 201, created_user.text
    member_a = await auth_header(c, username="scope_member_a", password=TEST_PASSWORD)
    member_b = await auth_header(c, username="scope_member_b", password=TEST_PASSWORD)

    agent_a = await c.post(
        "/api/agents",
        headers=member_a,
        json={"name": "dept-a-agent", "system_prompt": "dept-a-secret"},
    )
    assert agent_a.status_code == 201, agent_a.text
    agent_b = await c.post(
        "/api/agents",
        headers=member_b,
        json={"name": "dept-b-agent", "system_prompt": "dept-b-secret"},
    )
    assert agent_b.status_code == 201, agent_b.text

    listed = await c.get("/api/agents?scope=all", headers=mgr_a)
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    ids = {row["agent_id"] for row in rows}
    assert agent_a.json()["agent_id"] in ids
    assert agent_b.json()["agent_id"] not in ids
    own_row = next(row for row in rows if row["agent_id"] == agent_a.json()["agent_id"])
    assert own_row["system_prompt"] is None
    assert "workspace_dir" not in (own_row.get("config") or {})
    assert own_row["mcp_servers"] == []

    admin_rows = await c.get("/api/agents?scope=all", headers=admin_auth)
    assert admin_rows.status_code == 200, admin_rows.text
    admin_own = next(
        row for row in admin_rows.json() if row["agent_id"] == agent_a.json()["agent_id"]
    )
    assert admin_own["system_prompt"] == "dept-a-secret"
