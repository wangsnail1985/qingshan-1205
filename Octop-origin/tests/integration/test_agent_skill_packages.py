"""Integration coverage for agent-mounted global skill packages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

PACKAGE_SKILL = """---
name: pdf-reader
description: Read PDF documents
---
# PDF Reader
"""


async def _create_package_with_skill(client: Any, auth: dict[str, str]) -> str:
    package = await client.post(
        "/api/skill-packages",
        headers=auth,
        json={"name": "Office"},
    )
    assert package.status_code == 200, package.text
    package_id = package.json()["id"]
    skill = await client.post(
        f"/api/skill-packages/{package_id}/skills",
        headers=auth,
        json={"name": "pdf-reader", "content": PACKAGE_SKILL},
    )
    assert skill.status_code == 200, skill.text
    return package_id


async def test_mount_package_lists_skills_and_allows_disabling(env_with_agent: Any) -> None:
    client, _server, auth, agent_id = env_with_agent
    package_id = await _create_package_with_skill(client, auth)

    mounted = await client.put(
        f"/api/agents/{agent_id}/skill-packages",
        headers=auth,
        json={"package_ids": [package_id]},
    )
    assert mounted.status_code == 200, mounted.text
    assert mounted.json() == {"package_ids": [package_id]}

    packages = await client.get(f"/api/agents/{agent_id}/skill-packages", headers=auth)
    assert packages.status_code == 200, packages.text
    assert packages.json() == {
        "package_ids": [package_id],
        "packages": [
            {
                "id": package_id,
                "name": "Office",
                "description": "",
                "skills": [
                    {
                        "slug": "pdf-reader",
                        "name": "pdf-reader",
                        "description": "Read PDF documents",
                        "path": "skills/pdf-reader/SKILL.md",
                        "kind": "package",
                        "package_id": package_id,
                    }
                ],
            }
        ],
    }

    skills = await client.get(f"/api/agents/{agent_id}/skills", headers=auth)
    assert skills.status_code == 200, skills.text
    assert any(skill["slug"] == "pdf-reader" for skill in skills.json()), skills.json()
    package_skill = next(skill for skill in skills.json() if skill["slug"] == "pdf-reader")
    assert package_skill["kind"] == "package"
    assert package_skill["enabled"] is True

    disabled = await client.post(
        f"/api/agents/{agent_id}/skills/pdf-reader/disable",
        headers=auth,
    )
    assert disabled.status_code == 204, disabled.text
    skills = await client.get(f"/api/agents/{agent_id}/skills", headers=auth)
    package_skill = next(skill for skill in skills.json() if skill["slug"] == "pdf-reader")
    assert package_skill["enabled"] is False


async def test_package_only_skill_rejects_workspace_writes(env_with_agent: Any) -> None:
    client, _server, auth, agent_id = env_with_agent
    package_id = await _create_package_with_skill(client, auth)
    mounted = await client.put(
        f"/api/agents/{agent_id}/skill-packages",
        headers=auth,
        json={"package_ids": [package_id]},
    )
    assert mounted.status_code == 200, mounted.text

    requests = [
        client.post(
            f"/api/agents/{agent_id}/skills",
            headers=auth,
            json={"name": "pdf-reader", "content": PACKAGE_SKILL},
        ),
        client.put(
            f"/api/agents/{agent_id}/skills/pdf-reader",
            headers=auth,
            json={"content": PACKAGE_SKILL},
        ),
        client.delete(f"/api/agents/{agent_id}/skills/pdf-reader", headers=auth),
    ]
    for request in requests:
        response = await request
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "FORBIDDEN"


async def test_package_only_skill_rejects_push_until_copied(env_with_agent: Any) -> None:
    client, _server, auth, agent_id = env_with_agent
    package_id = await _create_package_with_skill(client, auth)
    target = await client.post(
        "/api/skill-packages",
        headers=auth,
        json={"name": "Push target"},
    )
    assert target.status_code == 200, target.text
    target_id = target.json()["id"]

    mounted = await client.put(
        f"/api/agents/{agent_id}/skill-packages",
        headers=auth,
        json={"package_ids": [package_id]},
    )
    assert mounted.status_code == 200, mounted.text

    forbidden = await client.post(
        f"/api/agents/{agent_id}/skills/pdf-reader/push-to-package",
        headers=auth,
        json={"package_id": target_id},
    )
    assert forbidden.status_code == 403, forbidden.text
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"

    copied = await client.post(
        f"/api/agents/{agent_id}/skill-packages/{package_id}/copy",
        headers=auth,
        json={"skill_slugs": ["pdf-reader"]},
    )
    assert copied.status_code == 200, copied.text

    pushed = await client.post(
        f"/api/agents/{agent_id}/skills/pdf-reader/push-to-package",
        headers=auth,
        json={"package_id": target_id},
    )
    assert pushed.status_code == 200, pushed.text
    assert pushed.json() == {"package_id": target_id, "slug": "pdf-reader"}


async def test_package_visibility_revocation_hot_syncs_mounted_agents(
    env_with_provider: Any,
) -> None:
    """Revoking a shared package removes its mount from running agents but
    keeps the owner's user-library view mounted."""
    from tests.support.auth import create_agent, create_user

    client, srv, admin_auth = env_with_provider
    alice_auth = await create_user(
        client, admin_auth, username="alice-pkg-hot-sync"
    )
    agent_id = await create_agent(client, alice_auth, name="alice-pkg-agent")

    lib = await client.post(
        "/api/users/me/skills",
        headers=alice_auth,
        json={
            "name": "alice-lib",
            "content": "\n".join(
                ["---", "name: alice-lib", "description: d", "---", "# Lib", ""]
            ),
        },
    )
    assert lib.status_code == 201, lib.text

    package = await client.post(
        "/api/skill-packages",
        headers=admin_auth,
        json={"name": "Shared Pkg", "shared": True},
    )
    assert package.status_code == 200, package.text
    package_id = package.json()["id"]
    skill = await client.post(
        f"/api/skill-packages/{package_id}/skills",
        headers=admin_auth,
        json={"name": "shared-skill", "content": PACKAGE_SKILL},
    )
    assert skill.status_code == 200, skill.text

    mounted = await client.put(
        f"/api/agents/{agent_id}/skill-packages",
        headers=alice_auth,
        json={"package_ids": [package_id]},
    )
    assert mounted.status_code == 200, mounted.text

    registry = srv.app_runtime.agent_registry
    view_dir = (
        registry.resolve_workspace_dir(agent_id) / ".octop" / "user-library"
    ).resolve()

    def _dirs() -> list[str]:
        agent = registry.get_agent(agent_id)
        return [str(Path(p).resolve()) for p in (agent.config.skills_dir or [])]

    dirs = _dirs()
    assert any(package_id in item for item in dirs), dirs
    assert str(view_dir) in dirs, dirs

    revoked = await client.patch(
        f"/api/skill-packages/{package_id}",
        headers=admin_auth,
        json={"shared": False},
    )
    assert revoked.status_code == 200, revoked.text

    dirs_after = _dirs()
    assert not any(package_id in item for item in dirs_after), dirs_after
    assert str(view_dir) in dirs_after, dirs_after


