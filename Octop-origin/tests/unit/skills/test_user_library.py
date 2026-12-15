"""Unit tests for the user-level skill library helpers."""

from __future__ import annotations

from pathlib import Path

import pytest

from octop.infra.skills.user_library import UserSkillStore, sync_user_library_view


def _skill(store: UserSkillStore, slug: str, body: str = "body") -> None:
    store.write_files(
        slug,
        [("SKILL.md", f"---\nname: {slug}\ndescription: d\n---\n{body}\n".encode())],
    )


def test_sync_user_library_view_skips_traversal_and_keeps_view_inside(tmp_path: Path) -> None:
    root = tmp_path
    own_store = UserSkillStore(root / "users" / "1" / "skills")
    victim_store = UserSkillStore(root / "users" / "2" / "skills")
    _skill(own_store, "alpha", "own")
    _skill(victim_store, "secret", "victim-secret")

    view_dir = tmp_path / "ws" / ".octop" / "user-library"
    copied = sync_user_library_view(
        own_store,
        [
            "alpha",
            "../../2/skills/secret",
            "../escape",
            "..",
            "/abs",
            ".hidden",
        ],
        view_dir,
    )

    assert copied == 1
    assert (view_dir / "alpha" / "SKILL.md").is_file()
    # Traversal entries must not be mirrored anywhere in the workspace or outside.
    assert not (tmp_path / "ws" / ".octop" / "secret").exists()
    assert not (tmp_path / "ws" / "2" / "skills" / "secret").exists()
    assert not (tmp_path / "ws" / ".octop" / "escape").exists()


def test_sync_user_library_view_none_skips_invalid_dir_names(tmp_path: Path) -> None:
    store = UserSkillStore(tmp_path / "users" / "1" / "skills")
    _skill(store, "alpha")
    # A legacy/odd directory whose name starts with "." is ignored by the whole
    # library mirror as before.
    _skill(store, "beta")

    view_dir = tmp_path / "ws" / ".octop" / "user-library"
    assert sync_user_library_view(store, None, view_dir) == 2
    assert {p.name for p in view_dir.iterdir()} == {"alpha", "beta"}


def test_write_manifest_preserves_siblings(tmp_path: Path) -> None:
    store = UserSkillStore(tmp_path / "users" / "1" / "skills")
    store.write_files(
        "alpha",
        [
            ("SKILL.md", b"---\nname: alpha\n---\nold\n"),
            ("scripts/run.py", b"print('hi')\n"),
            ("references/api.md", b"# API\n"),
        ],
    )

    store.write_manifest("alpha", "---\nname: alpha\n---\nnew\n")

    assert (store.root / "alpha" / "SKILL.md").read_text(encoding="utf-8").endswith("new\n")
    assert (store.root / "alpha" / "scripts" / "run.py").read_text() == "print('hi')\n"
    assert (store.root / "alpha" / "references" / "api.md").read_text() == "# API\n"


def test_skill_root_rejects_invalid_slug(tmp_path: Path) -> None:
    store = UserSkillStore(tmp_path / "users" / "1" / "skills")
    with pytest.raises(Exception):
        store.skill_root("../escape")
    assert store.skill_exists("../escape") is False
