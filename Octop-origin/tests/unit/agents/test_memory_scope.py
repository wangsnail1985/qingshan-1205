"""Memory scope settings → harness config kwargs.

Default scope is ``user``: one memory store per speaking account, experts hold
no memory of their own. An explicit ``memory_scope=agent`` setting keeps the
legacy per-agent stores.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from octop.infra.agents.memory.scope import (
    MEMORY_SCOPE_AGENT,
    MEMORY_SCOPE_KEY,
    MEMORY_SCOPE_USER,
    memory_scope_harness_kwargs,
    resolve_memory_scope,
    user_memory_backend_kwargs,
    user_memory_dir,
    user_memory_filenames,
    user_memory_namespace,
    user_memory_store_backend,
)
from octop.infra.utils.paths import PathLayout


def _settings(values: dict[str, str]):
    return values.get


def test_defaults_to_user_scope(tmp_path: Path) -> None:
    paths = PathLayout(tmp_path / "octop-home")
    kwargs = memory_scope_harness_kwargs(
        _settings({}),
        paths=paths,
        supported_fields={"memory_scope", "memory_user_store_dir"},
    )
    assert resolve_memory_scope(_settings({})) == MEMORY_SCOPE_USER
    assert kwargs["memory_scope"] == MEMORY_SCOPE_USER
    assert kwargs["memory_user_store_dir"] == str(tmp_path / "octop-home" / "users")


def test_explicit_agent_scope_keeps_legacy_stores(tmp_path: Path) -> None:
    paths = PathLayout(tmp_path / "octop-home")
    kwargs = memory_scope_harness_kwargs(
        _settings({MEMORY_SCOPE_KEY: "agent"}),
        paths=paths,
        supported_fields={"memory_scope"},
    )
    assert kwargs == {"memory_scope": MEMORY_SCOPE_AGENT}


def test_unrecognized_value_falls_back_to_user_scope(tmp_path: Path) -> None:
    assert resolve_memory_scope(_settings({MEMORY_SCOPE_KEY: "nonsense"})) == MEMORY_SCOPE_USER


def test_pypi_harness_gets_no_scope_kwargs(tmp_path: Path) -> None:
    """The released harness does not know memory_scope; stay unchanged there."""
    paths = PathLayout(tmp_path / "octop-home")
    kwargs = memory_scope_harness_kwargs(
        _settings({}),
        paths=paths,
        supported_fields={"memory_enabled"},
    )
    assert kwargs == {}


def _config(*, postgresql: bool) -> SimpleNamespace:
    database = SimpleNamespace(is_postgresql=postgresql)
    if postgresql:
        database.postgresql_conninfo = lambda: "postgresql://control-plane/octop"
    return SimpleNamespace(database=database)


def test_account_stores_follow_the_control_plane(tmp_path: Path, monkeypatch) -> None:
    """Every expert and the dashboard must resolve an account store to one place."""
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path))
    sqlite = _config(postgresql=False)
    assert user_memory_backend_kwargs(sqlite) == {}
    assert user_memory_store_backend(sqlite, 7) == (
        "sqlite",
        {"db_path": str(tmp_path / "users" / "7" / "memory.sqlite")},
    )
    assert user_memory_dir(7) == tmp_path / "users" / "7"
    assert user_memory_namespace(7) == "user_7"

    postgres = _config(postgresql=True)
    assert user_memory_backend_kwargs(postgres) == {
        "memory_backend": {"type": "postgres", "dsn": "postgresql://control-plane/octop"}
    }
    assert user_memory_store_backend(postgres, 7) == (
        "postgres",
        {"dsn": "postgresql://control-plane/octop"},
    )


def test_user_scope_ignores_the_experts_own_memory_backend(tmp_path: Path) -> None:
    """An expert cannot scatter account memory across databases of its choosing."""
    from octop.infra.agents.manager import _resolve_memory_backend_kwargs  # noqa: PLC0415

    dsn = "postgresql://somewhere-else/one"
    cfg = {"memory": {"backend": {"type": "postgres", "dsn": dsn}}}
    sqlite_control_plane = _config(postgresql=False)

    in_user_scope = _resolve_memory_backend_kwargs(
        cfg, workspace_dir=tmp_path, config=sqlite_control_plane, user_scope=True
    )
    assert in_user_scope == {}

    in_agent_scope = _resolve_memory_backend_kwargs(
        cfg, workspace_dir=tmp_path, config=sqlite_control_plane, user_scope=False
    )
    assert in_agent_scope == {"memory_backend": {"type": "postgres", "dsn": dsn}}


def test_account_memory_filenames_cover_store_and_dossier() -> None:
    assert user_memory_filenames() == (
        "memory.sqlite",
        "memory.sqlite-wal",
        "memory.sqlite-shm",
        "memory.sqlite-journal",
        "USER.md",
        "MEMORY.md",
    )


def test_account_store_follows_the_served_layout_not_the_environment(
    tmp_path: Path, monkeypatch
) -> None:
    """A server started with an explicit home must not be answered from $OCTOP_HOME."""
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "elsewhere"))
    served = PathLayout(tmp_path / "served")

    assert user_memory_store_backend(_config(postgresql=False), 7, paths=served) == (
        "sqlite",
        {"db_path": str(served.root / "users" / "7" / "memory.sqlite")},
    )


def test_deleting_an_account_closes_its_memory_in_every_running_expert(tmp_path: Path) -> None:
    """Experts this account never owned may still hold its store open."""
    from octop.config import OctopConfig  # noqa: PLC0415
    from octop.infra.agents.manager import AgentManager  # noqa: PLC0415
    from octop.infra.db.migrate import run_migrations  # noqa: PLC0415
    from octop.infra.db.pool import SqlitePool  # noqa: PLC0415
    from octop.infra.db.services import build_shared_services  # noqa: PLC0415

    paths = PathLayout(tmp_path / ".octop")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    try:
        run_migrations(db)
        services = build_shared_services(db=db, paths=paths, config=OctopConfig())
        manager = AgentManager(repos=services.repos, paths=services.paths)

        def explode(_user_id: str) -> None:
            raise RuntimeError("store already gone")

        released: list[str] = []
        experts = [
            SimpleNamespace(
                agent=SimpleNamespace(_memory_runtime=SimpleNamespace(release_user=released.append))
            ),
            SimpleNamespace(agent=SimpleNamespace(_memory_runtime=SimpleNamespace())),
            SimpleNamespace(agent=object()),
            SimpleNamespace(
                agent=SimpleNamespace(_memory_runtime=SimpleNamespace(release_user=explode))
            ),
        ]
        manager._harness_manager = SimpleNamespace(list_agents=lambda: experts)

        manager.release_user_memory(7)
        manager.release_user_memory(7)
        assert released == ["7", "7"]

        manager._harness_manager = None
        manager.release_user_memory(7)
        assert released == ["7", "7"]
    finally:
        db.close()


def test_deleting_an_account_closes_the_store_on_an_older_harness(
    tmp_path: Path, monkeypatch
) -> None:
    """A harness without release_user() only caches the services: drop and close them here."""
    import threading  # noqa: PLC0415

    from octop.config import OctopConfig  # noqa: PLC0415
    from octop.infra.agents import manager as manager_module  # noqa: PLC0415
    from octop.infra.agents.memory import thread_cleanup  # noqa: PLC0415
    from octop.infra.db.migrate import run_migrations  # noqa: PLC0415
    from octop.infra.db.pool import SqlitePool  # noqa: PLC0415
    from octop.infra.db.services import build_shared_services  # noqa: PLC0415

    paths = PathLayout(tmp_path / ".octop")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    try:
        run_migrations(db)
        services = build_shared_services(db=db, paths=paths, config=OctopConfig())
        manager = manager_module.AgentManager(repos=services.repos, paths=services.paths)
        memory = object()
        old_runtime = SimpleNamespace(
            _user_services={"7": SimpleNamespace(memory=memory), "9": SimpleNamespace()},
            _user_services_lock=threading.RLock(),
        )
        manager._harness_manager = SimpleNamespace(
            list_agents=lambda: [
                SimpleNamespace(agent=SimpleNamespace(_memory_runtime=old_runtime))
            ]
        )
        closed: list[object] = []
        monkeypatch.setattr(thread_cleanup, "close_memory", closed.append)

        manager.release_user_memory(7)

        assert list(old_runtime._user_services) == ["9"], "other accounts keep their store"
        assert closed == [memory]
    finally:
        db.close()


def test_managed_harness_config_uses_control_plane_user_store_backend(
    tmp_path: Path, monkeypatch
) -> None:
    from octop.config import OctopConfig
    from octop.infra.agents.manager import AgentManager
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.pool import SqlitePool
    from octop.infra.db.services import build_shared_services

    paths = PathLayout(tmp_path / ".octop")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    try:
        run_migrations(db)
        services = build_shared_services(db=db, paths=paths, config=OctopConfig())
        manager = AgentManager(repos=services.repos, paths=services.paths)
        manager._config = SimpleNamespace(
            default_timezone="UTC",
            database=SimpleNamespace(
                is_postgresql=True,
                postgresql_conninfo=lambda: "postgresql://control-plane/octop",
            ),
        )
        owner_id = services.repos.user_repo.create(
            username="owner", password_hash="h", role="user"
        )
        services.repos.agent_repo.create(
            agent_id="M1", user_id=owner_id, name="managed", kind="managed"
        )
        row = services.repos.agent_repo.get("M1")
        assert row is not None
        cfg = manager._managed_harness_config(
            row,
            cfg={"memory": {"memory_enabled": True}},
            harness_workspace=tmp_path,
            backend=SimpleNamespace(type="filesystem"),
        )
        assert cfg.memory_scope == "user"
        assert cfg.memory_backend == {
            "type": "postgres",
            "dsn": "postgresql://control-plane/octop",
        }
    finally:
        db.close()
