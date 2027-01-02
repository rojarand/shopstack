"""Backup and restore subsystem."""

from shopstack.backup.destinations import destination_repository_url, repository_url
from shopstack.backup.engine import BackupEngine, ResticEngine
from shopstack.backup.errors import BackupError, RestoreError, VerifyError
from shopstack.backup.live import (
    LiveDataCollector,
    archive_filename,
    compose_exec_argv,
    database_dump_command,
    database_restore_command,
)
from shopstack.backup.models import (
    DestinationType,
    RecoveryPlan,
    RestorePlan,
    RestoreProvenance,
    SnapshotInfo,
    VolumeRestoreItem,
)
from shopstack.backup.rclone import (
    decode_rclone_config,
    rclone_config_material,
    rclone_config_remotes,
)
from shopstack.backup.recovery import (
    LiveRecoveryService,
    build_recovery_plan,
)
from shopstack.backup.service import BackupService, RestoreService
from shopstack.backup.session import (
    project_backup_engine,
    restic_password,
    secret_value,
)
from shopstack.backup.sftp import (
    SftpKeyMaterial,
    decode_sftp_private_key,
    materialize_sftp_private_key,
    sftp_key_material,
)

__all__ = [
    "BackupEngine",
    "BackupError",
    "BackupService",
    "DestinationType",
    "LiveDataCollector",
    "LiveRecoveryService",
    "RecoveryPlan",
    "ResticEngine",
    "RestoreError",
    "RestorePlan",
    "RestoreProvenance",
    "RestoreService",
    "SftpKeyMaterial",
    "SnapshotInfo",
    "VerifyError",
    "VolumeRestoreItem",
    "archive_filename",
    "build_recovery_plan",
    "compose_exec_argv",
    "database_dump_command",
    "database_restore_command",
    "decode_rclone_config",
    "decode_sftp_private_key",
    "destination_repository_url",
    "materialize_sftp_private_key",
    "project_backup_engine",
    "rclone_config_material",
    "rclone_config_remotes",
    "repository_url",
    "restic_password",
    "secret_value",
    "sftp_key_material",
]
