from __future__ import annotations

import hashlib
import subprocess
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from shopstack.application import (
    ChecksumError,
    artifact_image_name,
    build_artifact,
    check_http_health,
    extract_distribution,
    render_artifact_dockerfile,
    render_entrypoint_script,
    retrieve_archive,
    sha256_file,
    verify_sha256,
)


class _FakeResponse:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    def read(self, amount: int = -1) -> bytes:
        if self._pos >= len(self._data):
            return b""
        end = self._pos + amount if amount > 0 else len(self._data)
        chunk = self._data[self._pos : end]
        self._pos = end
        return chunk

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _FakeHttpResponse:
    status = 200

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _release_zip_bytes(tmp_path: Path) -> bytes:
    nested = tmp_path / "prestashop.zip"
    with zipfile.ZipFile(nested, "w") as archive:
        archive.writestr("index.php", "<?php // app index\n")
        archive.writestr("app/AppKernel.php", "<?php\n")
    release = tmp_path / "release.zip"
    with zipfile.ZipFile(release, "w") as archive:
        archive.writestr("index.php", "<?php // installer\n")
        archive.writestr("Install_PrestaShop.html", "<html></html>\n")
        archive.write(nested, arcname="prestashop.zip")
    return release.read_bytes()


def test_sha256_file_and_verify(tmp_path: Path) -> None:
    path = tmp_path / "x.txt"
    path.write_text("hello", encoding="utf-8")

    digest = sha256_file(path)

    assert digest == "sha256:" + hashlib.sha256(b"hello").hexdigest()
    verify_sha256(path, digest)
    with pytest.raises(ChecksumError, match="checksum mismatch"):
        verify_sha256(path, "sha256:" + "0" * 64)


def test_retrieve_archive_downloads_and_verifies(tmp_path: Path) -> None:
    data = b"fake-archive-content"
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    dest = tmp_path / "release.zip"

    result = retrieve_archive(
        "https://example.com/a.zip",
        digest,
        dest,
        urlopen=lambda url, timeout: _FakeResponse(data),
    )

    assert result == dest
    assert dest.read_bytes() == data


def test_retrieve_archive_rejects_checksum_mismatch(tmp_path: Path) -> None:
    dest = tmp_path / "release.zip"

    with pytest.raises(ChecksumError, match="checksum mismatch"):
        retrieve_archive(
            "https://example.com/a.zip",
            "sha256:" + "0" * 64,
            dest,
            urlopen=lambda url, timeout: _FakeResponse(b"data"),
        )


def test_extract_distribution_flattens_nested_app(tmp_path: Path) -> None:
    release_zip = tmp_path / "release.zip"
    release_zip.write_bytes(_release_zip_bytes(tmp_path))
    context = tmp_path / "context"

    extract_distribution(release_zip, context)

    assert (context / "index.php").read_text(encoding="utf-8") == "<?php // app index\n"
    assert (context / "app" / "AppKernel.php").exists()
    assert (context / "Install_PrestaShop.html").exists()


def test_render_artifact_dockerfile_is_deterministic() -> None:
    base = "php:8.2@sha256:" + "a" * 64

    first = render_artifact_dockerfile(base)
    second = render_artifact_dockerfile(base)

    assert first == second
    assert first.startswith(f"FROM {base}\n")
    assert "COPY . /var/www/html/" in first
    assert "a2enmod rewrite" in first
    assert "docker-php-ext-install" in first
    assert "mysqli" in first
    assert "pdo_mysql" in first
    assert "libwebp-dev" in first
    assert "--with-webp" in first
    assert "ENTRYPOINT" in first
    assert "EXPOSE 80" in first


