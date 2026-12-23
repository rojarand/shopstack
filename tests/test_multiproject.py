from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from shopstack.backup import BackupService, RestoreService, SnapshotInfo
from shopstack.config import (
    ConfigurationError,
    LoadedConfiguration,
    ResolvedConfiguration,
    load_configuration,
)
from shopstack.infrastructure import (
    DesiredStack,
    ObservedService,
    ObservedStack,
    compose_document,
    compose_yaml,
    render_stack,
)
from shopstack.state import StateStore, lock_sha256, record_deployment_state, verify_state
from shopstack.versioning import DeploymentLock, resolve_lock
from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config


class _FakeBackupEngine:
    def __init__(self) -> None:
        self._count = 0

    def init(self) -> None:
        pass

    def backup(self, paths: list[str], *, tags: list[str] | None = None) -> str:
        self._count += 1
        key = "\0".join(paths)
        return "snap-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]

    def snapshots(self) -> list[SnapshotInfo]:
        return [
            SnapshotInfo(id="snap", time="2026-01-01T00:00:00Z") for _index in range(self._count)
        ]

    def check(self) -> None:
        pass

    def restore(self, snapshot_id: str, target: str) -> None:
        Path(target).mkdir(parents=True, exist_ok=True)
        (Path(target) / "restored").write_text("x", encoding="utf-8")

    def forget(self, snapshot_id: str, *, keep_daily: int) -> None:
        pass


def _resolve_and_render(
    root: Path,
) -> tuple[
    tuple[LoadedConfiguration, ...],
    dict[str, tuple[ResolvedConfiguration, DeploymentLock, DesiredStack]],
]:
    loaded = load_configuration(root)
    results = {}
    for item in loaded:
        lock = resolve_lock(
            item.config,
            fixture_catalog(),
            platform="linux/amd64",
            shopstack_version="0.1.0",
            shopstack_revision="rev",
            installed_web_server_version=TEST_NGINX_VERSION,
        )
        results[item.config.project_id] = (item.config, lock, render_stack(item.config, lock))
    return loaded, results


def test_two_projects_resolve_and_render_without_leakage(tmp_path: Path) -> None:
    write_config(tmp_path, project_id="shop-a")
    write_config(tmp_path, project_id="shop-b")

    loaded, results = _resolve_and_render(tmp_path)

    assert len(loaded) == 2
    _config_a, _lock_a, stack_a = results["shop-a"]
    _config_b, _lock_b, stack_b = results["shop-b"]

    assert stack_a.compose_project_name != stack_b.compose_project_name
    assert stack_a.services["app"].image != stack_b.services["app"].image
    assert stack_a.services["db"].volumes != stack_b.services["db"].volumes
    assert stack_a.services["app"].ports != stack_b.services["app"].ports
    assert set(stack_a.services) == {"app", "cache", "db"}


def test_two_projects_full_lifecycle_without_leakage(tmp_path: Path) -> None:
    write_config(tmp_path, project_id="shop-a")
    write_config(tmp_path, project_id="shop-b")

    loaded, results = _resolve_and_render(tmp_path)
    state_dir = tmp_path / ".shopstack-state"
    store = StateStore(state_dir)
    manifests = []

    for item in loaded:
        config = item.config
        lock, stack = results[config.project_id][1], results[config.project_id][2]

        # deploy
        state = record_deployment_state(stack, lock, config_revision="rev")
        store.save(
            config.organisation_id,
            config.project_id,
            state,
            compose_yaml(compose_document(stack)),
        )

        # verify
        observed = ObservedStack(
            services={
                name: ObservedService(
                    name=name,
                    image=service.image,
                    config_digest=service.config_digest(),
                    state="running",
                )
                for name, service in stack.services.items()
            }
        )
        report = verify_state(
            state,
            observed,
            volumes={name: True for name in state.volumes},
            networks={"default": True},
        )
        assert report.healthy is True

        # backup + restore
        engine = _FakeBackupEngine()
        manifest = BackupService(engine).create(
            project=state.project,
            paths=[str(state_dir / config.organisation_id / config.project_id)],
            repository="/repo",
            lock_sha256=lock_sha256(lock),
        )
        manifests.append(manifest)

        provenance = RestoreService(engine).restore(
            manifest.snapshot_id,
            str(tmp_path / f"restored-{config.project_id}"),
            manifest=manifest,
            approve=True,
        )
        assert provenance.verified is True

    assert len({manifest.project for manifest in manifests}) == 2
    assert len({manifest.snapshot_id for manifest in manifests}) == 2


def test_duplicate_domain_across_projects_is_rejected(tmp_path: Path) -> None:
    write_config(tmp_path, project_id="shop-a")
    project_dir = tmp_path / "projects" / "shop-b"
    project_dir.mkdir(parents=True)
    (project_dir / "project.toml").write_text(
        """
schema_version = 1
id = "shop-b"
name = "Shop B"
organisation = "org"
domains = ["shop-a.example.com"]
""".lstrip(),
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError, match="already used"):
        load_configuration(tmp_path)


def test_secret_files_are_isolated_per_project(tmp_path: Path) -> None:
    (tmp_path / "organisation.toml").write_text(
        'schema_version = 1\nid = "org"\nname = "Example"\n', encoding="utf-8"
    )
    (tmp_path / "projects" / "shop-a").mkdir(parents=True)
    (tmp_path / "projects" / "shop-a" / "project.toml").write_text(
        """
schema_version = 1
id = "shop-a"
name = "Shop A"
organisation = "org"
domains = ["shop-a.example.com"]

[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"
""".lstrip(),
        encoding="utf-8",
    )
    (tmp_path / "projects" / "shop-b").mkdir(parents=True)
    (tmp_path / "projects" / "shop-b" / "project.toml").write_text(
        """
schema_version = 1
id = "shop-b"
name = "Shop B"
organisation = "org"
domains = ["shop-b.example.com"]
""".lstrip(),
        encoding="utf-8",
    )

    secret = "project-a-secret-value"
    secrets_path = tmp_path / "projects" / "shop-a" / "secrets.env"
    secrets_path.write_text(f"DATABASE_PASSWORD={secret}\n", encoding="utf-8")
    secrets_path.chmod(0o600)

    loaded = load_configuration(tmp_path)

    # Only shop-a has a secret file; shop-b must not see it.
    by_project = {item.config.project_id: item for item in loaded}
    assert by_project["shop-a"].secret_file is not None
    assert by_project["shop-a"].secret_file.get("DATABASE_PASSWORD") == secret
    assert by_project["shop-b"].secret_file is None
    assert secret not in repr(by_project["shop-a"])


def test_loopback_port_collision_across_projects_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_config(tmp_path, project_id="shop-a")
    write_config(tmp_path, project_id="shop-b")
    from shopstack.config import loader as loader_module

    monkeypatch.setattr(loader_module, "project_upstream_port", lambda _org, _project: 20001)

    with pytest.raises(ConfigurationError, match="loopback ingress port 20001"):
        load_configuration(tmp_path)
