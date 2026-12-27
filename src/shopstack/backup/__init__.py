"""Backup and restore subsystem."""

from shopstack.backup.destinations import destination_repository_url, repository_url
from shopstack.backup.engine import BackupEngine, ResticEngine
from shopstack.backup.errors import BackupError, RestoreError, VerifyError
from shopstack.backup.live import (
    LiveDataCollector,
    compose_exec_argv,
    database_dump_command,
)
from shopstack.backup.manifest import (
    build_manifest,
    load_manifest,
    serialize_manifest,
    write_manifest,
)
from shopstack.backup.models import (
    BackupManifest,
    DestinationType,
    RestorePlan,
    RestoreProvenance,
    SnapshotInfo,
)
from shopstack.backup.service import BackupService, RestoreService
from shopstack.backup.sftp import (
    SftpKeyMaterial,
    decode_sftp_private_key,
    materialize_sftp_private_key,
    sftp_key_material,
)

__all__ = [
    "BackupEngine",
    "BackupError",
    "BackupManifest",
    "BackupService",
    "DestinationType",
    "LiveDataCollector",
    "ResticEngine",
    "RestoreError",
    "RestorePlan",
    "RestoreProvenance",
    "RestoreService",
    "SftpKeyMaterial",
    "SnapshotInfo",
    "VerifyError",
    "build_manifest",
    "compose_exec_argv",
    "database_dump_command",
    "decode_sftp_private_key",
    "destination_repository_url",
    "load_manifest",
    "materialize_sftp_private_key",
    "repository_url",
    "serialize_manifest",
    "sftp_key_material",
    "write_manifest",
]
