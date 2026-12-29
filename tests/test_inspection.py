from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from shopstack.application import PRESTASHOP_PROBE_SCRIPT, parse_prestashop_probe
from shopstack.cli import main
from shopstack.config import load_configuration
from shopstack.infrastructure import InfrastructureError, ObservedService, ObservedStack
from shopstack.inspection import (
    admin_url,
    inspect_deployment,
    render_access_lines,
    render_inspection_lines,
    render_prestashop_field_lines,
)
from shopstack.state import DeploymentState, RecordedService, StateStore
from tests.support import write_config


def _probe_payload(**overrides: object) -> str:
    data: dict[str, object] = {
        "database_reachable": True,
        "database_error": None,
        "installed": True,
        "installer_present": False,
        "admin_dir": "admin8371",
        "admin_email": "admin@shop.example.com",
        "shop_domain": "shop.example.com",
        "shop_domain_ssl": "shop.example.com",
        "ssl_enabled": False,
        "ssl_enabled_everywhere": False,
        "db_prefix": "ps_",
        "application_version": "8.2.0",
        "theme": "classic",
        "employee_count": 1,
        "employee_disabled_count": 0,
        "module_enabled_count": 9,
    }
    data.update(overrides)
    return json.dumps(data)


class _FakeProvider:
    def __init__(
        self,
        services: dict[str, str],
        *,
        stdout: str = "",
        error: Exception | None = None,
    ) -> None:
        self._services = services
        self._stdout = stdout
        self._error = error
        self.exec_commands: list[tuple[str, list[str]]] = []

    def observe(self, *, all: bool = False) -> ObservedStack:
        return ObservedStack(
            services={
                name: ObservedService(name=name, image=f"image-{name}", state=state)
                for name, state in self._services.items()
            }
        )

    def exec_readonly(self, service: str, command: Sequence[str]) -> str:
        self.exec_commands.append((service, list(command)))
        if self._error is not None:
            raise self._error
        return self._stdout


def _write_deployment_state(root: Path) -> None:
    state = DeploymentState(
        project="org/shop",
        compose_project_name="org-shop",
        platform="linux/amd64",
        shopstack_version="0.1.0",
        config_revision="rev",
        lock_sha256="sha256:" + "a" * 64,
        applied_at="2025-01-01T00:00:00+00:00",
        services={
            "app": RecordedService(
                name="app",
                image="shopstack-app-org-shop:8.2.0",
                config_digest="sha256:" + "b" * 64,
                stateful=True,
            ),
            "db": RecordedService(
                name="db",
                image="mariadb:11",
                config_digest="sha256:" + "c" * 64,
                stateful=True,
            ),
        },
        volumes=["org-shop_shopstack-shop-app-var-data"],
        networks=[],
    )
    StateStore(root / ".shopstack-state").save(
        "org",
        "shop",
        state,
        "services: {}\n",
    )


def test_parse_prestashop_probe_reads_fields() -> None:
    fields = parse_prestashop_probe(_probe_payload(admin_dir="admin8371"))

    assert fields.installed is True
    assert fields.admin_dir == "admin8371"
    assert fields.admin_email == "admin@shop.example.com"
    assert fields.ssl_enabled is False
    assert fields.module_enabled_count == 9


def test_parse_prestashop_probe_rejects_invalid_output() -> None:
    with pytest.raises(ValueError, match="invalid JSON"):
        parse_prestashop_probe("not json")

    with pytest.raises(ValueError, match="no output"):
        parse_prestashop_probe("  \n")


def test_inspect_deployment_uses_live_probe_and_renders_admin_url(tmp_path: Path) -> None:
    write_config(tmp_path)
    _write_deployment_state(tmp_path)
    config = load_configuration(tmp_path, project_id="shop", load_secrets=False)[0].config
    provider = _FakeProvider(
        {"app": "running", "db": "running"},
        stdout=_probe_payload(),
    )

    inspection = inspect_deployment(
        config,
        root=tmp_path,
        state_dir=tmp_path / ".shopstack-state",
        provider_factory=lambda _compose, _project: provider,
    )

    assert inspection.live.available is True
    assert inspection.live.services == {"app": "running", "db": "running"}
    assert admin_url(inspection) == "http://shop.example.com/admin8371/"
    assert len(provider.exec_commands) == 1
    assert provider.exec_commands[0][0] == "app"
    assert provider.exec_commands[0][1][-1] == PRESTASHOP_PROBE_SCRIPT

    rendered = "\n".join(render_access_lines(inspection, root=tmp_path))
    assert "Admin: http://shop.example.com/admin8371/" in rendered
    assert "Admin email: admin@shop.example.com" in rendered
    assert "/admin/" not in rendered

    fields_rendered = "\n".join(render_prestashop_field_lines(inspection))
    assert "admin directory: admin8371" in fields_rendered
    assert "enabled modules: 9" in fields_rendered
    assert "theme: classic" in fields_rendered


