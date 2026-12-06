"""Per-speaker USER.md / MEMORY.md in the system prompt (user-scoped memory)."""

from __future__ import annotations

import asyncio
from typing import Any

from deepagents.backends.protocol import FileDownloadResponse
from deepagents.middleware.memory import MemoryMiddleware

from octop_harness.middleware.memory_dossier import UserDossierMiddleware

AGENTS, MEMORY, USER = "/AGENTS.md", "/MEMORY.md", "/USER.md"
MARKER = "#dossier-user"
DOSSIER = {MEMORY: "MEMORY.md", USER: "USER.md"}


class Workspace:
    """Expert workspace: answers every source it is asked for."""

    def __init__(self) -> None:
        self.requested: list[list[str]] = []

    def download_files(self, paths: list[str]) -> list[FileDownloadResponse]:
        self.requested.append(list(paths))
        return [FileDownloadResponse(path=path, content=f"workspace {path}".encode(), error=None) for path in paths]

    async def adownload_files(self, paths: list[str]) -> list[FileDownloadResponse]:
        return self.download_files(paths)


def dossier_files(*users: str) -> dict[str, dict[str, str]]:
    return {user: {"USER.md": f"{user} profile", "MEMORY.md": f"{user} strong memory"} for user in users}


def build(files: dict[str, dict[str, str]]) -> tuple[UserDossierMiddleware, Workspace]:
    def read(user: str | None, name: str) -> bytes | None:
        text = files.get(user or "", {}).get(name) or ""
        return text.encode() or None

    workspace = Workspace()
    middleware = UserDossierMiddleware(
        backend=workspace,
        sources=[AGENTS, MEMORY, USER],
        dossier=DOSSIER,
        read_document=read,
        system_prompt="MEMORY\n{agent_memory}",
    )
    return middleware, workspace


def run(
    middleware: UserDossierMiddleware, configurable: dict[str, Any], state: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    return middleware.before_agent(state or {}, None, {"configurable": configurable})


def test_dossier_comes_from_the_speaking_user_not_the_workspace() -> None:
    middleware, workspace = build(dossier_files("7"))

    update = run(middleware, {"user": "7"})

    assert update == {
        "memory_contents": {AGENTS: "workspace /AGENTS.md", USER: "7 profile", MEMORY: "7 strong memory", MARKER: "7"}
    }
    # The expert's own copies are never read.
    assert workspace.requested == [[AGENTS]]
    prompt = middleware._format_agent_memory(update["memory_contents"])
    assert "7 profile" in prompt
    assert "workspace /USER.md" not in prompt
    assert MARKER not in prompt
    assert isinstance(middleware, MemoryMiddleware)
    assert middleware.name == "MemoryMiddleware"


def test_dossier_is_snapshotted_once_per_session() -> None:
    middleware, workspace = build(dossier_files("7"))
    state: dict[str, Any] = {}
    state.update(run(middleware, {"user": "7"}))

    assert run(middleware, {"user": "7"}, state) is None
    assert workspace.requested == [[AGENTS]]


def test_dossier_is_swapped_when_the_speaker_changes() -> None:
    middleware, _ = build(dossier_files("7", "8"))
    state: dict[str, Any] = {}
    state.update(run(middleware, {"user": "7"}))

    swapped = run(middleware, {"user": "8"}, state)["memory_contents"]

    assert swapped == {
        AGENTS: "workspace /AGENTS.md",
        USER: "8 profile",
        MEMORY: "8 strong memory",
        MARKER: "8",
    }
    # The next speaker of the session has no dossier at all.
    state.update({"memory_contents": swapped})
    left = run(middleware, {"user": "8", "memory_user": None}, state)["memory_contents"]
    assert left == {AGENTS: "workspace /AGENTS.md", MARKER: ""}


def test_unresolved_speaker_gets_no_dossier() -> None:
    middleware, _ = build(dossier_files("7"))

    # The run only knows a fallback identity (an IM sender standing in for the expert owner).
    assert run(middleware, {"user": "7", "memory_user": None}) == {
        "memory_contents": {AGENTS: "workspace /AGENTS.md", MARKER: ""}
    }
    assert run(middleware, {})["memory_contents"][MARKER] == ""


def test_snapshot_from_before_the_marker_is_cleaned_up() -> None:
    middleware, _ = build(dossier_files("7"))
    # A session opened before this middleware existed still holds the expert's copies.
    legacy = {
        "memory_contents": {
            AGENTS: "workspace /AGENTS.md",
            USER: "workspace /USER.md",
            MEMORY: "workspace /MEMORY.md",
        }
    }

    cleaned = run(middleware, {"user": "7"}, legacy)["memory_contents"]

    assert cleaned == {AGENTS: "workspace /AGENTS.md", USER: "7 profile", MEMORY: "7 strong memory", MARKER: "7"}


def test_unreadable_dossier_is_skipped() -> None:
    def read(user: str | None, name: str) -> bytes | None:
        raise OSError("file is locked")

    middleware = UserDossierMiddleware(
        backend=Workspace(),
        sources=[USER],
        dossier={USER: "USER.md"},
        read_document=read,
        system_prompt=None,
    )

    assert run(middleware, {"user": "7"}) == {"memory_contents": {MARKER: "7"}}


def test_async_hook_resolves_the_speaker_too() -> None:
    middleware, workspace = build(dossier_files("7"))

    update = asyncio.run(middleware.abefore_agent({}, None, {"configurable": {"user": "7"}}))

    assert update["memory_contents"][USER] == "7 profile"
    assert workspace.requested == [[AGENTS]]
