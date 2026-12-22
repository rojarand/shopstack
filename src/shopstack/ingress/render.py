"""Deterministic host nginx configuration rendering."""

from __future__ import annotations

import hashlib

from shopstack.config.models import ResolvedConfiguration
from shopstack.ingress.models import DesiredIngress
from shopstack.versioning.models import DeploymentLock

_PORT_MIN = 20000
_PORT_SPAN = 10000
ACME_WEBROOT = "/var/www/shopstack-acme"
HOST_TLS_DIR = "/etc/nginx/shopstack-tls"
HOST_CONF_DIR = "/etc/nginx/conf.d"


def project_key(organisation_id: str, project_id: str) -> str:
    """Return the filesystem-safe key identifying a project's ingress files."""
    return f"{organisation_id}-{project_id}"


def host_config_filename(organisation_id: str, project_id: str) -> str:
    """Return the managed nginx configuration filename for a project."""
    return f"shopstack-{project_key(organisation_id, project_id)}.conf"


def host_config_path(organisation_id: str, project_id: str) -> str:
    """Return the host path of a project's managed nginx configuration."""
    return f"{HOST_CONF_DIR}/{host_config_filename(organisation_id, project_id)}"


def project_upstream_port(organisation_id: str, project_id: str) -> int:
    """Return a deterministic loopback port for a project's application service."""
    digest = hashlib.sha256(f"{organisation_id}/{project_id}".encode()).digest()
    return _PORT_MIN + int.from_bytes(digest[:2], "big") % _PORT_SPAN


def _proxy_location(upstream_host: str, upstream_port: int) -> str:
    return f"""    location / {{
        proxy_pass http://{upstream_host}:{upstream_port};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
    }}"""


def render_vhost(
    organisation_id: str,
    project_id: str,
    domains: list[str],
    upstream_port: int,
    *,
    tls_enabled: bool,
) -> str:
    """Render the managed nginx server block for one project."""
    server_names = " ".join(domains)
    upstream_host = "127.0.0.1"
    key = project_key(organisation_id, project_id)
    header = "# Managed by Shopstack. Do not edit.\n"
    acme = f"""    location /.well-known/acme-challenge/ {{
        root {ACME_WEBROOT};
    }}"""

    if not tls_enabled:
        return (
            header
            + f"""server {{
    listen 80;
    listen [::]:80;
    server_name {server_names};

{acme}

{_proxy_location(upstream_host, upstream_port)}
}}
"""
        )

    return (
        header
        + f"""server {{
    listen 80;
    listen [::]:80;
    server_name {server_names};

{acme}

    location / {{
        return 301 https://$host$request_uri;
    }}
}}

server {{
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name {server_names};

    ssl_certificate {HOST_TLS_DIR}/{key}.crt;
    ssl_certificate_key {HOST_TLS_DIR}/{key}.key;

{_proxy_location(upstream_host, upstream_port)}
}}
"""
    )


def render_ingress(config: ResolvedConfiguration, lock: DeploymentLock) -> DesiredIngress:
    """Render the desired host ingress for a project."""
    port = project_upstream_port(config.organisation_id, config.project_id)
    config_text = render_vhost(
        config.organisation_id,
        config.project_id,
        list(config.domains),
        port,
        tls_enabled=config.settings.tls.enabled,
    )
    digest = f"sha256:{hashlib.sha256(config_text.encode('utf-8')).hexdigest()}"
    return DesiredIngress(
        server=lock.components.web.server,
        version=lock.components.web.version,
        domains=list(config.domains),
        upstream_host="127.0.0.1",
        upstream_port=port,
        config_path=host_config_path(config.organisation_id, config.project_id),
        config_digest=digest,
        config_text=config_text,
    )