async def test_locked_package_copy_rejects_non_creator_workspace_writes(
    env_with_provider: Any,
) -> None:
    from tests.support.auth import create_agent, create_user

    client, _srv, admin_auth = env_with_provider
    alice_auth = await create_user(
        client, admin_auth, username="alice-locked-pkg"
    )
    agent_id = await create_agent(client, alice_auth, name="alice-locked-agent")

    package = await client.post(
        "/api/skill-packages",
        headers=admin_auth,
        json={"name": "Locked Pkg", "copy_policy": "lock", "shared": True},
    )
    assert package.status_code == 200, package.text
    package_id = package.json()["id"]
    skill = await client.post(
        f"/api/skill-packages/{package_id}/skills",
        headers=admin_auth,
        json={"name": "locked-skill", "content": PACKAGE_SKILL},
    )
    assert skill.status_code == 200, skill.text

    mounted = await client.put(
        f"/api/agents/{agent_id}/skill-packages",
        headers=alice_auth,
        json={"package_ids": [package_id]},
    )
    assert mounted.status_code == 200, mounted.text

    copied = await client.post(
        f"/api/agents/{agent_id}/skill-packages/{package_id}/copy",
        headers=alice_auth,
        json={"skill_slugs": ["locked-skill"]},
    )
    assert copied.status_code == 200, copied.text
    assert copied.json()["copied"] == ["locked-skill"]

    attempts = [
        client.put(
            f"/api/agents/{agent_id}/skills/locked-skill",
            headers=alice_auth,
            json={"content": PACKAGE_SKILL},
        ),
        client.delete(
            f"/api/agents/{agent_id}/skills/locked-skill",
            headers=alice_auth,
        ),
        client.get(
            f"/api/agents/{agent_id}/skills/locked-skill/export",
            headers=alice_auth,
        ),
        client.post(
            f"/api/agents/{agent_id}/skills/locked-skill/publish",
            headers=alice_auth,
            json={},
        ),
    ]
    for request in attempts:
        response = await request
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "SKILL_PACKAGE_LOCKED"