def test_inspect_deployment_blocks_login_for_default_admin_directory(tmp_path: Path) -> None:
    write_config(tmp_path)
    _write_deployment_state(tmp_path)
    config = load_configuration(tmp_path, project_id="shop", load_secrets=False)[0].config
    provider = _FakeProvider(
        {"app": "running", "db": "running"},
        stdout=_probe_payload(admin_dir="admin"),
    )

    inspection = inspect_deployment(
        config,
        root=tmp_path,
        state_dir=tmp_path / ".shopstack-state",
        provider_factory=lambda _compose, _project: provider,
    )

    assert inspection.live.available is True
    assert admin_url(inspection) is None
    rendered = "\n".join(render_access_lines(inspection, root=tmp_path))
    assert "Admin: unavailable (default admin directory is still named 'admin'" in rendered
    assert "PrestaShop blocks back-office login until it is renamed" in rendered
    assert "Admin fix: rebuild and apply" in rendered
    assert "http://shop.example.com/admin/" not in rendered
    fields_rendered = "\n".join(render_prestashop_field_lines(inspection))
    assert "admin directory: admin (default; PrestaShop blocks login until renamed)" in (
        fields_rendered
    )


def test_inspect_deployment_reports_stopped_app_without_probing(tmp_path: Path) -> None:
    write_config(tmp_path)
    _write_deployment_state(tmp_path)
    config = load_configuration(tmp_path, project_id="shop", load_secrets=False)[0].config
    provider = _FakeProvider({"app": "exited", "db": "running"})

    inspection = inspect_deployment(
        config,
        root=tmp_path,
        state_dir=tmp_path / ".shopstack-state",
        provider_factory=lambda _compose, _project: provider,
    )

    assert inspection.live.available is False
    assert inspection.live.unavailable_reason is not None
    assert "not running" in inspection.live.unavailable_reason
    assert admin_url(inspection) is None
    assert provider.exec_commands == []

    rendered = "\n".join(render_access_lines(inspection, root=tmp_path))
    assert "Admin: unavailable" in rendered
    assert "not running" in rendered
    assert "/admin/" not in rendered


def test_inspect_deployment_reports_probe_failure(tmp_path: Path) -> None:
    write_config(tmp_path)
    _write_deployment_state(tmp_path)
    config = load_configuration(tmp_path, project_id="shop", load_secrets=False)[0].config
    provider = _FakeProvider(
        {"app": "running", "db": "running"},
        error=InfrastructureError("exec failed"),
    )

    inspection = inspect_deployment(
        config,
        root=tmp_path,
        state_dir=tmp_path / ".shopstack-state",
        provider_factory=lambda _compose, _project: provider,
    )

    assert inspection.live.available is False
    assert inspection.live.unavailable_reason == "application probe failed: exec failed"
    assert inspection.live.services == {"app": "running", "db": "running"}


def test_inspect_deployment_without_recorded_state_does_not_call_docker(tmp_path: Path) -> None:
    write_config(tmp_path)
    config = load_configuration(tmp_path, project_id="shop", load_secrets=False)[0].config

    def fail_provider(_compose: Path, _project: str) -> _FakeProvider:
        raise AssertionError("provider must not be created without recorded state")

    inspection = inspect_deployment(
        config,
        root=tmp_path,
        state_dir=tmp_path / ".shopstack-state",
        provider_factory=fail_provider,
    )

    assert inspection.live.available is False
    assert inspection.live.unavailable_reason == "no recorded deployment"
    lines = render_inspection_lines(
        inspection,
        root=tmp_path,
        state_dir=tmp_path / ".shopstack-state",
    )
    rendered = "\n".join(lines)
    assert "recorded:\n  none" in rendered
    assert "live:\n  unavailable: no recorded deployment" in rendered
    assert "/admin/" not in rendered


def test_cli_inspect_does_not_require_secrets(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + '\n[[secrets]]\nname = "ADMIN_PASSWORD"\npurpose = "Admin password"\n',
        encoding="utf-8",
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text("ADMIN_PASSWORD=value\n", encoding="utf-8")
    secrets_path.chmod(0o644)

    assert main(["inspect", str(tmp_path)]) == 0

    captured = capsys.readouterr()
    assert captured.err == ""
    assert "project: org/shop" in captured.out
    assert "Admin: unavailable (no recorded deployment)" in captured.out
    assert "permissions 0644 are too open" in captured.out
    assert "/admin/" not in captured.out


def test_cli_inspect_fields_only_reports_unavailable_live_probe(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_config(tmp_path)

    assert main(["inspect", str(tmp_path), "--fields-only"]) == 0

    captured = capsys.readouterr()
    assert captured.out == "prestashop:\n  unavailable: no recorded deployment\n"
