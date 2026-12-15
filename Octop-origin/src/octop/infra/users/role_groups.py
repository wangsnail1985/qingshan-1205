"""Role-template driven user groups (「部门可见」 support).

Each role template — including built-in ``admin`` / ``user`` — projects onto
one user group with the same name (``user_group.sync_role_id``). Group
membership follows the role: users gain and lose membership automatically as
their role changes. Resources can then be shared to the owner's department by
resolving the owner's role group.
"""

from __future__ import annotations

from octop.infra.db.repos.user_groups import UserGroupRow
from octop.infra.db.repos.user_roles import BUILTIN_USER_ROLE_IDS, UserRoleRepo
from octop.infra.db.services import RepoBundle
from octop.infra.errors import ErrorCode, OctopError


def _is_builtin_role(role_id: str | None) -> bool:
    return role_id is None or str(role_id) in BUILTIN_USER_ROLE_IDS


def ensure_role_group(repos: RepoBundle, *, role_id: str, role_name: str) -> UserGroupRow:
    """Create or rename the user group projected from a role template.

    Idempotent: an existing synced group is renamed in place. A pre-existing
    manual group with the same name is adopted (attached to the role) instead
    of duplicated, so departments created by hand keep their members.
    """
    repo = repos.user_group_repo
    existing = repo.get_by_sync_role_id(role_id)
    if existing is not None:
        if existing.name != role_name:
            repo.update(existing.user_group_id, name=role_name)
        row = repo.get(existing.user_group_id)
        assert row is not None
        return row
    conflict = repo.get_by_name(role_name)
    if conflict is not None:
        repo.adopt_as_sync_role(conflict.user_group_id, role_id)
        row = repo.get(conflict.user_group_id)
        assert row is not None
        return row
    return repo.create(
        name=role_name,
        description=f"Synced from role {role_id}",
        sync_role_id=role_id,
    )


def disable_role_group(repos: RepoBundle, *, role_id: str) -> None:
    """Detach and disable the synced group when its role template is deleted.

    The group and its resource grants are kept (disabled groups no longer grant
    access), so shared resources stay scoped instead of falling back to
    "everyone" once their grants disappear. Clearing ``sync_role_id`` releases
    the FK reference so the role row itself can be deleted.
    """
    if _is_builtin_role(role_id):
        return
    repo = repos.user_group_repo
    existing = repo.get_by_sync_role_id(role_id)
    if existing is None:
        return
    repo.clear_sync_role(existing.user_group_id)
    if existing.enabled:
        repo.update(existing.user_group_id, enabled=False)


def _synced_group_for_role(repos: RepoBundle, *, role_id: str) -> UserGroupRow | None:
    repo = repos.user_group_repo
    group = repo.get_by_sync_role_id(role_id)
    if group is None:
        # Lazily project groups for roles that predate the sync (existing DBs).
        role = UserRoleRepo(repos.db).get(role_id)
        if role is None:
            return None
        group = ensure_role_group(repos, role_id=role_id, role_name=role.user_role_name)
        _backfill_role_members(repos, role_id=role_id, group_id=group.user_group_id)
    return group


def _backfill_role_members(repos: RepoBundle, *, role_id: str, group_id: str) -> None:
    """Add every user holding ``role_id`` to its freshly projected group.

    Runs only when the group is first projected, so databases that predate
    role-synced groups still get their existing users as members. The member
    repo upserts, keeping this idempotent.
    """
    members = repos.user_group_member_repo
    for user_id in repos.user_repo.user_ids_by_role(role_id):
        members.add(group_id, user_id)


