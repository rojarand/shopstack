"""Writing desired host ingress files into the host-visible state directory."""

from __future__ import annotations

import os
from pathlib import Path

from shopstack.config.models import ResolvedConfiguration
from shopstack.ingress.errors import IngressError
from shopstack.ingress.models import DesiredIngress
from shopstack.ingress.render import project_key

HOST_NGINX_DIR = "host-nginx"


def desired_ingress_dir(state_dir: Path) -> Path:
    """Return the host-visible directory holding desired nginx files."""
    return Path(state_dir) / HOST_NGINX_DIR


def _atomic_write(path: Path, content: str, *, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def stage_tls_material(
    state_dir: Path,
    config: ResolvedConfiguration,
    *,
    require_certificate: bool = True,
) -> bool:
    """Stage or remove a project's TLS material for host nginx synchronization.

    Returns True when certificates were staged.
    """
    state_dir = Path(state_dir)
    root = desired_ingress_dir(state_dir)
    key = project_key(config.organisation_id, config.project_id)
    cert_stage = root / "tls" / f"{key}.crt"
    key_stage = root / "tls" / f"{key}.key"
    cert_stage.unlink(missing_ok=True)
    key_stage.unlink(missing_ok=True)
    if not config.settings.tls.enabled:
        return False

    tls_dir = state_dir / config.organisation_id / config.project_id / "tls"
    cert_source = tls_dir / "cert.pem"
    key_source = tls_dir / "private_key.pem"
    if not cert_source.is_file() or not key_source.is_file():
        if require_certificate:
            raise IngressError(
                "TLS is enabled but no issued certificate is available; "
                "run `shopstack tls issue` before applying"
            )
        return False
    _atomic_write(cert_stage, cert_source.read_text(encoding="utf-8"))
    _atomic_write(key_stage, key_source.read_text(encoding="utf-8"), mode=0o600)
    return True


def write_ingress_files(
    state_dir: Path,
    config: ResolvedConfiguration,
    ingress: DesiredIngress,
) -> Path:
    """Write desired nginx config and deployable TLS material for host sync."""
    state_dir = Path(state_dir)
    root = desired_ingress_dir(state_dir)
    key = project_key(config.organisation_id, config.project_id)
    conf_path = root / "conf.d" / f"{key}.conf"
    _atomic_write(conf_path, ingress.config_text)
    stage_tls_material(state_dir, config)
    return root
