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
