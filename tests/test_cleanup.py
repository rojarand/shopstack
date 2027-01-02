from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from shopstack.cleanup import (
    cleanup_commands,
    execute_cleanup,
    plan_cleanup,
    resolve_cleanup_identity,
)
from shopstack.cli import main
from shopstack.config import ConfigurationError, load_configuration
from shopstack.infrastructure import compose_document, compose_yaml, render_stack
from shopstack.ingress import write_ingress_files
from shopstack.state import record_deployment_state
from shopstack.versioning import resolve_lock, write_lock
from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config


def _prepare_deployment(tmp_path: Path) -> None:
    loaded = write_config(tmp_path)
    config = loaded.config
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    write_lock(lock, tmp_path / "locks" / "shop.lock.json")
    stack = render_stack(config, lock)
    state = record_deployment_state(stack, lock, config_revision="rev")
    state_root = tmp_path / ".shopstack-state"
    directory = state_root / "org" / "shop"
    directory.mkdir(parents=True)
    (directory / "state.json").write_text(
        state.model_dump_json(indent=2, exclude_none=False) + "\n",
        encoding="utf-8",
    )
    (directory / "compose.yaml").write_text(
        compose_yaml(compose_document(stack)),
        encoding="utf-8",
    )
    assert stack.ingress is not None
    write_ingress_files(state_root, config, stack.ingress)


def test_cleanup_plan_and_execute_remove_runtime_ingress_state_and_config(tmp_path: Path) -> None:
    _prepare_deployment(tmp_path)
    loaded = load_configuration(tmp_path, project_id="shop")[0]
    state_root = tmp_path / ".shopstack-state"
    plan = plan_cleanup(
        tmp_path,
        organisation_id=loaded.config.organisation_id,
        project_id=loaded.config.project_id,
        state_root=state_root,
    )

    assert plan.compose_file is not None
    assert plan.image == "shopstack-app-org-shop:8.2.0"
    assert len(plan.volumes) >= 1

    calls: list[list[str]] = []

    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        return subprocess.CompletedProcess(list(argv), 0, "", "")

    removed = execute_cleanup(plan, runner=runner)

    assert len(calls) == 3
    assert "--env-file" not in calls[0]
    assert calls[0][-3:] == ["down", "--volumes", "--remove-orphans"]
    assert calls[1] == [
        "docker",
        "ps",
        "-aq",
        "--filter",
        "label=com.docker.compose.project=org-shop",
    ]
    assert calls[2] == ["docker", "image", "rm", "shopstack-app-org-shop:8.2.0"]
    assert not plan.project_dir.exists()
    assert not plan.lock_path.exists()
    assert not plan.state_dir.exists()
    assert not plan.organisation_path.exists()
    assert not (state_root / "host-nginx" / "conf.d" / "org-shop.conf").exists()
    assert (state_root / "host-nginx" / ".pending").is_file()
    assert removed


def test_cli_destroy_requires_confirmation(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _prepare_deployment(tmp_path)

    assert main(["destroy", str(tmp_path), "--project", "shop"]) == 1
    captured = capsys.readouterr()
    assert "destroy plan:" in captured.out
    assert "destructive cleanup requires explicit confirmation" in captured.err
    assert (tmp_path / "projects" / "shop" / "project.toml").is_file()
    assert (tmp_path / ".shopstack-state" / "org" / "shop" / "state.json").is_file()


def _write_incomplete_secrets(tmp_path: Path) -> None:
    project_toml = tmp_path / "projects" / "shop" / "project.toml"
    project_toml.write_text(
        project_toml.read_text(encoding="utf-8")
        + '\n[[secrets]]\nname = "DATABASE_PASSWORD"\npurpose = "Database password"\n'
        + '\n[[secrets]]\nname = "RESTIC_PASSWORD"\npurpose = "Backup password"\n',
        encoding="utf-8",
    )
    secrets_file = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_file.write_text("DATABASE_PASSWORD=value\n", encoding="utf-8")
    secrets_file.chmod(0o600)


def test_cli_destroy_plan_loads_when_secrets_are_missing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _prepare_deployment(tmp_path)
    _write_incomplete_secrets(tmp_path)
    with pytest.raises(ConfigurationError, match="missing required secret 'RESTIC_PASSWORD'"):
        load_configuration(tmp_path, project_id="shop")

    assert main(["destroy", str(tmp_path), "--project", "shop"]) == 1
    captured = capsys.readouterr()
    assert "destroy plan:" in captured.out
    assert "project: org/shop" in captured.out
    assert "destructive cleanup requires explicit confirmation" in captured.err


def test_cli_destroy_plan_loads_when_project_config_is_broken(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _prepare_deployment(tmp_path)
    (tmp_path / "projects" / "shop" / "project.toml").write_text(
        "this is not valid toml",
        encoding="utf-8",
    )
    (tmp_path / "organisation.toml").unlink()

    assert resolve_cleanup_identity(tmp_path, "shop").project == "org/shop"
    assert main(["destroy", str(tmp_path), "--project", "shop"]) == 1
    captured = capsys.readouterr()
    assert "destroy plan:" in captured.out
    assert "project: org/shop" in captured.out
    assert "destructive cleanup requires explicit confirmation" in captured.err


def test_cleanup_commands_do_not_read_secrets_env(tmp_path: Path) -> None:
    _prepare_deployment(tmp_path)
    secrets_file = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_file.write_text("NOT VALID LINE\n", encoding="utf-8")
    secrets_file.chmod(0o600)

    plan = plan_cleanup(tmp_path, organisation_id="org", project_id="shop")
    commands = cleanup_commands(plan)

    assert all("--env-file" not in command for command in commands)


def test_cleanup_commands_remove_state_volumes_without_compose_file(tmp_path: Path) -> None:
    _prepare_deployment(tmp_path)
    compose_file = tmp_path / ".shopstack-state" / "org" / "shop" / "compose.yaml"
    compose_file.unlink()

    plan = plan_cleanup(tmp_path, organisation_id="org", project_id="shop")
    commands = cleanup_commands(plan)

    assert any(command[:3] == ["docker", "volume", "rm"] for command in commands)
    assert all(command[1] != "compose" for command in commands)


def test_cleanup_removes_associated_containers_without_compose_file(tmp_path: Path) -> None:
    _prepare_deployment(tmp_path)
    compose_file = tmp_path / ".shopstack-state" / "org" / "shop" / "compose.yaml"
    compose_file.unlink()

    plan = plan_cleanup(tmp_path, organisation_id="org", project_id="shop")
    calls: list[list[str]] = []

    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        if argv[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(list(argv), 0, "container-b\ncontainer-a\n", "")
        return subprocess.CompletedProcess(list(argv), 0, "", "")

    execute_cleanup(plan, runner=runner)

    rm_call = ["docker", "rm", "-f", "container-a", "container-b"]
    assert rm_call in calls
    rm_index = calls.index(rm_call)
    volume_rm_indices = [
        index for index, argv in enumerate(calls) if argv[:3] == ["docker", "volume", "rm"]
    ]
    assert volume_rm_indices
    assert all(rm_index < index for index in volume_rm_indices)