def test_render_entrypoint_script_is_deterministic_and_complete() -> None:
    first = render_entrypoint_script()
    second = render_entrypoint_script()

    assert first == second
    assert first.startswith("#!/bin/sh\n")
    assert "install/index_cli.php" in first
    assert '--password="${PS_ADMIN_PASSWORD}"' in first
    assert 'db_password="${DB_PASSWORD}"' in first
    assert ".shopstack-installed" in first
    assert 'rm -rf "$APP_ROOT/install"' in first
    assert "chown -R www-data:www-data \\\n" in first
    assert 'chown www-data:www-data "$APP_ROOT/config"' in first
    assert 'mkdir -p "$theme_dir/assets/cache"' in first
    assert '"$APP_ROOT/config/themes"' in first
    assert '"$APP_ROOT/config/themes" 2>/dev/null || true' in first
    assert '"$APP_ROOT/modules" "$APP_ROOT/override"' in first
    assert '"$APP_ROOT/themes" "$APP_ROOT/translations" "$APP_ROOT/mails"' in first
    assert '"$APP_ROOT/config/themes"' in first
    assert 'ln -s "$APP_ROOT/var/backups" "$ADMIN_DIR_TARGET/backups"' not in first
    assert 'ln -s "$APP_ROOT/var/$admin_data_dir" "$admin_data_link"' in first
    assert 'ln -s "$APP_ROOT/var/robots.txt" "$APP_ROOT/robots.txt"' in first
    assert (
        'ln -s "$APP_ROOT/var/settings_custom.inc.php" '
        '"$APP_ROOT/config/settings_custom.inc.php"' in first
    )
    assert "PS_ADMIN_PASSWORD must be between 8 and 72 characters" in first
    assert 'ADMIN_DIR_FILE="$APP_ROOT/var/.shopstack-admin-dir"' in first
    assert "random_bytes(8)" in first
    assert 'mv "$APP_ROOT/admin" "$ADMIN_DIR_TARGET"' in first
    assert "renamed default admin directory to a secure name" in first
    assert "persisted admin directory name" in first
    assert "grep -Eq '^admin[A-Za-z0-9_-]{8,32}$'" in first
    assert "PS_SSL_ENABLED_EVERYWHERE" in first
    assert "PDO::ATTR_ERRMODE" in first
    assert 'rm -rf "$APP_ROOT/var/cache/prod"' in first
    assert "Tools::generateHtaccess()" in first
    assert 'chown www-data:www-data "$APP_ROOT/.htaccess"' in first
    assert first.index('touch "$MARKER"') < first.index("PS_SSL_ENABLED_EVERYWHERE")
    assert first.count("fix_ownership") >= 3


def test_artifact_image_name_is_deterministic() -> None:
    assert artifact_image_name("org", "shop", "8.2.0") == "shopstack-app-org-shop:8.2.0"


def test_check_http_health_ok() -> None:
    result = check_http_health(
        "http://example.com/",
        urlopen=lambda url, timeout: _FakeHttpResponse(),
    )
    assert result.ok is True
    assert result.status_code == 200


def test_check_http_health_unhealthy_status() -> None:
    response = _FakeHttpResponse()
    response.status = 500

    result = check_http_health(
        "http://example.com/",
        urlopen=lambda url, timeout: response,
    )

    assert result.ok is False
    assert result.status_code == 500


def test_check_http_health_connection_error() -> None:
    def fail(url: str, timeout: float) -> object:
        raise OSError("connection refused")

    result = check_http_health("http://example.com/", urlopen=fail)

    assert result.ok is False
    assert "connection refused" in result.detail


def test_build_artifact_records_provenance(tmp_path: Path) -> None:
    release_bytes = _release_zip_bytes(tmp_path)
    digest = "sha256:" + hashlib.sha256(release_bytes).hexdigest()
    calls: list[list[str]] = []

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        if "inspect" in argv:
            return subprocess.CompletedProcess([], 0, "sha256:" + "b" * 64, "")
        return subprocess.CompletedProcess([], 0, "", "")

    provenance = build_artifact(
        application_type="prestashop",
        organisation_id="org",
        project_id="shop",
        version="8.2.0",
        upstream_url="https://example.com/prestashop.zip",
        upstream_sha256=digest,
        base_image="php:8.2@sha256:" + "a" * 64,
        shopstack_version="0.1.0",
        build_dir=tmp_path / "build",
        built_at="2026-01-01T00:00:00+00:00",
        runner=runner,
        urlopen=lambda url, timeout: _FakeResponse(release_bytes),
    )

    assert provenance.artifact_image == "shopstack-app-org-shop:8.2.0"
    assert provenance.upstream_sha256 == digest
    assert provenance.artifact_digest == "sha256:" + "b" * 64
    assert provenance.customisation_revision is None
    build_command = calls[0]
    assert build_command[:4] == ["docker", "build", "-t", "shopstack-app-org-shop:8.2.0"]


