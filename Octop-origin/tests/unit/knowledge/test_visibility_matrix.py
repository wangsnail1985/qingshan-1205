"""Visibility matrix: one place pinning who can list/read/write each base.

Regression net for the knowledge-base audience rules — owner/shared/group
grant combinations, disabled groups, and the write/read privilege split —
mirroring the school-kb lineage's role-matrix discipline.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.settings import SettingsRepo
from octop.infra.db.services import RepoBundle
from octop.infra.knowledge.service import KnowledgeService
from octop.infra.users.groups import RESOURCE_KNOWLEDGE_BASE, GroupAccess


@pytest.fixture
def repos(tmp_path: Path) -> RepoBundle:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    return RepoBundle.from_pool(pool)


@pytest.fixture
def world(repos: RepoBundle):  # type: ignore[no-untyped-def]
    """One owner, three audiences, and three differently-scoped bases."""
    owner = repos.user_repo.create(username="owner", password_hash="h", role="user")
    member = repos.user_repo.create(username="member", password_hash="h", role="user")
    frozen = repos.user_repo.create(username="frozen", password_hash="h", role="user")
    outsider = repos.user_repo.create(username="outsider", password_hash="h", role="user")
    admin = repos.user_repo.create(username="root", password_hash="h", role="admin")

    group = repos.user_group_repo.create(name="finance", description=None)
    repos.user_group_member_repo.add(group.user_group_id, member)
    disabled_group = repos.user_group_repo.create(name="archived", description=None, enabled=False)
    repos.user_group_member_repo.add(disabled_group.user_group_id, frozen)

    # Grants narrow the audience of a *shared* base: enabled-group members in,
    # everyone else out.
    granted = repos.knowledge_repo.create_base(owner_user_id=owner, name="Granted", shared=True)
    GroupAccess(repos).set_visibility(
        RESOURCE_KNOWLEDGE_BASE, granted.id, "groups", [group.user_group_id]
    )
    plain = repos.knowledge_repo.create_base(owner_user_id=owner, name="Plain", shared=True)
    private = repos.knowledge_repo.create_base(owner_user_id=owner, name="Private")

    services = SimpleNamespace(
        repos=repos, knowledge_repo=repos.knowledge_repo, settings_repo=SettingsRepo(repos.db)
    )
    return SimpleNamespace(
        service=KnowledgeService(services),
        repos=repos,
        owner=owner,
        member=member,
        frozen=frozen,
        outsider=outsider,
        admin=admin,
        group=group,
        bases={"granted": granted, "plain": plain, "private": private},
    )


def _names(repos: RepoBundle, user_id: int) -> set[str]:
    return {base.name for base in repos.knowledge_repo.list_visible(user_id)}


def test_owner_sees_everything_their_audiences_allow(world) -> None:  # type: ignore[no-untyped-def]
    assert _names(world.repos, world.owner) == {"Granted", "Plain", "Private"}


def test_enabled_group_member_sees_granted_and_plain(world) -> None:  # type: ignore[no-untyped-def]
    assert _names(world.repos, world.member) == {"Granted", "Plain"}


def test_disabled_group_member_loses_granted(world) -> None:  # type: ignore[no-untyped-def]
    assert _names(world.repos, world.frozen) == {"Plain"}


def test_outsider_sees_only_unnarrowed_shared(world) -> None:  # type: ignore[no-untyped-def]
    assert _names(world.repos, world.outsider) == {"Plain"}


def test_admin_lists_all(world) -> None:  # type: ignore[no-untyped-def]
    assert {base.name for base in world.repos.knowledge_repo.list_all()} == {
        "Granted",
        "Plain",
        "Private",
    }


def test_readable_matrix(world) -> None:  # type: ignore[no-untyped-def]
    service = world.service
    granted = world.bases["granted"]
    private = world.bases["private"]

    # The owner always reads their own base…
    assert service.get_readable_base(private.id, actor_user_id=world.owner).id == private.id
    # …but a super admin does NOT see somebody else's 个人可见 base (2026-12-10 rule).
    with pytest.raises(PermissionError):
        service.get_readable_base(private.id, actor_user_id=world.admin, is_admin=True)
    # A granted base reads through for the enabled-group member…
    assert service.get_readable_base(granted.id, actor_user_id=world.member).id == granted.id
    # …and for everyone while it is plain-shared…
    assert service.get_readable_base(world.bases["plain"].id, actor_user_id=world.outsider).id
    # …a super admin reads shared bases (部门可见 / 所有人可见)…
    assert (
        service.get_readable_base(granted.id, actor_user_id=world.admin, is_admin=True).id
        == granted.id
    )
    assert (
        service.get_readable_base(world.bases["plain"].id, actor_user_id=world.admin, is_admin=True).id
    )
    # …but not for the disabled-group member or an outsider.
    with pytest.raises(PermissionError):
        service.get_readable_base(granted.id, actor_user_id=world.frozen)
    with pytest.raises(PermissionError):
        service.get_readable_base(granted.id, actor_user_id=world.outsider)
    with pytest.raises(PermissionError):
        service.get_readable_base(private.id, actor_user_id=world.member)


def test_writable_matrix_shared_readers_never_write(world) -> None:  # type: ignore[no-untyped-def]
    service = world.service
    granted = world.bases["granted"]
    plain = world.bases["plain"]

    assert service.get_writable_base(granted.id, actor_user_id=world.owner).id == granted.id
    # A super admin edits 所有人可见 bases, but only reads 部门可见 ones.
    assert service.get_writable_base(plain.id, actor_user_id=world.admin, is_admin=True).id
    with pytest.raises(PermissionError):
        service.get_writable_base(granted.id, actor_user_id=world.admin, is_admin=True)
    # A group grant is read access only: the enabled member still cannot write.
    with pytest.raises(PermissionError):
        service.get_writable_base(granted.id, actor_user_id=world.member)


def test_admin_list_excludes_other_peoples_private_bases(world) -> None:  # type: ignore[no-untyped-def]
    """超级管理员的列表：共享库可见，他人个人可见库不可见（2026-12-10 规则）。"""
    service = world.service
    names = {
        base.name
        for base in service.list_visible_bases(actor_user_id=world.admin, is_admin=True)
    }
    assert names == {"Granted", "Plain"}
    assert "Private" not in names
    # 删除是创建者专属：管理员也不行。
    with pytest.raises(PermissionError):
        service.delete_base(world.bases["private"].id, actor_user_id=world.admin, is_admin=True)


def test_deleting_the_base_clears_its_grants(world) -> None:  # type: ignore[no-untyped-def]
    service = world.service
    granted = world.bases["granted"]

    service.delete_base(granted.id, actor_user_id=world.owner, is_admin=False)

    with connect_grants(world.repos) as rows:
        assert not [row for row in rows if row["resource_key"] == granted.id]
    assert _names(world.repos, world.member) == {"Plain"}


def connect_grants(repos: RepoBundle):  # type: ignore[no-untyped-def]
    class _Ctx:
        def __enter__(self):  # type: ignore[no-untyped-def]
            self._conn = repos.db.connect()
            conn = self._conn.__enter__()
            return conn.execute(
                "SELECT * FROM resource_group_grant WHERE resource_type = ?",
                (RESOURCE_KNOWLEDGE_BASE,),
            ).fetchall()

        def __exit__(self, *_exc: object) -> None:
            self._conn.__exit__(*_exc)

    return _Ctx()
