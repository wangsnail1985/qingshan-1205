"""tests/integration/test_user_skills_api.py — user-level skill library.

「我的技能」real storage: ``users/<uid>/skills``. Covers lazy migration from
legacy owned-expert workspace copies, CRUD + enable/disable, publishing to
the plaza from the library, plaza install back into the library, and market
install into the library.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

SKILL_A = """---
name: lib-skill-a
description: Library skill A
---
# A
"""

SKILL_B = """---
name: lib-skill-b
description: Library skill B
---
# B
"""


async def _create_agent(client: Any, auth: dict[str, str], name: str) -> str:
    r = await client.post(
        "/api/agents",
        headers=auth,
        json={"name": name, "visibility": "owner", "config": {"providers": ["openai"]}},
    )
    assert r.status_code == 201, r.text
    return r.json()["agent_id"]


async def _seed_workspace_skill(
    srv: Any, agent_id: str, slug: str, content: str
) -> None:
    """Write a legacy per-workspace skill copy (pre-migration shape)."""
    agent = srv.app_runtime.agent_registry.get_agent(agent_id)
    await agent.workspace.aupload_many(
        [(f"skills/{slug}/SKILL.md", content.encode("utf-8"))]
    )


async def test_market_skill_cannot_be_republished(
    env_with_provider: Any, monkeypatch: Any
) -> None:
    """Market-installed library skills must not offer/be allowed to publish."""
    client, srv, auth = env_with_provider
    from octop.infra.skills import skillhub_market

    async def fake_download(slug: str):
        content = (
            "---\nname: nano-pdf\ndescription: Market skill\n---\n# Nano\n"
        )
        return [("SKILL.md", content.encode("utf-8"))]

    monkeypatch.setattr(skillhub_market, "download_skillhub_package", fake_download)

    inst = await client.post(
        "/api/users/me/skills/hub/install",
        headers=auth,
        json={"skill_name": "nano-pdf", "enable": True},
    )
    assert inst.status_code == 201, inst.text

    # The list carries the market origin so the UI hides the publish button.
    listed = (await client.get("/api/users/me/skills", headers=auth)).json()
    row = next(r for r in listed if r["slug"] == "nano-pdf")
    assert row["source"] == "market"

    # Server-side: republishing is forbidden, not just hidden.
    pub = await client.post(
        "/api/users/me/skills/nano-pdf/publish", headers=auth, json={}
    )
    assert pub.status_code == 403, pub.text


async def test_legacy_unmarked_market_skill_backfilled(env_with_provider: Any) -> None:
    """A library copy installed BEFORE source tracking (no .sources.json row)
    is recognized via the bundled market catalog on the next list call."""
    client, srv, auth = env_with_provider
    from octop.infra.skills.user_library import (
        UserSkillStore,
        user_skills_dir,
    )

    store = UserSkillStore(
        user_skills_dir(1, root=srv.services.paths.root)
    )
    # Simulate the legacy shape: files on disk, no source record at all.
    manifest = (
        "---\nname: nano-pdf\ndescription: Market skill\n---\n# Nano\n"
    )
    store.write_files("nano-pdf", [("SKILL.md", manifest.encode("utf-8"))])
    assert store.get_source("nano-pdf") == "user"  # unmarked default

    listed = (await client.get("/api/users/me/skills", headers=auth)).json()
    row = next(r for r in listed if r["slug"] == "nano-pdf")
    assert row["source"] == "market"  # backfilled from the bundled catalog
    assert store.get_source("nano-pdf") == "market"


async def test_user_authored_skill_not_relabelled_by_backfill(
    env_with_provider: Any,
) -> None:
    """A skill the user authored keeps ``source="user"`` even when its slug
    matches the bundled market catalog.

    Regression guard for the source backfill: it used to test "already
    tracked" with ``get_source(slug) != "user"``, but ``get_source`` returns
    ``"user"`` both for slugs that were never recorded AND for slugs the user
    explicitly authored (creation writes an explicit ``user`` record). Every
    list call therefore re-examined the user's own skills, and one whose slug
    happened to collide with a catalog entry (``smart-charts`` and friends are
    generic enough to collide) was relabelled ``market`` — which makes
    publishing it to the plaza fail with 403 from then on.
    """
    client, srv, auth = env_with_provider
    from octop.infra.skills.user_library import (
        UserSkillStore,
        user_skills_dir,
    )

    store = UserSkillStore(user_skills_dir(1, root=srv.services.paths.root))
    # A catalog slug the user "wrote themselves" — explicit source record.
    store.write_files(
        "smart-charts",
        [("SKILL.md", b"---\nname: smart-charts\n---\n# Mine\n")],
    )
    store.set_source("smart-charts", "user")
    assert store.has_source_record("smart-charts")

    listed = (await client.get("/api/users/me/skills", headers=auth)).json()
    row = next(r for r in listed if r["slug"] == "smart-charts")
    assert row["source"] == "user"  # NOT relabelled as market
    assert store.get_source("smart-charts") == "user"

    # And it stays publishable — the whole point of keeping the origin "user".
    pub = await client.post(
        "/api/users/me/skills/smart-charts/publish", headers=auth, json={}
    )
    assert pub.status_code != 403, pub.text


@pytest.fixture
async def env_user_agents(
    env_with_provider: Any,
) -> AsyncIterator[tuple[Any, Any, dict[str, str], list[str]]]:
    """env plus two owned agents seeded with legacy workspace skills.

    agent 1 holds lib-skill-a (older mtime); agent 2 holds lib-skill-a again
    (newer) plus lib-skill-b — migration must keep ONE lib-skill-a (the
    newest) and lib-skill-b.
    """
    client, srv, auth = env_with_provider
    aid1 = await _create_agent(client, auth, "migrate-src-1")
    aid2 = await _create_agent(client, auth, "migrate-src-2")
    await _seed_workspace_skill(srv, aid1, "lib-skill-a", SKILL_A)
    import asyncio as _asyncio

    await _asyncio.sleep(0.02)  # make the second copy visibly newer
    await _seed_workspace_skill(srv, aid2, "lib-skill-a", SKILL_A.replace("A", "A v2"))
    await _seed_workspace_skill(srv, aid2, "lib-skill-b", SKILL_B)
    yield client, srv, auth, [aid1, aid2]


async def test_first_list_migrates_legacy_copies(env_user_agents: Any) -> None:
    client, srv, auth, aids = env_user_agents

    r = await client.get("/api/users/me/skills", headers=auth)
    assert r.status_code == 200, r.text
    slugs = {row["slug"] for row in r.json()}
    # The default expert template also seeds stock-info / octop-assistant —
    # template-preinstalled skills are migrated along with user copies.
    assert {"lib-skill-a", "lib-skill-b"} <= slugs

    # Library keeps the NEWEST lib-skill-a copy (v2 body).
    detail = (
        await client.get("/api/users/me/skills/lib-skill-a", headers=auth)
    ).json()
    assert "A v2" in detail["raw"]

    # Marker dropped; the second call does not re-migrate (idempotent).
    from octop.infra.skills.user_library import UserSkillStore, user_skills_dir

    uid = 1  # bootstrap admin id in the integration env
    store = UserSkillStore(user_skills_dir(uid, root=srv.services.paths.root))
    assert (store.root / ".migrated.json").exists()
    before = store.read_files("lib-skill-b")
    await client.get("/api/users/me/skills", headers=auth)
    assert store.read_files("lib-skill-b") == before


async def test_user_library_crud_roundtrip(env: Any) -> None:
    client, srv, auth = env

    # create
    r = await client.post(
        "/api/users/me/skills",
        headers=auth,
        json={"name": "crud-skill", "content": SKILL_A, "overwrite": False},
    )
    assert r.status_code == 201, r.text
    assert r.json()["slug"] == "lib-skill-a" or r.json()["slug"] == "crud-skill"

    slug = r.json()["slug"]

    # duplicate without overwrite → 409-class error
    r2 = await client.post(
        "/api/users/me/skills",
        headers=auth,
        json={"name": "crud-skill", "content": SKILL_A},
    )
    assert r2.status_code == 409 or r2.status_code == 400

    # detail
    d = (await client.get(f"/api/users/me/skills/{slug}", headers=auth)).json()
    assert d["slug"] == slug
    assert "frontmatter" in d and "raw" in d

    # update
    u = await client.put(
        f"/api/users/me/skills/{slug}",
        headers=auth,
        json={"content": SKILL_B},
    )
    assert u.status_code == 200
    d2 = (await client.get(f"/api/users/me/skills/{slug}", headers=auth)).json()
    assert "Library skill B" in d2["raw"]

    # disable / enable (user library disabled set)
    dis = await client.post(
        f"/api/users/me/skills/{slug}/disable", headers=auth
    )
    assert dis.status_code == 200 and dis.json()["enabled"] is False
    listed = (await client.get("/api/users/me/skills", headers=auth)).json()
    row = next(row for row in listed if row["slug"] == slug)
    assert row["enabled"] is False
    en = await client.post(f"/api/users/me/skills/{slug}/enable", headers=auth)
    assert en.status_code == 200 and en.json()["enabled"] is True

    # delete
    dl = await client.delete(f"/api/users/me/skills/{slug}", headers=auth)
    assert dl.status_code == 204
    listed2 = (await client.get("/api/users/me/skills", headers=auth)).json()
    assert all(row["slug"] != slug for row in listed2)


async def test_publish_and_install_from_library(env_with_provider: Any) -> None:
    client, srv, auth = env_with_provider
    # seed library via create
    r = await client.post(
        "/api/users/me/skills",
        headers=auth,
        json={"name": "plaza-skill", "content": SKILL_A},
    )
    assert r.status_code == 201
    slug = r.json()["slug"]

    # publish from the library
    p = await client.post(
        f"/api/users/me/skills/{slug}/publish",
        headers=auth,
        json={"description": "from my library"},
    )
    assert p.status_code == 201, p.text
    pub = p.json()
    listing_id = pub["id"]

    # plaza listing marks it as mine
    plaza = (await client.get("/api/skills/published", headers=auth)).json()
    mine = next(row for row in plaza if row["slug"] == pub["slug"])
    assert mine["created_by_me"] is True
    # library-sourced row has no source agent
    assert not mine.get("source_agent_id")

    # refresh (library-sourced row → re-snapshot from the publisher library)
    rf = await client.post(
        f"/api/skills/published/{listing_id}/refresh",
        headers=auth,
    )
    assert rf.status_code == 200, rf.text

    # another user installs it → lands in THEIR library, not any workspace
    from tests.support.auth import ensure_users

    users = await ensure_users(client, auth, "boblib")
    r = await client.post(
        f"/api/skills/published/{listing_id}/install",
        headers=users["boblib"],
        json={"target_agent_id": "whatever", "overwrite": False},
    )
    assert r.status_code == 200, r.text
    bob_list = (await client.get("/api/users/me/skills", headers=users["boblib"])).json()
    assert any(row["slug"] == slug for row in bob_list)

    # bob cannot refresh/unpublish someone else's listing
    rf2 = await client.post(
        f"/api/skills/published/{listing_id}/refresh",
        headers=users["boblib"],
    )
    assert rf2.status_code == 403


async def test_market_install_into_library(
    env_with_provider: Any, monkeypatch: Any
) -> None:
    client, srv, auth = env_with_provider
    from octop.infra.skills import skillhub_market

    async def fake_download(slug: str):
        return [
            (
                "SKILL.md",
                (
                    b"---\nname: market-skill\ndescription: From bundled market\n---\n"
                    b"# Market\n"
                ),
            )
        ]

    monkeypatch.setattr(skillhub_market, "download_skillhub_package", fake_download)

    r = await client.post(
        "/api/users/me/skills/hub/install",
        headers=auth,
        json={"skill_name": "market-skill", "enable": True},
    )
    assert r.status_code == 201, r.text
    assert r.json()["slug"] == "market-skill"

    listed = (await client.get("/api/users/me/skills", headers=auth)).json()
    assert any(row["slug"] == "market-skill" for row in listed)


async def test_mount_includes_owner_library(env_user_agents: Any) -> None:
    """_build_harness_config mounts the owner library VIEW dir into skills_dir.

    5a32257c 起（白名单挂载）库目录本体不再直接进 skills_dir——库在工作区外，
    workspace 后端会拒绝读取；改为把选中的技能镜像进工作区内的
    ``.octop/user-library`` 视图目录后挂载（config.user_skill_slugs 缺省 =
    全库）。
    """
    client, srv, auth, aids = env_user_agents
    await client.get("/api/users/me/skills", headers=auth)  # trigger migration
    registry = srv.app_runtime.agent_registry
    built = registry._build_harness_config(registry.get_row(aids[0]))
    mounted = [str(p).replace("\\", "/") for p in (built.skills_dir or [])]
    view_dirs = [p for p in mounted if p.endswith(".octop/user-library")]
    assert view_dirs, f"library view dir not mounted: {mounted}"


async def test_library_skill_tree_and_file_endpoints(env_with_provider: Any) -> None:
    """技能文件树：上传的库技能（含子目录）可逐层浏览、可读文件、拒绝穿越。

    2026-12-09：drawer 的「技能文件」面板此前只会查专家工作区，库技能必然
    「暂无文件」；本组端点让树直接读 users/<uid>/skills/<slug>/。
    """
    import base64

    client, srv, auth = env_with_provider
    parts = [
        ("SKILL.md", "---\nname: tree-skill\ndescription: T\n---\n# T\n"),
        ("scripts/run.py", "print('hi')\n"),
        ("references/api.md", "# API\n"),
    ]
    r = await client.post(
        "/api/users/me/skills",
        headers=auth,
        json={
            "name": "tree-skill",
            "files": [
                {
                    "path": p,
                    "content_base64": base64.b64encode(c.encode()).decode(),
                }
                for p, c in parts
            ],
        },
    )
    assert r.status_code == 201, r.text

    root = (
        await client.get("/api/users/me/skills/tree-skill/tree", headers=auth)
    ).json()
    paths = {row["path"] for row in root}
    assert "skills/tree-skill/SKILL.md" in paths
    assert "skills/tree-skill/scripts" in paths
    assert "skills/tree-skill/references" in paths
    scripts_row = next(row for row in root if row["path"].endswith("/scripts"))
    assert scripts_row["is_dir"] is True

    sub = (
        await client.get(
            "/api/users/me/skills/tree-skill/tree",
            headers=auth,
            params={"path": "skills/tree-skill/scripts"},
        )
    ).json()
    assert [row["path"] for row in sub] == ["skills/tree-skill/scripts/run.py"]
    assert sub[0]["is_dir"] is False
    assert sub[0]["size"] > 0

    f = await client.get(
        "/api/users/me/skills/tree-skill/file",
        headers=auth,
        params={"path": "skills/tree-skill/scripts/run.py"},
    )
    assert f.status_code == 200, f.text
    assert f.json()["content"] == "print('hi')\n"

    # Path traversal must be rejected, not resolved outside the skill dir.
    bad = await client.get(
        "/api/users/me/skills/tree-skill/file",
        headers=auth,
        params={"path": "../secret.txt"},
    )
    assert bad.status_code == 400, bad.text


async def test_update_user_library_content_only_preserves_siblings(env: Any) -> None:
    import base64

    client, srv, auth = env
    parts = [
        ("SKILL.md", "---\nname: keep-siblings\ndescription: d\n---\nold\n"),
        ("scripts/run.py", "print('still here')\n"),
        ("references/api.md", "# API\n"),
    ]
    created = await client.post(
        "/api/users/me/skills",
        headers=auth,
        json={
            "name": "keep-siblings",
            "files": [
                {"path": p, "content_base64": base64.b64encode(c.encode()).decode()}
                for p, c in parts
            ],
        },
    )
    assert created.status_code == 201, created.text

    updated = await client.put(
        "/api/users/me/skills/keep-siblings",
        headers=auth,
        json={"content": "---\nname: keep-siblings\ndescription: d\n---\nnew\n"},
    )
    assert updated.status_code == 200, updated.text
    detail = (
        await client.get("/api/users/me/skills/keep-siblings", headers=auth)
    ).json()
    assert "new" in detail["raw"]
    script = await client.get(
        "/api/users/me/skills/keep-siblings/file",
        headers=auth,
        params={"path": "scripts/run.py"},
    )
    assert script.status_code == 200, script.text
    assert script.json()["content"] == "print('still here')\n"


async def test_user_library_publish_is_idempotent_rejected(env: Any) -> None:
    client, _srv, auth = env
    created = await client.post(
        "/api/users/me/skills",
        headers=auth,
        json={"name": "once-only", "content": SKILL_A},
    )
    assert created.status_code == 201, created.text
    first = await client.post(
        "/api/users/me/skills/once-only/publish", headers=auth, json={}
    )
    assert first.status_code == 201, first.text
    second = await client.post(
        "/api/users/me/skills/once-only/publish", headers=auth, json={}
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "PUBLISHED_SKILL_ALREADY_EXISTS"
    plaza = (await client.get("/api/skills/published", headers=auth)).json()
    assert len([row for row in plaza if row["source_skill_slug"] == "once-only"]) == 1


async def test_user_library_invalid_inputs_are_4xx(env: Any, monkeypatch: Any) -> None:
    client, _srv, auth = env
    for bad in ("../escape", ".hidden", "with/slash"):
        r = await client.post(
            "/api/users/me/skills",
            headers=auth,
            json={"name": bad, "content": SKILL_A},
        )
        assert r.status_code == 400, (bad, r.text)

    bad_slug = await client.get("/api/users/me/skills/.bad", headers=auth)
    assert bad_slug.status_code == 400, bad_slug.text

    from octop.infra.skills import skillhub_market

    async def missing(_slug: str):
        raise skillhub_market.SkillHubSkillNotFound("missing")

    monkeypatch.setattr(skillhub_market, "download_skillhub_package", missing)
    missing_res = await client.post(
        "/api/users/me/skills/hub/install",
        headers=auth,
        json={"skill_name": "no-such-skill"},
    )
    assert missing_res.status_code == 404, missing_res.text


async def test_user_library_presentation_metadata_kept(env: Any) -> None:
    client, _srv, auth = env
    from octop.infra.skills import skillhub_market

    manifest = (
        "---\nname: fancy-skill\ndescription: raw desc\n"
        "metadata:\n  octop:\n    label:\n      zh: 花哨技能\n      en: Fancy Skill\n"
        "    emoji: ✨\n    icon_url: /skills/market/fancy.png\n---\n# Body\n"
    )

    async def fake_download(_slug: str):
        return [("SKILL.md", manifest.encode("utf-8"))]

    original = skillhub_market.download_skillhub_package
    skillhub_market.download_skillhub_package = fake_download
    try:
        installed = await client.post(
            "/api/users/me/skills/hub/install",
            headers=auth,
            json={"skill_name": "fancy-skill"},
        )
        assert installed.status_code == 201, installed.text
    finally:
        skillhub_market.download_skillhub_package = original

    listed = (await client.get("/api/users/me/skills", headers=auth)).json()
    row = next(r for r in listed if r["slug"] == "fancy-skill")
    assert row["emoji"] == "✨"
    assert row["icon_url"] == "/skills/market/fancy.png"
    assert row["label"]["zh"] == "花哨技能"
    assert row["source"] == "market"


async def test_user_library_hot_sync_respects_whitelist_and_view(
    env_with_provider: Any,
) -> None:
    client, srv, auth = env_with_provider
    created_agent = await client.post(
        "/api/agents",
        headers=auth,
        json={
            "name": "whitelist-hot-sync",
            "config": {
                "providers": ["openai"],
                "user_skill_slugs": ["alpha"],
            },
        },
    )
    assert created_agent.status_code == 201, created_agent.text
    agent_id = created_agent.json()["agent_id"]

    for slug in ("alpha", "beta"):
        r = await client.post(
            "/api/users/me/skills",
            headers=auth,
            json={
                "name": slug,
                "content": f"---\nname: {slug}\ndescription: d\n---\n{slug}-v1\n",
            },
        )
        assert r.status_code == 201, r.text

    ws_dir = srv.app_runtime.agent_registry.resolve_workspace_dir(agent_id)
    view_dir = ws_dir / ".octop" / "user-library"
    assert (view_dir / "alpha" / "SKILL.md").is_file()
    assert not (view_dir / "beta").exists()

    updated = await client.put(
        "/api/users/me/skills/alpha",
        headers=auth,
        json={"content": "---\nname: alpha\ndescription: d\n---\nalpha-v2\n"},
    )
    assert updated.status_code == 200, updated.text
    assert "alpha-v2" in (view_dir / "alpha" / "SKILL.md").read_text(encoding="utf-8")


async def test_agent_config_rejects_traversal_user_skill_slugs(env: Any) -> None:
    client, _srv, auth = env
    bad_agent = await client.post(
        "/api/agents",
        headers=auth,
        json={
            "name": "bad-whitelist",
            "config": {"user_skill_slugs": ["../../2/skills/secret"]},
        },
    )
    assert bad_agent.status_code == 400, bad_agent.text

    bad_expert = await client.post(
        "/api/agents/from-expert/default",
        headers=auth,
        json={"name": "bad-whitelist-template", "user_skill_slugs": ["../escape"]},
    )
    assert bad_expert.status_code == 400, bad_expert.text

    ok = await client.post("/api/agents", headers=auth, json={"name": "good-agent"})
    assert ok.status_code == 201, ok.text
    bad_patch = await client.patch(
        f"/api/agents/{ok.json()['agent_id']}",
        headers=auth,
        json={"config": {"user_skill_slugs": ["../escape"]}},
    )
    assert bad_patch.status_code == 400, bad_patch.text
