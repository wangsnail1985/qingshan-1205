"""Knowledge-base read/write matrix (2026-12-10 产品规则).

个人可见 / 部门可见 / 所有人可见 × 超级管理员 / 部门管理员 / 普通成员。

账号按产品模型搭建：管理员只能建「系统管理员」或「部门管理员（部门角色 +
users 权限）」，普通成员由本部门管理员创建。
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.support.auth import TEST_PASSWORD, auth_header, resolve_user_id


def _enable_kb_feature(monkeypatch: pytest.MonkeyPatch) -> None:
    """知识库功能默认关闭，测试里直接放行可用性检查。"""
    from octop.api.routers import knowledge_bases as router
    from octop.infra.knowledge import jobs, service

    for module in (router, service, jobs):
        monkeypatch.setattr(module, "assert_knowledge_usable", lambda *_args: None)


async def _make_role(client: Any, admin_auth: dict[str, str], name: str) -> str:
    r = await client.post(
        "/api/users/roles",
        headers=admin_auth,
        json={"user_role_name": name, "permissions": ["knowledge_bases"]},
    )
    r.raise_for_status()
    return str(r.json()["user_role_id"])


async def _make_user(
    client: Any,
    auth: dict[str, str],
    *,
    username: str,
    role: str,
) -> dict[str, str]:
    """Create an account and return its auth header (admin → manager, manager → member)."""
    r = await client.post(
        "/api/users",
        headers=auth,
        json={"username": username, "password": TEST_PASSWORD, "role": role},
    )
    r.raise_for_status()
    return await auth_header(client, username=username, password=TEST_PASSWORD)


async def _make_kb(client: Any, auth: dict[str, str], name: str, visibility: str) -> str:
    r = await client.post(
        "/api/knowledge-bases",
        headers=auth,
        json={"name": name, "visibility": visibility},
    )
    r.raise_for_status()
    return str(r.json()["id"])


async def _get(client: Any, auth: dict[str, str], kb_id: str) -> int:
    r = await client.get(f"/api/knowledge-bases/{kb_id}", headers=auth)
    return r.status_code


async def _patch(client: Any, auth: dict[str, str], kb_id: str, name: str) -> int:
    r = await client.patch(
        f"/api/knowledge-bases/{kb_id}",
        headers=auth,
        json={"name": name},
    )
    return r.status_code


@pytest.mark.anyio
async def test_knowledge_base_access_matrix(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_kb_feature(monkeypatch)
    client, _server, admin_auth = env

    dept_a = await _make_role(client, admin_auth, "kb_dept_a")
    dept_b = await _make_role(client, admin_auth, "kb_dept_b")

    # 部门管理员：管理员建（部门角色 + users 权限）
    mgr_a = await _make_user(client, admin_auth, username="kb_mgr_a", role=dept_a)
    mgr_b = await _make_user(client, admin_auth, username="kb_mgr_b", role=dept_b)
    # 普通成员：本部门管理员建
    owner_a = await _make_user(client, mgr_a, username="kb_owner_a", role=dept_a)
    plain_a = await _make_user(client, mgr_a, username="kb_plain_a", role=dept_a)
    plain_b = await _make_user(client, mgr_b, username="kb_plain_b", role=dept_b)

    personal = await _make_kb(client, owner_a, "kb_personal", "owner")
    dept_kb = await _make_kb(client, owner_a, "kb_dept", "department")
    all_kb = await _make_kb(client, owner_a, "kb_all", "all")
    admin_dept = await _make_kb(client, admin_auth, "kb_admin_dept", "department")

    # --- 超级管理员 ---------------------------------------------------
    # 他人私有的个人可见库：不可见、不可编辑
    assert await _get(client, admin_auth, personal) == 403
    assert await _patch(client, admin_auth, personal, "x") == 403
    # 部门可见：可读、不可写
    assert await _get(client, admin_auth, dept_kb) == 200
    assert await _patch(client, admin_auth, dept_kb, "x") == 403
    # 所有人可见：可读可写
    assert await _get(client, admin_auth, all_kb) == 200
    assert await _patch(client, admin_auth, all_kb, "kb_all_admin_renamed") == 200
    # 自己的库照旧
    assert await _get(client, admin_auth, admin_dept) == 200
    assert await _patch(client, admin_auth, admin_dept, "kb_admin_dept_renamed") == 200

    # --- 部门管理员（本部门，与创建者无关） ------------------------------
    assert await _get(client, mgr_a, dept_kb) == 200
    assert await _patch(client, mgr_a, dept_kb, "kb_dept_by_mgr") == 200
    # 管理员创建的知识库：不可编辑
    assert await _patch(client, mgr_a, admin_dept, "x") == 403
    # 所有人可见：可读、不可写
    assert await _get(client, mgr_a, all_kb) == 200
    assert await _patch(client, mgr_a, all_kb, "x") == 403
    # 他人个人可见：不可见
    assert await _get(client, mgr_a, personal) == 403
    # 自己的库可读可写
    own = await _make_kb(client, mgr_a, "kb_mgr_own", "all")
    assert await _patch(client, mgr_a, own, "kb_mgr_own_renamed") == 200

    # --- 普通成员（本部门） ---------------------------------------------
    assert await _get(client, plain_a, dept_kb) == 200
    assert await _patch(client, plain_a, dept_kb, "x") == 403
    assert await _get(client, plain_a, all_kb) == 200
    assert await _patch(client, plain_a, all_kb, "x") == 403
    assert await _get(client, plain_a, personal) == 403
    own_a = await _make_kb(client, plain_a, "kb_plain_own", "all")
    assert await _patch(client, plain_a, own_a, "kb_plain_own_renamed") == 200

    # --- 其他部门成员 ---------------------------------------------------
    assert await _get(client, plain_b, dept_kb) == 403
    assert await _get(client, plain_b, all_kb) == 200
    assert await _patch(client, plain_b, all_kb, "x") == 403
    assert await _get(client, plain_b, personal) == 403

    # --- 列表过滤 ------------------------------------------------------
    admin_ids = {
        row["id"]
        for row in (await client.get("/api/knowledge-bases", headers=admin_auth)).json()
    }
    assert personal not in admin_ids
    assert {dept_kb, all_kb, admin_dept} <= admin_ids

    plain_b_ids = {
        row["id"]
        for row in (await client.get("/api/knowledge-bases", headers=plain_b)).json()
    }
    assert dept_kb not in plain_b_ids
    assert all_kb in plain_b_ids

    plain_a_ids = {
        row["id"]
        for row in (await client.get("/api/knowledge-bases", headers=plain_a)).json()
    }
    assert dept_kb in plain_a_ids
    assert personal not in plain_a_ids


@pytest.mark.anyio
async def test_knowledge_base_payload_exposes_access_flags(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_kb_feature(monkeypatch)
    client, _server, admin_auth = env

    r = await client.post(
        "/api/knowledge-bases",
        headers=admin_auth,
        json={"name": "kb_flags", "visibility": "all"},
    )
    r.raise_for_status()
    kb_id = str(r.json()["id"])

    row = (await client.get(f"/api/knowledge-bases/{kb_id}", headers=admin_auth)).json()
    assert row["is_owner"] is True
    assert row["can_edit"] is True
    assert row["can_delete"] is True

    role = await _make_role(client, admin_auth, "kb_flags_dept")
    mgr = await _make_user(client, admin_auth, username="kb_flags_mgr", role=role)
    member = await _make_user(client, mgr, username="kb_flags_member", role=role)
    seen = (await client.get(f"/api/knowledge-bases/{kb_id}", headers=member)).json()
    assert seen["is_owner"] is False
    assert seen["can_edit"] is False
    assert seen["can_delete"] is False


@pytest.mark.anyio
async def test_disabled_group_revokes_direct_knowledge_access(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_kb_feature(monkeypatch)
    client, _server, admin_auth = env
    role = await _make_role(client, admin_auth, "kb_disabled_group")
    mgr = await _make_user(client, admin_auth, username="kb_dis_mgr", role=role)
    owner = await _make_user(client, mgr, username="kb_dis_owner", role=role)
    peer = await _make_user(client, mgr, username="kb_dis_peer", role=role)
    peer_id = await resolve_user_id(client, admin_auth, "kb_dis_peer")

    group = await client.post(
        "/api/user-groups",
        headers=admin_auth,
        json={"name": "KB Disabled Group"},
    )
    assert group.status_code == 201, group.text
    group_id = group.json()["user_group_id"]
    put_members = await client.put(
        f"/api/user-groups/{group_id}/members",
        headers=admin_auth,
        json={"user_ids": [peer_id]},
    )
    assert put_members.status_code == 200, put_members.text

    created = await client.post(
        "/api/knowledge-bases",
        headers=owner,
        json={"name": "gated", "visibility": "groups", "group_ids": [group_id]},
    )
    assert created.status_code == 201, created.text
    kb_id = created.json()["id"]
    assert (await client.get(f"/api/knowledge-bases/{kb_id}", headers=peer)).status_code == 200

    disabled = await client.patch(
        f"/api/user-groups/{group_id}",
        headers=admin_auth,
        json={"enabled": False},
    )
    assert disabled.status_code == 200, disabled.text

    listed_ids = {
        row["id"] for row in (await client.get("/api/knowledge-bases", headers=peer)).json()
    }
    assert kb_id not in listed_ids, "disabled group should hide the base from the list"
    assert (await client.get(f"/api/knowledge-bases/{kb_id}", headers=peer)).status_code == 403
    assert (
        await client.get(f"/api/knowledge-bases/{kb_id}/documents", headers=peer)
    ).status_code == 403


@pytest.mark.anyio
async def test_non_owner_cannot_change_knowledge_sharing(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_kb_feature(monkeypatch)
    client, _server, admin_auth = env
    role = await _make_role(client, admin_auth, "kb_share_guard")
    mgr = await _make_user(client, admin_auth, username="kb_guard_mgr", role=role)
    owner = await _make_user(client, mgr, username="kb_guard_owner", role=role)

    dept_kb = await _make_kb(client, owner, "guard_dept", "department")
    all_kb = await _make_kb(client, owner, "guard_all", "all")

    # Department admin may edit content/settings and re-submit the same
    # visibility from the edit drawer.
    same = await client.patch(
        f"/api/knowledge-bases/{dept_kb}",
        headers=mgr,
        json={"name": "guard_dept_renamed", "visibility": "department"},
    )
    assert same.status_code == 200, same.text

    for payload in (
        {"visibility": "all"},
        {"visibility": "owner"},
        {"shared": False},
    ):
        denied = await client.patch(
            f"/api/knowledge-bases/{dept_kb}", headers=mgr, json=payload
        )
        assert denied.status_code == 403, (payload, denied.text)
        assert denied.json()["error"]["code"] == "FORBIDDEN"

    # A system admin may edit an all-visible base without flipping its sharing.
    same_admin = await client.patch(
        f"/api/knowledge-bases/{all_kb}",
        headers=admin_auth,
        json={"name": "guard_all_admin", "visibility": "all", "group_ids": []},
    )
    assert same_admin.status_code == 200, same_admin.text
    denied_admin = await client.patch(
        f"/api/knowledge-bases/{all_kb}",
        headers=admin_auth,
        json={"visibility": "owner"},
    )
    assert denied_admin.status_code == 403, denied_admin.text
