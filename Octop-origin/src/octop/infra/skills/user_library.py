"""User-level skill library (「我的技能」 real storage).

Skills the user creates / imports / installs from the market live under
``OCTOP_HOME/users/<uid>/skills/<slug>/`` — independent of any expert.
Experts mount their owner's library at runtime via ``skills_dir`` (see
``AgentManager._build_harness_config``), so every expert automatically
offers the owner's whole library instead of per-workspace copies.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from octop.infra.skills.presentation import apply_skill_presentation
from octop.infra.skills.skill_packages import SkillPackageError, validate_skill_slug
from octop.infra.utils.frontmatter import parse_frontmatter

DISABLED_FILENAME = ".disabled.json"
SOURCES_FILENAME = ".sources.json"
MANIFEST_FILENAME = "SKILL.md"

# Skill origins that may be published to the user plaza. Market/published
# installs are consumed content - republishing them would bypass the
# channel they came from, so only user-authored slugs are publishable.
SOURCE_USER = "user"
SOURCE_MARKET = "market"
SOURCE_PUBLISHED = "published"


def user_skills_dir(user_id: int, *, root: Path) -> Path:
    """``OCTOP_HOME/users/<uid>/skills`` — the user's own skill library."""
    return Path(root) / "users" / str(user_id) / "skills"


def library_skill_dir_for(root: Path, user_id: int | None) -> Path | None:
    """The user's library directory when it exists, else ``None``."""
    if not user_id:
        return None
    path = user_skills_dir(user_id, root=root)
    return path if path.is_dir() else None


def library_slugs(root: Path, user_id: int | None) -> set[str]:
    """Slugs currently present in the user's library (dirs with a manifest)."""
    if not user_id:
        return set()
    lib = user_skills_dir(user_id, root=root)
    if not lib.is_dir():
        return set()
    return {
        p.name
        for p in lib.iterdir()
        if p.is_dir() and not p.name.startswith(".") and (p / MANIFEST_FILENAME).is_file()
    }




