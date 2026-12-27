from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from shopstack.config import ConfigurationError, load_configuration, load_secret_file


def _write_secret_file(path: Path, content: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)


def _write_minimal_project(tmp_path: Path, *, secrets_toml: str = "") -> Path:
    (tmp_path / "projects" / "shop").mkdir(parents=True)
    (tmp_path / "organisation.toml").write_text(
        'schema_version = 1\nid = "org"\nname = "Example Organisation"\n',
        encoding="utf-8",
    )
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        f"""
schema_version = 1
id = "shop"
name = "Example Shop"
organisation = "org"
domains = ["shop.example.com"]

{secrets_toml}
""".lstrip(),
        encoding="utf-8",
    )
    return tmp_path / "projects" / "shop"


def test_valid_secret_file_loads_without_exposing_values(tmp_path: Path) -> None:
    path = tmp_path / "secrets.env"
    secret_value = "super-secret-value-123"
    _write_secret_file(
        path,
        f"# comment\nDATABASE_PASSWORD={secret_value}\nQUOTED='another-secret'\n",
    )

    secret_file = load_secret_file(path, ["DATABASE_PASSWORD", "QUOTED"])

    assert secret_file.names == ("DATABASE_PASSWORD", "QUOTED")
    assert secret_file.get("DATABASE_PASSWORD") == secret_value
    assert secret_value not in repr(secret_file)
    assert secret_value not in str(secret_file)


def test_secret_file_with_group_or_other_permissions_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "secrets.env"
    secret_value = "super-secret-value-123"
    _write_secret_file(path, f"DATABASE_PASSWORD={secret_value}\n", mode=0o644)

    with pytest.raises(ConfigurationError) as exc_info:
        load_secret_file(path, ["DATABASE_PASSWORD"])

    message = str(exc_info.value)
    assert "permissions 0644 are too open" in message
    assert secret_value not in message


def test_missing_extra_empty_and_malformed_secrets_do_not_echo_values(
    tmp_path: Path,
) -> None:
    path = tmp_path / "secrets.env"
    secret_value = "do-not-print-this-secret"
    _write_secret_file(
        path,
        f"""
        DATABASE_PASSWORD={secret_value}
        EMPTY_SECRET=
        EXTRA_SECRET={secret_value}
        THIS LINE HAS {secret_value} WITHOUT EQUALS
        """,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_secret_file(path, ["DATABASE_PASSWORD", "EMPTY_SECRET", "MISSING_SECRET"])

    message = str(exc_info.value)
    assert "EXTRA_SECRET" in message
    assert "MISSING_SECRET" in message
    assert "EMPTY_SECRET" in message
    assert "line 5: expected KEY=VALUE" in message
    assert secret_value not in message


def test_duplicate_secret_names_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "secrets.env"
    _write_secret_file(path, "DATABASE_PASSWORD=first\nDATABASE_PASSWORD=second\n")

    with pytest.raises(ConfigurationError) as exc_info:
        load_secret_file(path, ["DATABASE_PASSWORD"])

    message = str(exc_info.value)
    assert "duplicate secret name 'DATABASE_PASSWORD'" in message
    assert "first" not in message
    assert "second" not in message


def test_existing_secret_file_is_validated_during_configuration_load(tmp_path: Path) -> None:
    project_dir = _write_minimal_project(
        tmp_path,
        secrets_toml="""
[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"
""",
    )
    secret_value = "hidden-database-password"
    _write_secret_file(
        project_dir / "secrets.env",
        f"DATABASE_PASSWORD={secret_value}\n",
        mode=0o600,
    )

    loaded = load_configuration(tmp_path)

    assert loaded[0].secret_file is not None
    assert loaded[0].secret_file.get("DATABASE_PASSWORD") == secret_value
    assert secret_value not in repr(loaded[0])


def test_insecure_existing_secret_file_fails_configuration_load(tmp_path: Path) -> None:
    project_dir = _write_minimal_project(
        tmp_path,
        secrets_toml="""
[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"
""",
    )
    secret_value = "hidden-database-password"
    _write_secret_file(
        project_dir / "secrets.env",
        f"DATABASE_PASSWORD={secret_value}\n",
        mode=0o640,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "permissions 0640 are too open" in message
    assert secret_value not in message


def test_load_secrets_false_skips_secret_file_validation(tmp_path: Path) -> None:
    project_dir = _write_minimal_project(
        tmp_path,
        secrets_toml="""
[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"
""",
    )
    _write_secret_file(
        project_dir / "secrets.env",
        "DATABASE_PASSWORD=value\n",
        mode=0o640,
    )

    loaded = load_configuration(tmp_path, require_secrets=True, load_secrets=False)

    assert loaded[0].secret_file is None


def test_require_secrets_rejects_missing_secret_values(tmp_path: Path) -> None:
    _write_minimal_project(
        tmp_path,
        secrets_toml="""
[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"
""",
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path, require_secrets=True)

    message = str(exc_info.value)
    assert "missing required secret 'DATABASE_PASSWORD'" in message


def test_environment_variables_supply_secrets_without_a_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_minimal_project(
        tmp_path,
        secrets_toml="""
[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"
""",
    )
    secret_value = "from-environment"
    monkeypatch.setenv("DATABASE_PASSWORD", secret_value)

    loaded = load_configuration(tmp_path, require_secrets=True)

    assert loaded[0].secret_file is not None
    assert loaded[0].secret_file.get("DATABASE_PASSWORD") == secret_value
    assert secret_value not in repr(loaded[0])


def test_environment_variables_fill_missing_file_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir = _write_minimal_project(
        tmp_path,
        secrets_toml="""
[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"

[[secrets]]
name = "API_TOKEN"
purpose = "External API token"
""",
    )
    _write_secret_file(
        project_dir / "secrets.env",
        "DATABASE_PASSWORD=from-file\n",
        mode=0o600,
    )
    monkeypatch.setenv("API_TOKEN", "from-env")

    loaded = load_configuration(tmp_path, require_secrets=True)

    assert loaded[0].secret_file is not None
    assert loaded[0].secret_file.get("DATABASE_PASSWORD") == "from-file"
    assert loaded[0].secret_file.get("API_TOKEN") == "from-env"


def test_secret_file_permission_check_uses_actual_mode(tmp_path: Path) -> None:
    path = tmp_path / "secrets.env"
    _write_secret_file(path, "DATABASE_PASSWORD=value\n")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_generate_secret_value_is_safe_and_deterministic_length() -> None:
    from shopstack.config import generate_secret_value

    first = generate_secret_value(32)
    second = generate_secret_value(32)

    assert len(first) == 32
    assert len(second) == 32
    assert first != second
    assert first.isalnum()
    assert second.isalnum()


def test_secret_purpose_explains_sftp_private_key() -> None:
    from shopstack.config import secret_purpose

    description = secret_purpose("BACKUP_SFTP_PRIVATE_KEY")
    assert "SSH private key" in description
    assert "not the Restic repository encryption password" in description
