"""Knowledge-base visibility policy (read/write matrix).

Visibility is persisted in two places: ``knowledge_bases.shared`` plus the
group grants on ``resource_group_grant``:

===========================  =========================  =========================
档位                          shared                     group 授权
===========================  =========================  =========================
个人可见（owner）             ``0``                      无
所有人可见（all）             ``1``                      无
部门可见（department）         ``1``                      创建者的部门（角色同步组）
指定分组（groups）             ``1``                      手工指定的组
===========================  =========================  =========================

权限矩阵（2026-12-10 用户拍板）：

============================  ==========================  ======================
角色                           个人可见                     部门可见 / 所有人可见
============================  ==========================  ======================
超级管理员                     仅自己创建的：可读可写；      部门可见：可读、**不可写**
                               他人创建的：**不可见**
部门管理员                     仅自己创建的：可读可写        部门可见（本人部门）：可读可写
                                                                （管理员创建的除外）；
                                                                所有人可见：可读、不可写
普通成员                       仅自己创建的：可读可写        可读、不可写
============================  ==========================  ======================

要点：

* 「个人可见」对超级管理员**不开放**——管理员也看不到别人私有的知识库。
* 超级管理员对「所有人可见」的知识库有编辑权（原先只有创建者能编辑）。
* 部门管理员可以编辑本部门可见的知识库，即使创建者是本部门普通成员；
  但不能编辑**其他部门**的、也不能编辑**超级管理员创建的**知识库。
* 「删除知识库」与「头像」仍限创建者本人（不可逆操作不放宽）。
"""

from __future__ import annotations

from dataclasses import dataclass

from octop.infra.users.permissions import is_department_manager


@dataclass(frozen=True)
class KnowledgeActor:
    """Traits of the account asking for a knowledge base."""

    user_id: int
    is_admin: bool = False
    is_department_admin: bool = False
    #: Groups the actor belongs to (department group plus manual groups).
    member_group_ids: frozenset[str] = frozenset()
    #: The actor's own department group (role-synced), when it has one.
    department_group_ids: frozenset[str] = frozenset()

    @classmethod
    def build(
        cls,
        *,
        user_id: int,
        is_admin: bool,
        permissions: object,
        member_group_ids: frozenset[str],
        department_group_ids: frozenset[str],
    ) -> KnowledgeActor:
        return cls(
            user_id=user_id,
            is_admin=is_admin,
            is_department_admin=is_department_manager(
                is_admin=is_admin, permissions=permissions
            ),
            member_group_ids=member_group_ids,
            department_group_ids=department_group_ids,
        )


@dataclass(frozen=True)
class KnowledgeAccess:
    """Resolved read/write rights for one knowledge base."""

    can_read: bool = False
    can_write: bool = False
    is_owner: bool = False
    is_department_visible: bool = False


def resolve_knowledge_access(
    *,
    owner_user_id: int,
    owner_is_admin: bool,
    owner_department_group_ids: frozenset[str],
    shared: bool,
    granted_group_ids: frozenset[str],
    actor: KnowledgeActor,
) -> KnowledgeAccess:
    """Resolve one knowledge base's read/write rights for ``actor``."""
    is_owner = int(owner_user_id) == int(actor.user_id)
    if is_owner:
        return KnowledgeAccess(
            can_read=True,
            can_write=True,
            is_owner=True,
            is_department_visible=_is_department_visible(
                granted_group_ids, owner_department_group_ids
            ),
        )

    if not shared:
        # 个人可见：只有创建者本人（含超级管理员）能看到和编辑。
        return KnowledgeAccess()

    if not granted_group_ids:
        # 所有人可见：人人可读；只有超级管理员（非创建者）可写。
        return KnowledgeAccess(can_read=True, can_write=actor.is_admin)

    is_department_visible = _is_department_visible(
        granted_group_ids, owner_department_group_ids
    )
    can_read = actor.is_admin or bool(granted_group_ids & actor.member_group_ids)
    if actor.is_admin:
        # 超级管理员对部门可见的知识库只读。
        return KnowledgeAccess(
            can_read=can_read,
            can_write=False,
            is_department_visible=is_department_visible,
        )

    can_write = (
        actor.is_department_admin
        and not owner_is_admin
        and is_department_visible
        and bool(granted_group_ids & actor.department_group_ids)
    )
    return KnowledgeAccess(
        can_read=can_read,
        can_write=can_write,
        is_department_visible=is_department_visible,
    )


def _is_department_visible(
    granted_group_ids: frozenset[str],
    owner_department_group_ids: frozenset[str],
) -> bool:
    """A base is department-visible when it is granted to the owner's department."""
    if not granted_group_ids or not owner_department_group_ids:
        return False
    return granted_group_ids == owner_department_group_ids
