from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from shopstack.infrastructure import (
    Action,
    ActionKind,
    DockerComposeProvider,
    InfrastructureError,
    ObserveError,
    Plan,
    apply_commands,
    parse_ps_lines,
)


def _completed(
    stdout: str = "", stderr: str = "", code: int = 0
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, stdout, stderr)


def test_parse_ps_lines_handles_json_and_noise() -> None:
    output = (
        '{"Service":"web","Image":"nginx:1@sha256:a","State":"running","ID":"abc"}\n'
        "garbage line\n"
        '{"Service":"db","Image":"mariadb:11@sha256:b","State":"running"}\n'
    )

    entries = parse_ps_lines(output)

    assert [entry["Service"] for entry in entries] == ["web", "db"]


def test_apply_commands_map_actions_to_docker_compose(tmp_path: Path) -> None:
    compose_file = tmp_path / "compose.yaml"
    plan = Plan(
        actions=[
            Action(service="db", kind=ActionKind.CREATE, detail=""),
            Action(service="web", kind=ActionKind.UPDATE, detail=""),
            Action(service="app", kind=ActionKind.REPLACE, detail=""),
            Action(service="cache", kind=ActionKind.NOOP, detail=""),
            Action(service="stale", kind=ActionKind.DELETE, detail=""),
        ]
    )

    commands = apply_commands(compose_file, "org/shop", plan)

    assert commands[0] == [
        "docker",
        "compose",
        "-f",
        str(compose_file),
        "-p",
        "org/shop",
        "up",
        "-d",
        "--no-deps",
        "db",
    ]
    assert "--force-recreate" in commands[2]
    assert commands[3] == [
        "docker",
        "compose",
        "-f",
        str(compose_file),
        "-p",
        "org/shop",
        "rm",
        "-sf",
        "stale",
    ]
    assert len(commands) == 4


def test_apply_commands_refuses_unknown(tmp_path: Path) -> None:
    plan = Plan(actions=[Action(service="db", kind=ActionKind.UNKNOWN, detail="")])

    with pytest.raises(InfrastructureError, match="unknown"):
        apply_commands(tmp_path / "compose.yaml", "org/shop", plan)


def test_provider_observe_reads_config_digest_from_labels(tmp_path: Path) -> None:
    compose_file = tmp_path / "compose.yaml"
    calls: list[list[str]] = []

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        if "inspect" in argv:
            return _completed(stdout="sha256:" + "f" * 64 + "\n")
        return _completed(
            stdout=('{"Service":"web","Image":"nginx:1@sha256:a","State":"running","ID":"c1"}\n')
        )

    provider = DockerComposeProvider(compose_file, "org/shop", runner=runner)
    observed = provider.observe()

    assert observed.services["web"].config_digest == "sha256:" + "f" * 64
    assert observed.services["web"].image == "nginx:1@sha256:a"
    assert len(calls) == 2


def test_provider_observe_raises_on_docker_failure(tmp_path: Path) -> None:
    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return _completed(stderr="docker: command not found\n", code=1)

    provider = DockerComposeProvider(tmp_path / "compose.yaml", "org/shop", runner=runner)

    with pytest.raises(ObserveError, match="command not found"):
        provider.observe()


def test_provider_apply_runs_commands_and_reports_failures(tmp_path: Path) -> None:
    compose_file = tmp_path / "compose.yaml"
    results: list[str] = []

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        command = " ".join(argv)
        results.append(command)
        if "up" in argv:
            return _completed()
        return _completed(stderr="boom\n", code=1)

    provider = DockerComposeProvider(compose_file, "org/shop", runner=runner)
    plan = Plan(actions=[Action(service="db", kind=ActionKind.CREATE, detail="")])

    applied = provider.apply(plan)
    assert applied == [results[0]]
    assert "up" in results[0]


def test_apply_commands_include_env_file(tmp_path: Path) -> None:
    compose_file = tmp_path / "compose.yaml"
    env_file = tmp_path / "secrets.env"
    plan = Plan(actions=[Action(service="db", kind=ActionKind.CREATE, detail="")])

    commands = apply_commands(compose_file, "org/shop", plan, env_file=env_file)

    assert commands[0][:4] == ["docker", "compose", "--env-file", str(env_file)]


def test_observe_all_includes_all_flag(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        return _completed(stdout="")

    provider = DockerComposeProvider(tmp_path / "compose.yaml", "org/shop", runner=runner)
    provider.observe(all=True)

    assert "--all" in calls[0]


def test_verify_volumes_and_networks(tmp_path: Path) -> None:
    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if "volume" in argv:
            return _completed()
        return _completed(stderr="not found\n", code=1)

    provider = DockerComposeProvider(tmp_path / "compose.yaml", "org/shop", runner=runner)

    assert provider.verify_volumes(["v1"]) == {"v1": True}
    assert provider.verify_networks(["n1"]) == {"n1": False}


def test_provider_exec_readonly_runs_compose_exec(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        return _completed(stdout="probe output")

    provider = DockerComposeProvider(tmp_path / "compose.yaml", "org/shop", runner=runner)

    assert provider.exec_readonly("app", ["php", "-r", "echo 1;"]) == "probe output"
    assert calls == [
        [
            "docker",
            "compose",
            "-f",
            str(tmp_path / "compose.yaml"),
            "-p",
            "org/shop",
            "exec",
            "-T",
            "app",
            "php",
            "-r",
            "echo 1;",
        ]
    ]


def test_provider_exec_readonly_reports_failure(tmp_path: Path) -> None:
    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return _completed(stderr="container is not running\n", code=1)

    provider = DockerComposeProvider(tmp_path / "compose.yaml", "org/shop", runner=runner)

    with pytest.raises(InfrastructureError, match="container is not running"):
        provider.exec_readonly("app", ["true"])
