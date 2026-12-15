"""Role-template permission changes must reach member users' snapshots.

User rows carry their own ``permissions`` copy (written at invite time from
the role template). A role update that only rewrites ``user_role`` leaves
existing members on stale grants — e.g. a newly added ``mbti`` module kept
403ing for users created before the grant. These tests pin the sync: role
permission edits and role reassignment refresh member snapshots in both the
DB and the manager's in-memory cache.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.user_roles import UserRoleRepo
from octop.infra.db.services import RepoBundle
from octop.infra.users.manager import UserManager


@pytest.fixture
def repos(tmp_path: Path) -> RepoBundle:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    return RepoBundle.from_pool(pool)


def _role(repos: RepoBundle, role_id: str, permissions: list[str]) -> None:
    UserRoleRepo(repos.db).create(
        user_role_name=f"{role_id}-name",
        permissions=permissions,
        policies=[],
        user_role_id=role_id,
    )


def _services(repos: RepoBundle) -> SimpleNamespace:
    return SimpleNamespace(
        user_repo=repos.user_repo,
        repos=repos,
        audit_repo=SimpleNamespace(write=lambda **_kwargs: None),
        config=SimpleNamespace(login_max_attempts=5, login_lockout_seconds=900),
    )


async def _manager_with_user(
    repos: RepoBundle, username: str, role: str
) -> tuple[UserManager, int]:
    user_id = repos.user_repo.create(username=username, role=role)
    repos.user_repo.set_permissions(user_id, ["experts"])
    manager = UserManager(_services(repos))
    await manager.boot()
    return manager, user_id


async def test_apply_role_permissions_updates_members_db_and_cache(
    repos: RepoBundle,
) -> None:
    _role(repos, "jwc", ["experts", "mbti"])
    manager, user_id = await _manager_with_user(repos, "ada", "jwc")
    repos.user_repo.create(username="bob", role="user")

    changed = await manager.apply_role_permissions("jwc", ["experts", "mbti", "skills"])

    assert changed == 1
    row = repos.user_repo.get(user_id)
    assert row.permissions == ["experts", "mbti", "skills"]
    cached = manager.get_by_id(user_id)
    assert cached is not None and cached.permissions == ["experts", "mbti", "skills"]


async def test_apply_role_permissions_leaves_other_roles_alone(
    repos: RepoBundle,
) -> None:
    _role(repos, "jwc", ["experts"])
    ada_id = repos.user_repo.create(username="ada", role="jwc")
    bob_id = repos.user_repo.create(username="bob", role="user")
    # Bare create leaves no snapshot; invites seed one from the role template.
    repos.user_repo.set_permissions(ada_id, ["experts"])
    repos.user_repo.set_permissions(bob_id, ["experts"])
    manager = UserManager(_services(repos))
    await manager.boot()

    await manager.apply_role_permissions("jwc", ["experts", "tasks"])

    ada = manager.get_by_id(ada_id)
    bob = manager.get_by_id(bob_id)
    assert ada is not None and ada.permissions == ["experts", "tasks"]
    assert bob is not None and bob.permissions == ["experts"]


async def test_apply_role_permissions_never_moves_management_keys(
    repos: RepoBundle,
) -> None:
    """Template updates must not promote members (or demote managers).

    A role template that carries ``users`` makes every member created from it
    a department manager only if the grant was explicit. When the template is
    later updated, business permissions flow to members but the management
    keys stay exactly as each member holds them.
    """
    _role(repos, "jwc", ["experts", "users", "user_groups"])
    mgr_id = repos.user_repo.create(username="manager", role="jwc")
    member_id = repos.user_repo.create(username="member", role="jwc")
    # 创建时即确定管理身份：manager 持有 users，member 没有（邀请/创建流程会剥离）。
    repos.user_repo.set_permissions(mgr_id, ["experts", "users", "user_groups"])
    repos.user_repo.set_permissions(member_id, ["experts"])
    manager = UserManager(_services(repos))
    await manager.boot()

    changed = await manager.apply_role_permissions(
        "jwc",
        ["experts", "knowledge_bases", "users", "user_groups"],
    )

    assert changed == 2
    mgr = manager.get_by_id(mgr_id)
    member = manager.get_by_id(member_id)
    assert mgr is not None and sorted(mgr.permissions) == [
        "experts",
        "knowledge_bases",
        "user_groups",
        "users",
    ]
    # 成员没有因模板携带 users 而被静默升为部门管理员。
    assert member is not None and sorted(member.permissions) == [
        "experts",
        "knowledge_bases",
    ]


async def test_set_role_rebinds_snapshot_to_target_role(
    repos: RepoBundle,
) -> None:
    _role(repos, "jwc", ["experts"])
    _role(repos, "design", ["tools", "skills"])
    manager, user_id = await _manager_with_user(repos, "ada", "jwc")
    assert repos.user_repo.get(user_id).role == "jwc"

    await manager.set_role("ada", "design")

    row = repos.user_repo.get(user_id)
    assert row.role == "design"
    assert row.permissions == ["tools", "skills"]
    cached = manager.get_by_id(user_id)
    assert cached is not None
    assert cached.role == "design"
    assert cached.permissions == ["tools", "skills"]


async def test_set_role_to_unknown_role_yields_empty_snapshot(
    repos: RepoBundle,
) -> None:
    _role(repos, "jwc", ["experts"])
    manager, user_id = await _manager_with_user(repos, "ada", "jwc")

    await manager.set_role("ada", "no-such-role")

    assert repos.user_repo.get(user_id).permissions == []


async def test_set_role_preserves_existing_management_permissions(
    repos: RepoBundle,
) -> None:
    _role(repos, "jwc", ["experts", "users"])
    _role(repos, "design", ["tools", "users", "user_groups"])
    user_id = repos.user_repo.create(username="ada", role="jwc")
    repos.user_repo.set_permissions(user_id, ["experts", "users"])
    manager = UserManager(_services(repos))
    await manager.boot()

    await manager.set_role("ada", "design")

    row = repos.user_repo.get(user_id)
    # Business permissions follow the new template; management permissions are
    # explicit grants and neither gained nor lost by a role transfer.
    assert row.permissions == ["tools", "users"]
    cached = manager.get_by_id(user_id)
    assert cached is not None and cached.permissions == ["tools", "users"]
