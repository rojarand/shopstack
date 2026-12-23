from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.cli import main
from shopstack.config import load_configuration
from shopstack.infrastructure import ObservedService, ObservedStack, compose_document, render_stack
from shopstack.state import record_deployment_state, verify_state
from shopstack.versioning import load_compatibility_catalog, load_lock, load_lock_for_restore


def test_new_shop_golden_path_without_live_docker(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "deployment"
    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "e2e-org",
                "--organisation-name",
                "E2E Organisation",
                "--project",
                "e2e-shop",
                "--name",
                "E2E Shop",
                "--domain",
                "e2e.example.test",
            ]
        )
        == 0
    )
    capsys.readouterr()

    secrets_path = root / "projects" / "e2e-shop" / "secrets.env"
    secrets_path.write_text(
        "DATABASE_PASSWORD=e2e-db-password\nADMIN_PASSWORD=e2e-admin-password\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)

    assert main(["validate", str(root), "--require-secrets"]) == 0
    assert capsys.readouterr().out == "valid: e2e-org/e2e-shop\n"

    lock_path = root / "locks" / "e2e-shop.lock.json"
    assert (
        main(
            [
                "resolve",
                str(root),
                "--project",
                "e2e-shop",
                "--output",
                str(lock_path),
            ]
        )
        == 0
    )
    capsys.readouterr()

    loaded = load_configuration(root, project_id="e2e-shop")[0]
    lock = load_lock(lock_path)
    restorable = load_lock_for_restore(
        lock_path,
        load_compatibility_catalog(),
        target_platform="linux/amd64",
        config=loaded.config,
        installed_web_server_version=lock.components.web.version,
    )
    assert restorable == lock
    assert lock.schema_version == 2
    assert lock.components.web.server == "nginx"

    stack = render_stack(loaded.config, lock)
    document = compose_document(stack)

    assert set(stack.services) == {"app", "db"}
    assert "web" not in document["services"]
    assert stack.services["app"].environment["PS_ADMIN_PASSWORD"] == "${ADMIN_PASSWORD}"
    assert stack.services["app"].environment["PS_SHOP_NAME"] == "E2E Shop"
    assert stack.ingress is not None
    assert stack.ingress.domains == ["e2e.example.test"]
    assert f"127.0.0.1:{stack.ingress.upstream_port}:80" in stack.services["app"].ports
    assert any(volume.endswith(":/var/www/html/var") for volume in stack.services["app"].volumes)

    state = record_deployment_state(stack, lock, config_revision="rev")
    assert state.ingress is not None
    assert state.ingress.upstream_port == stack.ingress.upstream_port
    assert "shopstack-e2e-shop-app-var-data" in " ".join(state.volumes)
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
