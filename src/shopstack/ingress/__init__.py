"""Host nginx ingress rendering, version validation and file staging."""

from shopstack.ingress.errors import IngressError
from shopstack.ingress.files import (
    HOST_NGINX_DIR,
    desired_ingress_dir,
    stage_tls_material,
    write_ingress_files,
)
from shopstack.ingress.models import DesiredIngress
from shopstack.ingress.render import (
    ACME_WEBROOT,
    HOST_CONF_DIR,
    HOST_TLS_DIR,
    host_config_filename,
    host_config_path,
    project_key,
    render_ingress,
    render_vhost,
)
from shopstack.ingress.version import (
    detect_installed_nginx_version,
    parse_nginx_version_output,
    parse_nginx_version_value,
    validate_installed_nginx_version,
)
from shopstack.ports import project_upstream_port

__all__ = [
    "ACME_WEBROOT",
    "HOST_CONF_DIR",
    "HOST_NGINX_DIR",
    "HOST_TLS_DIR",
    "DesiredIngress",
    "IngressError",
    "desired_ingress_dir",
    "detect_installed_nginx_version",
    "host_config_filename",
    "host_config_path",
    "parse_nginx_version_output",
    "parse_nginx_version_value",
    "project_key",
    "project_upstream_port",
    "render_ingress",
    "render_vhost",
    "stage_tls_material",
    "validate_installed_nginx_version",
    "write_ingress_files",
]
