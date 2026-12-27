from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def test_runtime_entrypoint_has_valid_shell_syntax() -> None:
    script = _REPO_ROOT / "docker" / "runtime-entrypoint.sh"

    result = subprocess.run(["sh", "-n", str(script)], check=False, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def test_launcher_runs_container_as_root_with_host_uid_and_gid(tmp_path: Path) -> None:
    fake_repo = tmp_path / "repo"
    (fake_repo / "bin").mkdir(parents=True)
    (fake_repo / "bin" / "shopstack").write_text(
        (_REPO_ROOT / "bin" / "shopstack").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"

    _write_executable(
        fake_bin / "id",
        '#!/bin/sh\ncase "$1" in\n  -u) echo 1000 ;;\n  -g) echo 1000 ;;\n  *) exit 1 ;;\nesac\n',
    )
    _write_executable(
        fake_bin / "docker",
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$SHOPSTACK_TEST_DOCKER_LOG"\nexit 0\n',
    )
    _write_executable(
        fake_bin / "nginx",
        "#!/bin/sh\necho 'nginx version: nginx/1.29.0' >&2\n",
    )
    _write_executable(fake_bin / "sudo", "#!/bin/sh\nexit 0\n")
    _write_executable(
        fake_bin / "getent",
        "#!/bin/sh\n"
        'if [ "$1" = group ] && [ "$2" = docker ]; then\n'
        '  echo "docker:x:985:zebul"\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n",
    )

    env = dict(os.environ)
    log_dir = tmp_path / "logs"
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    env["SHOPSTACK_TEST_DOCKER_LOG"] = str(docker_log)
    env["SHOPSTACK_LOG_DIR"] = str(log_dir)

    result = subprocess.run(
        ["sh", str(fake_repo / "bin" / "shopstack"), "version"],
        cwd=workspace,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    lines = docker_log.read_text(encoding="utf-8").splitlines()
    run_line = next(line for line in lines if line.startswith("run "))
    tokens = shlex.split(run_line)

    assert tokens[:3] == ["run", "--rm", "--user"]
    assert tokens[3] == "0:0"
    assert "1000:1000" not in tokens
    assert "-e" in tokens
    assert "SHOPSTACK_HOST_UID=1000" in tokens
    assert "SHOPSTACK_HOST_GID=1000" in tokens
    group_add_index = tokens.index("--group-add")
    assert tokens[group_add_index + 1] == "985"
    assert tokens[-2:] == ["shopstack:0.1.0", "version"]
    assert f"{log_dir}:/var/log/shopstack" in tokens
    assert "SHOPSTACK_LOG_FILE=/var/log/shopstack/shopstack.log" in tokens
    launcher_log = (log_dir / "launcher.log").read_text(encoding="utf-8")
    assert "starting launcher" in launcher_log
    assert "running shopstack version" in launcher_log
    assert "finished with status 0" in launcher_log
