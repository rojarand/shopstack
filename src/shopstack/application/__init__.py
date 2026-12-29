"""Application integrations: retrieval, verification, artifact build and health."""

from shopstack.application.build import build_artifact
from shopstack.application.errors import (
    ApplicationError,
    BuildError,
    ChecksumError,
    HealthCheckError,
    RetrievalError,
)
from shopstack.application.health import check_http_health
from shopstack.application.models import BuildProvenance, HealthResult
from shopstack.application.prestashop import (
    artifact_image_name,
    extract_distribution,
    render_artifact_dockerfile,
    render_entrypoint_script,
)
from shopstack.application.prestashop_inspection import (
    PRESTASHOP_PROBE_SCRIPT,
    PrestashopLiveFields,
    parse_prestashop_probe,
)
from shopstack.application.retrieve import (
    retrieve_archive,
    sha256_file,
    verify_sha256,
)

__all__ = [
    "PRESTASHOP_PROBE_SCRIPT",
    "ApplicationError",
    "BuildError",
    "BuildProvenance",
    "ChecksumError",
    "HealthCheckError",
    "HealthResult",
    "PrestashopLiveFields",
    "RetrievalError",
    "artifact_image_name",
    "build_artifact",
    "check_http_health",
    "extract_distribution",
    "parse_prestashop_probe",
    "render_artifact_dockerfile",
    "render_entrypoint_script",
    "retrieve_archive",
    "sha256_file",
    "verify_sha256",
]