def _safe_skill_slug(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    try:
        return validate_skill_slug(raw)
    except SkillPackageError:
        return None


def sync_user_library_view(
    store: "UserSkillStore",
    selected: Sequence[str] | None,
    view_dir: Path,
) -> int:
    """Mirror the selected library skills into an expert's view directory.

    ``view_dir`` lives inside the expert workspace (``.octop/user-library``)
    so the workspace-scoped backend can read it; the library itself stays in
    ``users/<uid>/skills``. ``selected=None`` mirrors the whole library
    (legacy experts without a white list). Returns the number of skills
    mirrored.

    Every slug is validated again here (defense in depth: the value comes from
    agent config) and resolved paths must stay inside *view_dir*.
    """
    slugs: set[str] = set()
    if selected is None:
        if store.root.is_dir():
            for entry in store.root.iterdir():
                if not entry.is_dir() or entry.name.startswith("."):
                    continue
                slug = _safe_skill_slug(entry.name)
                if slug and slug == entry.name and store.skill_exists(slug):
                    slugs.add(slug)
    else:
        for raw in selected:
            slug = _safe_skill_slug(raw)
            if slug and store.skill_exists(slug):
                slugs.add(slug)
    view_dir.mkdir(parents=True, exist_ok=True)
    view_root = view_dir.resolve()
    keep: set[str] = set()
    for slug in sorted(slugs):
        target = view_dir / slug
        if target.is_symlink():
            continue
        target_resolved = target.resolve()
        if target_resolved.parent != view_root:
            continue
        keep.add(slug)
        target_resolved.mkdir(parents=True, exist_ok=True)
        for rel, data in store.read_files(slug):
            target_file = (target_resolved / rel).resolve()
            if target_resolved not in target_file.parents:
                continue
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(data)
    for child in view_dir.iterdir():
        if child.is_symlink() or not child.is_dir():
            continue
        if child.name not in keep:
            shutil.rmtree(child, ignore_errors=True)
    return len(keep)

def read_library_disabled(root: Path, user_id: int | None) -> set[str]:
    """Slugs the user disabled in their own library."""
    if not user_id:
        return set()
    path = user_skills_dir(user_id, root=root) / DISABLED_FILENAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return set()
    if not isinstance(data, list):
        return set()
    return {str(item) for item in data}


class UserSkillStore:
    """File-backed skill library for one user (plain host directory)."""

    def __init__(self, root: Path) -> None:
        self._root = Path(root)

    @property
    def root(self) -> Path:
        return self._root

    def ensure_dir(self) -> Path:
        self._root.mkdir(parents=True, exist_ok=True)
        return self._root

    # --- paths ------------------------------------------------------------

    def skill_root(self, slug: str) -> Path:
        return self._root / validate_skill_slug(slug)

    @property
    def disabled_path(self) -> Path:
        return self._root / DISABLED_FILENAME

    @property
    def sources_path(self) -> Path:
        return self._root / SOURCES_FILENAME

    # --- origins ----------------------------------------------------------

    def _read_sources(self) -> dict[str, str]:
        try:
            data = json.loads(self.sources_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def get_source(self, slug: str) -> str:
        """Origin of one library skill (default ``user`` for legacy copies)."""
        return self._read_sources().get(slug, SOURCE_USER)

    def has_source_record(self, slug: str) -> bool:
        """Whether *slug* carries an explicit origin record.

        ``get_source`` cannot answer this: it falls back to ``SOURCE_USER`` for
        slugs that were never recorded, so a caller checking "is this already
        tracked?" via ``get_source(slug) != SOURCE_USER`` also re-examines
        explicitly ``user``-marked skills. Backfills that infer an origin from
        the market catalog must use this instead, otherwise a user's own skill
        whose slug happens to match a catalog entry gets relabelled as
        ``market`` and can never be published to the plaza again.
        """
        return slug in self._read_sources()

    def set_source(self, slug: str, source: str) -> None:
        sources = self._read_sources()
        sources[slug] = source
        self.ensure_dir()
        self.sources_path.write_text(
            json.dumps(sources, sort_keys=True), encoding="utf-8"
        )

    def forget_source(self, slug: str) -> None:
        sources = self._read_sources()
        if slug in sources:
            sources.pop(slug)
            self.ensure_dir()
            self.sources_path.write_text(
                json.dumps(sources, sort_keys=True), encoding="utf-8"
            )

    # --- listing ----------------------------------------------------------

    def list_skills(self) -> list[dict[str, Any]]:
        """Summaries for every ``<slug>/SKILL.md`` in the library."""
        out: list[dict[str, Any]] = []
        disabled = self.get_disabled()
        if not self._root.is_dir():
            return out
        for entry in sorted(self._root.iterdir(), key=lambda p: p.name):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            manifest = entry / MANIFEST_FILENAME
            if not manifest.is_file():
                continue
            try:
                raw = manifest.read_text(encoding="utf-8")
                meta, _body = parse_frontmatter(raw)
            except (OSError, UnicodeDecodeError):
                out.append(
                    {
                        "slug": entry.name,
                        "name": entry.name,
                        "description": "",
                        "enabled": True,
                        "kind": "workspace",
                        "corrupt": True,
                    }
                )
                continue
            if meta.get("removed"):
                continue
            out.append(
                apply_skill_presentation(
                    {
                        "slug": entry.name,
                        "name": str(meta.get("name") or entry.name),
                        "description": str(meta.get("description") or ""),
                        "enabled": entry.name not in disabled,
                        "kind": "workspace",
                        "source": self.get_source(entry.name),
                    },
                    meta,
                )
            )
        return out

    # --- single skill -----------------------------------------------------

    def skill_exists(self, slug: str) -> bool:
        try:
            safe = validate_skill_slug(slug)
        except SkillPackageError:
            return False
        return (self.skill_root(safe) / MANIFEST_FILENAME).is_file()

    def read_manifest(self, slug: str) -> tuple[dict[str, Any], str]:
        raw = (self.skill_root(slug) / MANIFEST_FILENAME).read_text(
            encoding="utf-8"
        )
        return parse_frontmatter(raw)

    def read_files(self, slug: str) -> list[tuple[str, bytes]]:
        """All files of one skill as ``(relative_path, bytes)`` pairs."""
        root = self.skill_root(slug)
        if not (root / MANIFEST_FILENAME).is_file():
            raise FileNotFoundError(slug)
        files: list[tuple[str, bytes]] = []
        for path in sorted(root.rglob("*")):
            if path.is_file():
                files.append(
                    (path.relative_to(root).as_posix(), path.read_bytes())
                )
        return files

    def write_files(self, slug: str, files: Sequence[tuple[str, bytes]]) -> None:
        skill_root = self.skill_root(slug)
        if skill_root.exists():
            shutil.rmtree(skill_root)
        skill_root.mkdir(parents=True, exist_ok=True)
        dirs = [rel for rel, _content in files if rel.endswith("/")]
        payload = [(rel, c) for rel, c in files if not rel.endswith("/")]
        for rel in dirs:
            (skill_root / rel.strip("/")).mkdir(parents=True, exist_ok=True)
        for rel, content in payload:
            target = skill_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

    def write_manifest(self, slug: str, content: str) -> None:
        """Overwrite only SKILL.md, preserving sibling files and directories."""
        root = self.skill_root(slug)
        root.mkdir(parents=True, exist_ok=True)
        (root / MANIFEST_FILENAME).write_text(content, encoding="utf-8")

    def delete_skill(self, slug: str) -> None:
        root = self.skill_root(slug)
        if root.exists():
            shutil.rmtree(root)
        disabled = self.get_disabled()
        if slug in disabled:
            self.set_disabled([s for s in disabled if s != slug])
        self.forget_source(slug)

    # --- enable / disable -------------------------------------------------

    def get_disabled(self) -> list[str]:
        try:
            raw = self.disabled_path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError, ValueError):
            return []
        if not isinstance(data, list):
            return []
        return [str(item) for item in data]

    def set_disabled(self, slugs: Iterable[str]) -> None:
        self.ensure_dir()
        self.disabled_path.write_text(
            json.dumps(sorted(set(slugs))), encoding="utf-8"
        )

    def enable(self, slug: str) -> None:
        disabled = self.get_disabled()
        if slug in disabled:
            self.set_disabled([s for s in disabled if s != slug])

    def disable(self, slug: str) -> None:
        disabled = self.get_disabled()
        if slug not in disabled:
            self.set_disabled([*disabled, slug])


class UserLibraryInstallTarget:
    """``SkillInstallTarget`` adapter writing into a user library."""

    def __init__(self, store: UserSkillStore) -> None:
        self._store = store

    async def skill_exists(self, slug: str) -> bool:
        return self._store.skill_exists(slug)

    async def write_files(self, slug: str, files: list[tuple[str, bytes]]) -> None:
        self._store.write_files(slug, files)

    async def after_install(self, slug: str, *, enable: bool | None = None) -> None:
        if enable:
            self._store.enable(slug)


# --- migration ---------------------------------------------------------------


def collect_workspace_skill_dirs(workspace_dir: Path) -> list[Path]:
    """Skill source directories of one agent workspace (legacy + canonical).

    Returns the actual skill-container directories (the ones whose children
    are ``<slug>/SKILL.md``), deduplicated, canonical ``.octop/skills`` last
    so it wins on same-slug conflicts by mtime comparison in the migration.
    """
    sources: list[Path] = []
    for container in (
        Path(workspace_dir) / "skills",
        Path(workspace_dir) / ".octop" / "skills",
    ):
        if container.is_dir() and any(
            (child / MANIFEST_FILENAME).is_file()
            for child in container.iterdir()
            if child.is_dir()
        ):
            sources.append(container)
    return sources


def import_skill_dir(
    store: UserSkillStore,
    slug: str,
    source_dir: Path,
) -> str:
    """Copy one ``<slug>/`` directory into the library.

    Returns ``"imported"`` | ``"identical"`` | ``"conflict"``. An existing
    library copy is kept (the library always wins over stale workspace
    copies); a differing workspace copy is reported as a conflict and left
    in place for manual resolution.
    """
    if store.skill_exists(slug):
        existing = dict(store.read_files(slug))
        incoming = dict(_read_dir_files(source_dir))
        if existing == incoming:
            return "identical"
        return "conflict"
    store.write_files(slug, _read_dir_files(source_dir))
    return "imported"


def _read_dir_files(source_dir: Path) -> list[tuple[str, bytes]]:
    files: list[tuple[str, bytes]] = []
    for path in sorted(source_dir.rglob("*")):
        if path.is_file():
            files.append((path.relative_to(source_dir).as_posix(), path.read_bytes()))
    return files


def pick_newest_slug_dirs(
    containers: Iterable[Path],
) -> dict[str, Path]:
    """Map ``slug -> newest <slug>/`` directory across skill containers."""
    best: dict[str, tuple[float, Path]] = {}
    for container in containers:
        if not container.is_dir():
            continue
        for child in container.iterdir():
            if not child.is_dir() or child.name.startswith("."):
                continue
            if not (child / MANIFEST_FILENAME).is_file():
                continue
            try:
                mtime = (child / MANIFEST_FILENAME).stat().st_mtime
            except OSError:
                continue
            prev = best.get(child.name)
            if prev is None or mtime > prev[0]:
                best[child.name] = (mtime, child)
    return {slug: path for slug, (_mtime, path) in best.items()}