def test_build_artifact_raises_on_docker_failure(tmp_path: Path) -> None:
    release_bytes = _release_zip_bytes(tmp_path)
    digest = "sha256:" + hashlib.sha256(release_bytes).hexdigest()

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 1, "", "build failed")

    with pytest.raises(Exception, match="docker build failed"):
        build_artifact(
            application_type="prestashop",
            organisation_id="org",
            project_id="shop",
            version="8.2.0",
            upstream_url="https://example.com/prestashop.zip",
            upstream_sha256=digest,
            base_image="php:8.2@sha256:" + "a" * 64,
            shopstack_version="0.1.0",
            build_dir=tmp_path / "build",
            runner=runner,
            urlopen=lambda url, timeout: _FakeResponse(release_bytes),
        )


def test_render_entrypoint_script_has_valid_shell_syntax(tmp_path: Path) -> None:
    script = tmp_path / "entrypoint.sh"
    script.write_text(render_entrypoint_script(), encoding="utf-8")

    result = subprocess.run(["sh", "-n", str(script)], check=False, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def test_retrieve_archive_reports_download_progress(tmp_path: Path) -> None:
    data = b"x" * 200_000
    digest = "sha256:" + hashlib.sha256(data).hexdigest()

    class _Response(_FakeResponse):
        def __init__(self, data: bytes) -> None:
            super().__init__(data)
            self.headers = {"Content-Length": str(len(data))}

    updates: list[tuple[int, int | None]] = []
    retrieve_archive(
        "https://example.com/a.zip",
        digest,
        tmp_path / "release.zip",
        urlopen=lambda url, timeout: _Response(data),
        progress=lambda downloaded, total: updates.append((downloaded, total)),
    )

    assert updates[0] == (0, len(data))
    assert updates[-1] == (len(data), len(data))
    assert all(total == len(data) for _, total in updates)


def test_build_artifact_reports_monotonic_progress(tmp_path: Path) -> None:
    release_bytes = _release_zip_bytes(tmp_path)
    digest = "sha256:" + hashlib.sha256(release_bytes).hexdigest()

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if "inspect" in argv:
            return subprocess.CompletedProcess([], 0, "sha256:" + "b" * 64, "")
        return subprocess.CompletedProcess([], 0, "", "")

    updates: list[tuple[int, str]] = []
    build_artifact(
        application_type="prestashop",
        organisation_id="org",
        project_id="shop",
        version="8.2.0",
        upstream_url="https://example.com/prestashop.zip",
        upstream_sha256=digest,
        base_image="php:8.2@sha256:" + "a" * 64,
        shopstack_version="0.1.0",
        build_dir=tmp_path / "build",
        runner=runner,
        urlopen=lambda url, timeout: _FakeResponse(release_bytes),
        progress=lambda percent, message: updates.append((percent, message)),
    )

    percents = [percent for percent, _ in updates]
    assert percents == sorted(percents)
    assert updates[0] == (0, "retrieve archive")
    assert (50, "build image") in updates
    assert updates[-1] == (98, "artifact image built")


def test_build_artifact_throttles_progress_log_events(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release_zip = tmp_path / "release.zip"
    release_zip.write_bytes(_release_zip_bytes(tmp_path))
    log_file = tmp_path / "shopstack.log"
    monkeypatch.setenv("SHOPSTACK_LOG_FILE", str(log_file))

    def fake_retrieve(
        url: str,
        sha256: str,
        dest: Path,
        *,
        urlopen: object = None,
        progress: Callable[[int, int | None], None] | None = None,
    ) -> Path:
        if progress is not None:
            for offset in range(0, 1_000_000, 1024):
                progress(offset, 2_000_000)
        dest.write_bytes(release_zip.read_bytes())
        return dest

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(argv), 0, "sha256:" + "a" * 64 + "\n", "")

    monkeypatch.setattr("shopstack.application.build.retrieve_archive", fake_retrieve)

    build_artifact(
        application_type="prestashop",
        organisation_id="org",
        project_id="shop",
        version="8.2.0",
        upstream_url="https://example.com/release.zip",
        upstream_sha256="sha256:" + "0" * 64,
        base_image="prestashop:8.2.0",
        shopstack_version="0.1.0",
        build_dir=tmp_path / "build",
        runner=runner,
    )

    import json

    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    progress_events = [entry for entry in entries if entry["event"] == "build.progress"]
    assert 0 < len(progress_events) < 100