def sync_user_membership(repos: RepoBundle, *, user_id: int, role_id: str | None) -> None:
    """Align one user's synced-group memberships with their role.

    A user's department-visible resources follow them to the new department
    when the resource was granted exclusively to the old role group (the
    persisted shape of the 「部门可见」 choice). Custom multi-group shares are
    left untouched.
    """
    repo = repos.user_group_repo
    members = repos.user_group_member_repo
    old_synced_groups: list[str] = []
    for group_id in sorted(members.group_ids_for_user(user_id)):
        row = repo.get(group_id)
        if row is not None and row.sync_role_id is not None and row.sync_role_id != role_id:
            old_synced_groups.append(group_id)
            members.remove(group_id, user_id)
    if role_id is None:
        return
    target = _synced_group_for_role(repos, role_id=role_id)
    if target is None:
        return
    members.add(target.user_group_id, user_id)  # idempotent upsert
    if old_synced_groups:
        _migrate_department_grants(
            repos,
            user_id=user_id,
            old_group_ids=frozenset(old_synced_groups),
            new_group_id=target.user_group_id,
        )


def _owned_resource_keys(repos: RepoBundle, user_id: int) -> dict[str, set[str]]:
    """Resource keys owned by *user_id*, grouped by grant resource type."""
    from octop.infra.users.groups import (
        RESOURCE_BRIDGE,
        RESOURCE_CONNECTOR,
        RESOURCE_EXPERT,
        RESOURCE_KNOWLEDGE_BASE,
        RESOURCE_SKILL_PACKAGE,
    )

    owned: dict[str, set[str]] = {}
    knowledge_repo = getattr(repos, "knowledge_repo", None)
    if knowledge_repo is not None:
        owned[RESOURCE_KNOWLEDGE_BASE] = {
            str(base.id)
            for base in knowledge_repo.list_all()
            if int(base.owner_user_id) == int(user_id)
        }
    agent_repo = getattr(repos, "agent_repo", None)
    if agent_repo is not None:
        owned[RESOURCE_EXPERT] = {
            str(row.agent_id)
            for row in agent_repo.list_by_user(int(user_id), include_disabled=True)
        }
    connector_repo = getattr(repos, "connector_repo", None)
    if connector_repo is not None:
        owned[RESOURCE_CONNECTOR] = {
            str(row.instance_id) for row in connector_repo.list_by_user(int(user_id))
        }
    skill_package_repo = getattr(repos, "skill_package_repo", None)
    if skill_package_repo is not None:
        owned[RESOURCE_SKILL_PACKAGE] = {
            str(row.id)
            for row in skill_package_repo.list_all()
            if str(row.created_by) == str(user_id)
        }
    bridge_repo = getattr(repos, "bridge_connection_repo", None)
    if bridge_repo is not None:
        owned[RESOURCE_BRIDGE] = {
            str(row.connection_id)
            for row in bridge_repo.list_for_owner(int(user_id))
        }
    return owned


def _migrate_department_grants(
    repos: RepoBundle,
    *,
    user_id: int,
    old_group_ids: frozenset[str],
    new_group_id: str,
) -> None:
    """Move exclusive old-department grants to the new role group."""
    if not old_group_ids or new_group_id in old_group_ids:
        return
    owned = _owned_resource_keys(repos, user_id)
    grant_repo = repos.resource_group_grant_repo
    grouped: dict[tuple[str, str], set[str]] = {}
    for group_id, resource_type, resource_key in grant_repo.list_all():
        if group_id in old_group_ids:
            grouped.setdefault((resource_type, resource_key), set()).add(group_id)
    for (resource_type, resource_key), groups in grouped.items():
        if resource_key not in owned.get(resource_type, set()):
            continue
        all_groups = grant_repo.group_ids(resource_type, resource_key)
        if len(all_groups) == 1 and next(iter(all_groups)) in old_group_ids:
            grant_repo.replace(resource_type, resource_key, [new_group_id])


def resolve_department_group(repos: RepoBundle, *, role_id: str | None) -> UserGroupRow:
    """Return the group a resource owner's role projects onto.

    Raises when the role no longer exists or its synced group is disabled, so
    callers can surface a clear 400 instead of silently widening the audience.
    """
    if role_id is None:
        raise OctopError(
            ErrorCode.FORBIDDEN,
            "your role has no department group; ask an admin to assign a custom role",
            status=400,
        )
    group = _synced_group_for_role(repos, role_id=str(role_id))
    if group is None or not group.enabled:
        raise OctopError(
            ErrorCode.FORBIDDEN,
            "your role has no department group; ask an admin to assign a custom role",
            status=400,
        )
    return group
