"""Team HTTP API."""

from __future__ import annotations

import pytest

from octop.infra.users.groups import RESOURCE_EXPERT, GroupAccess
from tests.support.auth import create_user, resolve_user_id

_LEAD = "/experts/avatars/team-lead.svg"
_CIRCLE = "/experts/avatars/team-circle.svg"


@pytest.fixture
async def env(env_with_provider):
    yield env_with_provider


async def _expert(c, auth, name: str) -> str:
    created = await c.post("/api/agents", headers=auth, json={"name": name})
    assert created.status_code == 201, created.text
    return created.json()["agent_id"]


async def test_patch_team_icon_url_persists_sample_portrait(env):
    c, _, auth = env
    alpha = await _expert(c, auth, "alpha")
    beta = await _expert(c, auth, "beta")
    created = await c.post(
        "/api/teams",
        headers=auth,
        json={
            "name": "squad",
            "member_ids": [alpha, beta],
            "icon_url": _LEAD,
        },
    )
    assert created.status_code == 200, created.text
    team_id = created.json()["agent_id"]
    assert created.json()["icon_url"] == _LEAD

    renamed = await c.patch(
        f"/api/teams/{team_id}",
        headers=auth,
        json={"name": "squad renamed"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "squad renamed"
    assert renamed.json()["icon_url"] == _LEAD

    patched = await c.patch(
        f"/api/teams/{team_id}",
        headers=auth,
        json={"icon_url": _CIRCLE},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["icon_url"] == _CIRCLE

    listed = await c.get("/api/agents", headers=auth)
    assert listed.status_code == 200, listed.text
    row = next(item for item in listed.json() if item["agent_id"] == team_id)
    assert row["icon_url"] == _CIRCLE


async def test_team_workspace_dir_on_host_root(env):
    c, srv, auth = env
    assert srv.app_runtime is not None
    alpha = await _expert(c, auth, "alpha-ws")
    beta = await _expert(c, auth, "beta-ws")
    home = srv.app_runtime.agent_registry.paths.root
    picked = home / "team-picked-ws"
    created = await c.post(
        "/api/teams",
        headers=auth,
        json={
            "name": "squad-ws",
            "member_ids": [alpha, beta],
            "config": {
                "backend": {"type": "filesystem", "virtual_mode": True, "root_dir": "/"},
                "workspace_dir": str(picked),
            },
        },
    )
    assert created.status_code == 200, created.text
    team_id = created.json()["agent_id"]
    detail = (await c.get(f"/api/agents/{team_id}", headers=auth)).json()
    assert detail["config"]["workspace_dir"] == str(picked)
    assert picked.is_dir()

    patched = await c.patch(
        f"/api/teams/{team_id}",
        headers=auth,
        json={"name": "squad-ws", "config": {"workspace_dir": str(home / "team-moved-ws")}},
    )
    assert patched.status_code == 200, patched.text
    again = (await c.get(f"/api/agents/{team_id}", headers=auth)).json()
    assert again["config"]["workspace_dir"] == str(picked)


async def test_team_member_must_see_group_restricted_shared_expert(env) -> None:
    """Shared experts narrowed to a user group cannot be pulled into a team
    by an outsider who merely knows the agent id."""
    c, srv, admin_auth = env
    owner_auth = await create_user(c, admin_auth, username="team_vis_owner")
    outsider_auth = await create_user(c, admin_auth, username="team_vis_outsider")
    outsider_id = await resolve_user_id(c, admin_auth, "team_vis_outsider")

    restricted = await _expert(c, owner_auth, "restricted-shared")
    published = await c.post(
        f"/api/agents/{restricted}/publish-expert",
        headers=owner_auth,
        json={"name": "restricted-shared"},
    )
    assert published.status_code == 201, published.text
    group = srv.services.repos.user_group_repo.create(
        name="team-visibility-group", description=None
    )
    GroupAccess(srv.services.repos).set_visibility(
        RESOURCE_EXPERT,
        restricted,
        "groups",
        [group.user_group_id],
    )

    own_member = await _expert(c, outsider_auth, "outsider-own")
    denied = await c.post(
        "/api/teams",
        headers=outsider_auth,
        json={"name": "outsider-team", "member_ids": [restricted, own_member]},
    )
    assert denied.status_code in (400, 403), denied.text
    assert denied.json()["error"]["code"] == "TEAM_MEMBER_INVALID"

    # Once admitted to the granting group, the shared expert is usable again.
    srv.services.repos.user_group_member_repo.add(group.user_group_id, outsider_id)
    allowed = await c.post(
        "/api/teams",
        headers=outsider_auth,
        json={"name": "outsider-team", "member_ids": [restricted, own_member]},
    )
    assert allowed.status_code == 200, allowed.text
    assert set(allowed.json()["member_ids"]) == {restricted, own_member}
