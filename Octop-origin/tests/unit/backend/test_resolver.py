"""Tests for backend resolver helpers."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from deepagents.backends import CompositeBackend
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.backend.resolver import (
    _workspace_scoped_root,
    backend_spec_supports_execution,
    default_agent_backend_spec,
    neutralize_disowned_workspace_root,
)


def test_default_agent_backend_spec_posix_uses_host_root(tmp_path: Path) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="posix")):
        spec = default_agent_backend_spec(ws)
    assert spec == {"type": "local_shell", "root_dir": "/", "virtual_mode": True}


@pytest.mark.skipif(os.name != "posix", reason="POSIX host-root default cwd is '/'")
def test_default_agent_backend_resolve_host_root_wraps_artifacts(tmp_path: Path) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    backend = resolve_backend(default_agent_backend_spec(ws), workspace_dir=ws)

    assert isinstance(backend, CompositeBackend)
    assert backend.artifacts_root == str(ws.resolve())
    assert backend_spec_supports_execution({"type": "local_shell", "root_dir": "/"})
    assert str(getattr(backend, "cwd", None)) == "/"

    history = ws / "conversation_history" / "thread.md"
    result = backend.write(str(history), "context summary")
    assert result.error is None
    assert history.read_text(encoding="utf-8") == "context summary"


def test_default_agent_backend_resolve_workspace_file_ops(tmp_path: Path) -> None:
    """Workspace mkdir/move/delete via BackendWorkspace — both host-root and scoped defaults."""
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    backend = resolve_backend(default_agent_backend_spec(ws), workspace_dir=ws)
    cwd = getattr(backend, "cwd", None)
    if os.name == "nt":
        assert Path(str(cwd)).resolve() == ws.resolve()
    else:
        assert str(cwd) == "/"
    workspace = BackendWorkspace(backend, ws)
    workspace.mkdir("source")
    (ws / "source" / "note.txt").write_text("ok", encoding="utf-8")
    workspace.move("source", "moved")
    assert (ws / "moved" / "note.txt").read_text(encoding="utf-8") == "ok"
    workspace.delete("moved")
    assert not (ws / "moved").exists()


def test_default_agent_backend_spec_windows_scopes_to_workspace(tmp_path: Path) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        spec = default_agent_backend_spec(ws)
    assert spec == {
        "type": "local_shell",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }


def test_workspace_scoped_root_heals_sentinels(tmp_path: Path) -> None:
    for root in ("/", "\\", "", "  /  "):
        assert _workspace_scoped_root(root, tmp_path) == str(tmp_path.resolve()), root


def test_workspace_scoped_root_heals_root_disowning_workspace(tmp_path: Path) -> None:
    # Production failure mode: a root from an older create flow (C:/) while the
    # workspace sits on another drive — every turn fails with path-outside-root.
    other = tmp_path / "other-location"
    ws = tmp_path / "agents" / "AGT1"
    assert _workspace_scoped_root(str(other), ws) == str(ws.resolve())


def test_workspace_scoped_root_keeps_root_containing_workspace(tmp_path: Path) -> None:
    assert _workspace_scoped_root(str(tmp_path), tmp_path / "agents" / "AGT1") is None
    # harness falls back to workspace_dir on its own; do not rewrite absent config.
    assert _workspace_scoped_root(None, tmp_path) is None


def test_neutralize_disowned_workspace_root_is_passthrough_on_posix(tmp_path: Path) -> None:
    """POSIX keeps harness's host-rooted "/" default untouched."""
    spec = {"type": "local_shell", "root_dir": "/", "virtual_mode": True}
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="posix")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=tmp_path)
    assert out == spec


def test_neutralize_posix_heals_migrated_windows_drive_root(tmp_path: Path) -> None:
    """Production failure mode (public Ubuntu deploy): rows migrated from the
    Windows machine keep root_dir "D:/octop-data" — relative nonsense on
    POSIX, so BackendWorkspace glob keys resolve to None and expert
    publishing raises "workspace backend cannot list files". Heal it to the
    workspace.
    """
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    spec = {"type": "local_shell", "root_dir": "D:/octop-data", "virtual_mode": True}
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="posix")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=ws)
    assert out == {
        "type": "local_shell",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }


def test_neutralize_posix_heals_filesystem_drive_root(tmp_path: Path) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    spec = {"type": "filesystem", "root_dir": "E:/", "virtual_mode": True}
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="posix")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=ws)
    assert out == {
        "type": "filesystem",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }


