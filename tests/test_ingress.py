from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.config.models import ResolvedConfiguration, TlsSettings
from shopstack.ingress import (
    IngressError,
    detect_installed_nginx_version,
    host_config_filename,
    parse_nginx_version_output,
    parse_nginx_version_value,
    project_upstream_port,
    render_ingress,
    render_vhost,
    validate_installed_nginx_version,
    write_ingress_files,
)
from shopstack.versioning import resolve_lock
from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config


def _config_and_lock(tmp_path: Path, *, tls_enabled: bool = False) -> ResolvedConfiguration:
    loaded = write_config(tmp_path)
    config = loaded.config
    if tls_enabled:
        settings = config.settings.model_copy(
            update={
                "tls": TlsSettings(
                    enabled=True,
                    provider="letsencrypt",
                    challenge="http-01",
                    email="ops@example.com",
                )
            }
        )
        config = config.model_copy(update={"settings": settings})
    resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    return config


def test_project_upstream_port_is_deterministic_and_project_specific() -> None:
    first = project_upstream_port("org", "shop-a")
    second = project_upstream_port("org", "shop-b")

    assert first == project_upstream_port("org", "shop-a")
    assert 20000 <= first <= 29999
    assert first != second


def test_render_vhost_proxies_to_loopback_and_serves_acme(tmp_path: Path) -> None:
    config = _config_and_lock(tmp_path)
    port = project_upstream_port(config.organisation_id, config.project_id)

    text = render_vhost(
        config.organisation_id,
        config.project_id,
        list(config.domains),
        port,
        tls_enabled=False,
    )

    assert "server_name shop.example.com;" in text
    assert f"proxy_pass http://127.0.0.1:{port};" in text
    assert "/.well-known/acme-challenge/" in text
    assert "ssl_certificate" not in text
    assert text.startswith("# Managed by Shopstack.")


def test_render_vhost_enables_tls_redirect_and_cert_paths(tmp_path: Path) -> None:
    config = _config_and_lock(tmp_path, tls_enabled=True)
    port = project_upstream_port(config.organisation_id, config.project_id)

    text = render_vhost(
        config.organisation_id,
        config.project_id,
        list(config.domains),
        port,
        tls_enabled=True,
    )

    assert "listen 443 ssl;" in text
    assert "return 301 https://$host$request_uri;" in text
    assert "/etc/nginx/shopstack-tls/org-shop.crt" in text
    assert "/etc/nginx/shopstack-tls/org-shop.key" in text
    assert f"proxy_pass http://127.0.0.1:{port};" in text


def test_render_ingress_is_deterministic_and_tracks_domains(tmp_path: Path) -> None:
    config = _config_and_lock(tmp_path)
    loaded = write_config(tmp_path)
    lock = resolve_lock(
        loaded.config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )

    ingress = render_ingress(config, lock)
    changed = render_ingress(
        config.model_copy(update={"domains": ["other.example.com"]}),
        lock,
    )

    assert ingress == render_ingress(config, lock)
    assert ingress.config_path == f"/etc/nginx/conf.d/{host_config_filename('org', 'shop')}"
    assert ingress.config_digest.startswith("sha256:")
    assert ingress.config_digest != changed.config_digest


def test_write_ingress_files_stages_config_and_tls_material(tmp_path: Path) -> None:
    config = _config_and_lock(tmp_path, tls_enabled=True)
    loaded = write_config(tmp_path)
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    ingress = render_ingress(config, lock)
    state_dir = tmp_path / "state"
    tls_dir = state_dir / "org" / "shop" / "tls"
    tls_dir.mkdir(parents=True)
    (tls_dir / "cert.pem").write_text("CERT", encoding="utf-8")
    (tls_dir / "private_key.pem").write_text("KEY", encoding="utf-8")

    root = write_ingress_files(state_dir, config, ingress)

    assert (root / "conf.d" / "org-shop.conf").read_text(encoding="utf-8") == ingress.config_text
    assert (root / "tls" / "org-shop.crt").read_text(encoding="utf-8") == "CERT"
    key_path = root / "tls" / "org-shop.key"
    assert key_path.read_text(encoding="utf-8") == "KEY"
    assert key_path.stat().st_mode & 0o777 == 0o600
    assert loaded.config.organisation_id == config.organisation_id


def test_write_ingress_files_requires_certificate_when_tls_enabled(tmp_path: Path) -> None:
    config = _config_and_lock(tmp_path, tls_enabled=True)
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    ingress = render_ingress(config, lock)

    with pytest.raises(IngressError, match="no issued certificate"):
        write_ingress_files(tmp_path / "state", config, ingress)


def test_nginx_version_parsing_detection_and_validation(tmp_path: Path) -> None:
    assert parse_nginx_version_value(" 1.22.1 ") == "1.22.1"
    assert parse_nginx_version_output("nginx version: nginx/1.24.0\n") == "1.24.0"
    assert detect_installed_nginx_version(env={"SHOPSTACK_NGINX_VERSION": "1.26.2"}) == "1.26.2"

    with pytest.raises(IngressError, match="invalid installed nginx version"):
        parse_nginx_version_value("not-a-version")

    config = _config_and_lock(tmp_path)
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version="1.26.2",
    )
    validate_installed_nginx_version(lock, "1.26.2")
    with pytest.raises(IngressError, match=r"installed nginx version is '1\.22\.1'"):
        validate_installed_nginx_version(lock, "1.22.1")


def test_stage_tls_material_updates_and_removes_staged_files(tmp_path: Path) -> None:
    from shopstack.ingress import stage_tls_material

    config = _config_and_lock(tmp_path, tls_enabled=True)
    state_dir = tmp_path / "state"
    tls_dir = state_dir / "org" / "shop" / "tls"
    tls_dir.mkdir(parents=True)
    (tls_dir / "cert.pem").write_text("CERT-1", encoding="utf-8")
    (tls_dir / "private_key.pem").write_text("KEY-1", encoding="utf-8")

    assert stage_tls_material(state_dir, config) is True
    staged_cert = state_dir / "host-nginx" / "tls" / "org-shop.crt"
    staged_key = state_dir / "host-nginx" / "tls" / "org-shop.key"
    assert staged_cert.read_text(encoding="utf-8") == "CERT-1"
    assert staged_key.read_text(encoding="utf-8") == "KEY-1"

    (tls_dir / "cert.pem").write_text("CERT-2", encoding="utf-8")
    assert stage_tls_material(state_dir, config) is True
    assert staged_cert.read_text(encoding="utf-8") == "CERT-2"

    settings = config.settings.model_copy(update={"tls": TlsSettings(enabled=False)})
    disabled = config.model_copy(update={"settings": settings})
    assert stage_tls_material(state_dir, disabled) is False
    assert not staged_cert.exists()
    assert not staged_key.exists()
