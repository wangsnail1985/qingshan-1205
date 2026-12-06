"""tests/unit/test_db_factory.py"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from octop.config import load_config
from octop.infra.db.factory import open_database, should_defer_control_plane_db
from octop.infra.utils.paths import PathLayout


def test_legacy_config_without_database_uses_paths_db(tmp_path: Path):
    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({"port": 9000}))
    paths = PathLayout(root)
    cfg = load_config(paths.config)
    assert cfg.database_in_file is False
    pool = open_database(cfg, paths)
    assert pool.path == paths.db


def test_should_defer_when_sqlite_file_missing(tmp_path: Path):
    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({"port": 8088}))
    paths = PathLayout(root)
    cfg = load_config(paths.config)
    assert should_defer_control_plane_db(cfg, paths) is True


def test_should_not_defer_when_sqlite_exists(tmp_path: Path):
    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({"port": 8088}))
    (root / "octop.db").write_bytes(b"")
    paths = PathLayout(root)
    cfg = load_config(paths.config)
    assert should_defer_control_plane_db(cfg, paths) is False


def test_should_not_defer_when_database_env_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({"port": 8088}))
    monkeypatch.setenv("OCTOP_DATABASE_SQLITE_PATH", str(root / "env.db"))
    paths = PathLayout(root)
    cfg = load_config(paths.config)
    assert should_defer_control_plane_db(cfg, paths) is False


def test_should_not_defer_postgresql(tmp_path: Path):
    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(
        json.dumps(
            {
                "database": {
                    "driver": "postgresql",
                    "host": "localhost",
                    "database": "octop",
                    "user": "octop",
                    "password": "x",
                }
            }
        )
    )
    paths = PathLayout(root)
    cfg = load_config(paths.config)
    assert should_defer_control_plane_db(cfg, paths) is False


def test_sqlite_probe_does_not_create_missing_file(tmp_path: Path):
    from octop.config import DatabaseConfig
    from octop.infra.db.probe import probe_database

    root = tmp_path / ".octop"
    root.mkdir()
    paths = PathLayout(root)
    target = root / "data" / "fresh.db"
    assert not target.exists()
    probe_database(
        DatabaseConfig(driver="sqlite", sqlite_path="data/fresh.db"),
        paths,
    )
    assert not target.exists()
    assert target.parent.is_dir()


def test_config_with_database_section_uses_sqlite_path(tmp_path: Path):
    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(
        json.dumps({"database": {"driver": "sqlite", "sqlite_path": "data/app.db"}})
    )
    paths = PathLayout(root)
    cfg = load_config(paths.config)
    assert cfg.database_in_file is True
    pool = open_database(cfg, paths)
    assert pool.path == root / "data" / "app.db"


def test_env_sqlite_path_without_database_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({"port": 8088}))
    monkeypatch.setenv("OCTOP_DATABASE_SQLITE_PATH", "/tmp/custom-octop.db")
    paths = PathLayout(root)
    cfg = load_config(paths.config)
    assert cfg.database_in_file is False
    pool = open_database(cfg, paths)
    assert pool.path == cfg.database.resolve_sqlite_path(paths.root)


def test_postgresql_returns_postgres_pool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Unit test without live server: monkeypatch PostgresPool.__init__ to no-op pool.
    from octop.infra.db import factory as factory_mod
    from octop.infra.db.pool import PostgresPool

    created: dict[str, str] = {}

    class FakePool(PostgresPool):
        def __init__(self, conninfo: str, **kwargs: object) -> None:
            created["conninfo"] = conninfo
            self.dialect = "postgresql"

        def close(self) -> None:
            return None

    monkeypatch.setattr(factory_mod, "PostgresPool", FakePool)

    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(
        json.dumps(
            {
                "database": {
                    "driver": "postgresql",
                    "host": "localhost",
                    "database": "octop",
                    "user": "octop",
                    "password": "x",
                }
            }
        )
    )
    paths = PathLayout(root)
    cfg = load_config(paths.config)
    pool = open_database(cfg, paths)
    assert pool.dialect == "postgresql"
    assert "octop" in created["conninfo"]


def _fake_pool_class(created: dict[str, object]) -> type:
    from octop.infra.db.pool import PostgresPool

    class FakePool(PostgresPool):
        def __init__(self, conninfo: str, **kwargs: object) -> None:
            created["conninfo"] = conninfo
            created["kwargs"] = kwargs
            self.dialect = "postgresql"

        def close(self) -> None:
            return None

    return FakePool


def test_postgresql_pool_sizes_reach_the_pool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The configured pool bounds must be handed to psycopg_pool, not the old 1/8."""
    from octop.infra.db import factory as factory_mod

    created: dict[str, object] = {}
    monkeypatch.setattr(factory_mod, "PostgresPool", _fake_pool_class(created))

    root = tmp_path / ".octop"
    root.mkdir()
    (root / "config.json").write_text(
        json.dumps(
            {
                "database": {
                    "driver": "postgresql",
                    "host": "localhost",
                    "database": "octop",
                    "user": "octop",
                    "password": "x",
                    "pool_min_size": 2,
                    "pool_max_size": 24,
                }
            }
        ),
        encoding="utf-8",
    )
    paths = PathLayout(root)
    open_database(load_config(paths.config), paths)

    assert created["kwargs"] == {"min_size": 2, "max_size": 24}


def test_postgresql_pool_sizes_default_to_one_and_eight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from octop.infra.db import factory as factory_mod

    created: dict[str, object] = {}
    monkeypatch.setattr(factory_mod, "PostgresPool", _fake_pool_class(created))
    monkeypatch.setenv("OCTOP_DATABASE_URL", "postgresql://octop:x@localhost:5432/octop")

    root = tmp_path / ".octop"
    root.mkdir()
    paths = PathLayout(root)
    open_database(load_config(paths.config), paths)

    assert created["kwargs"] == {"min_size": 1, "max_size": 8}


def test_postgresql_pool_sizes_from_env_reach_the_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from octop.infra.db import factory as factory_mod

    created: dict[str, object] = {}
    monkeypatch.setattr(factory_mod, "PostgresPool", _fake_pool_class(created))
    monkeypatch.setenv("OCTOP_DATABASE_URL", "postgresql://octop:x@localhost:5432/octop")
    monkeypatch.setenv("OCTOP_DATABASE_POOL_MIN", "3")
    monkeypatch.setenv("OCTOP_DATABASE_POOL_MAX", "40")

    root = tmp_path / ".octop"
    root.mkdir()
    paths = PathLayout(root)
    open_database(load_config(paths.config), paths)

    assert created["kwargs"] == {"min_size": 3, "max_size": 40}
