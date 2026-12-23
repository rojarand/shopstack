"""Record deployment state from an applied stack and lock."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from shopstack.infrastructure import DesiredStack, compose_document
from shopstack.state.models import DeploymentState, RecordedIngress, RecordedService
from shopstack.versioning import DeploymentLock, serialize_lock


def lock_sha256(lock: DeploymentLock) -> str:
    """Return the deterministic SHA-256 of a serialized deployment lock."""
    return f"sha256:{hashlib.sha256(serialize_lock(lock).encode('utf-8')).hexdigest()}"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def record_deployment_state(
    stack: DesiredStack,
    lock: DeploymentLock,
    *,
    config_revision: str,
    applied_at: str | None = None,
) -> DeploymentState:
    """Build a deployment state record for an applied stack."""
    services = {
        name: RecordedService(
            name=name,
            image=service.image,
            config_digest=service.config_digest(),
            stateful=service.stateful,
            volumes=list(service.volumes),
        )
        for name, service in sorted(stack.services.items())
    }
    document = compose_document(stack)
    # Docker Compose prefixes named volumes with the compose project name, so the
    # recorded resource identifiers must match the names it actually creates.
    volumes = [f"{stack.compose_project_name}_{key}" for key in sorted(document.get("volumes", {}))]
    networks = sorted(document.get("networks", {}))
    ingress = None
    if stack.ingress is not None:
        ingress = RecordedIngress(
            server=stack.ingress.server,
            version=stack.ingress.version,
            domains=list(stack.ingress.domains),
            upstream_host=stack.ingress.upstream_host,
            upstream_port=stack.ingress.upstream_port,
            config_path=stack.ingress.config_path,
            config_digest=stack.ingress.config_digest,
        )

    return DeploymentState(
        schema_version=1,
        project=stack.project,
        compose_project_name=stack.compose_project_name,
        platform=stack.platform,
        shopstack_version=stack.shopstack_version,
        config_revision=config_revision,
        lock_sha256=lock_sha256(lock),
        applied_at=applied_at if applied_at is not None else _now_iso(),
        services=services,
        ingress=ingress,
        volumes=volumes,
        networks=networks,
    )