def test_neutralize_posix_composite_drive_default_heals(tmp_path: Path) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    spec: dict[str, Any] = {
        "type": "composite",
        "default": {"type": "local_shell", "root_dir": "D:/octop-data", "virtual_mode": True},
        "routes": {
            "/project/": {
                "type": "local_shell",
                "root_dir": "D:/octop-data",
                "virtual_mode": True,
            }
        },
    }
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="posix")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=ws)
    assert out["default"] == {
        "type": "local_shell",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }
    # Route sub-backends are user-pinned and left untouched.
    assert out["routes"] == spec["routes"]


def test_neutralize_posix_keeps_genuine_linux_root(tmp_path: Path) -> None:
    """A genuine POSIX root that disowns the workspace is left alone — only
    Windows drive paths heal on POSIX (narrow scope for the migration bug)."""
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    spec = {"type": "local_shell", "root_dir": "/srv/octop-data", "virtual_mode": True}
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="posix")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=ws)
    assert out == spec


def test_windows_neutralize_local_shell_host_root_scopes_to_workspace(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(
            {"type": "local_shell", "root_dir": "/", "virtual_mode": True},
            workspace_dir=ws,
        )
    assert out == {
        "type": "local_shell",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }


def test_windows_neutralize_filesystem_empty_root_scopes_to_workspace(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(
            {"type": "filesystem", "root_dir": "", "virtual_mode": True},
            workspace_dir=ws,
        )
    # Preserve filesystem type; only rewrite the host-root sentinel.
    assert out == {
        "type": "filesystem",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }


def test_windows_neutralize_heals_explicit_root_disowning_workspace(
    tmp_path: Path,
) -> None:
    # An explicit root is only honored when it actually contains the workspace;
    # a disjoint root (older create flow storing C:/ for an E: workspace) fails
    # every turn, so scope it to the workspace instead of keeping it broken.
    spec = {"type": "local_shell", "root_dir": "D:\\develop", "virtual_mode": True}
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=tmp_path)
    assert out == {
        "type": "local_shell",
        "root_dir": str(tmp_path.resolve()),
        "virtual_mode": True,
    }


def test_windows_neutralize_keeps_explicit_root_containing_workspace(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    spec = {"type": "local_shell", "root_dir": str(tmp_path), "virtual_mode": True}
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=ws)
    assert out == spec


def test_windows_neutralize_heals_wrong_drive_root(tmp_path: Path) -> None:
    """Production shape: stored root (C:/) while the workspace lives elsewhere.

    Exercised with a concrete disjoint root because pytest's tmp_path may sit
    on the same drive as ``C:/`` — the code path (root disowns workspace) is
    identical.
    """
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    spec = {"type": "local_shell", "root_dir": "D:\\develop", "virtual_mode": True}
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=ws)
    assert out == {
        "type": "local_shell",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }


def test_windows_neutralize_keeps_missing_root_dir(tmp_path: Path) -> None:
    spec = {"type": "local_shell", "virtual_mode": True}
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=tmp_path)
    assert out == spec


def test_windows_neutralize_composite_default_host_root_scoped(tmp_path: Path) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    spec: dict[str, Any] = {
        "type": "composite",
        "default": {"type": "local_shell", "root_dir": "/", "virtual_mode": True},
        "routes": {},
    }
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=ws)
    assert out["default"] == {
        "type": "local_shell",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }
    assert out["routes"] == {}


def test_windows_neutralize_composite_healthy_default_kept(tmp_path: Path) -> None:
    spec: dict[str, Any] = {
        "type": "composite",
        "default": {"type": "local_shell", "virtual_mode": True},
        "routes": {
            "/project/": {
                "type": "local_shell",
                "root_dir": "D:\\develop",
                "virtual_mode": True,
            }
        },
    }
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=tmp_path)
    assert out == spec


def test_windows_neutralize_composite_disowning_default_scoped(tmp_path: Path) -> None:
    ws = tmp_path / "agents" / "AGT001"
    ws.mkdir(parents=True)
    spec: dict[str, Any] = {
        "type": "composite",
        "default": {"type": "local_shell", "root_dir": "D:\\develop", "virtual_mode": True},
        "routes": {
            "/project/": {
                "type": "local_shell",
                "root_dir": "D:\\develop",
                "virtual_mode": True,
            }
        },
    }
    with patch("octop.infra.backend.resolver.os", SimpleNamespace(name="nt")):
        out = neutralize_disowned_workspace_root(spec, workspace_dir=ws)
    assert out["default"] == {
        "type": "local_shell",
        "root_dir": str(ws.resolve()),
        "virtual_mode": True,
    }
    # Route sub-backends are user-pinned and left untouched.
    assert out["routes"] == spec["routes"]
