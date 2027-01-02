from __future__ import annotations

import base64
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from shopstack.config import load_configuration
from shopstack.menu import MenuApp
from shopstack.versioning import resolve_lock, write_lock
from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config


def _scripted(values: list[str]) -> Callable[[str], str]:
    iterator = iter(values)

    def read(_prompt: str) -> str:
        return next(iterator)

    return read


def test_menu_exits_and_prints_parenthetical_descriptions(tmp_path: Path) -> None:
    output: list[str] = []
    app = MenuApp(
        lambda _argv: 0,
        root=tmp_path,
        input_func=_scripted(["10"]),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    rendered = "\n".join(output)
    assert "Shopstack menu" in rendered
    assert "1. Set up a new shop (" in rendered
    assert "3. Inspect or check a shop (" in rendered
    assert "10. Exit (leave the interactive menu)" in rendered
    assert "Pending host changes" not in rendered


def test_menu_inspect_overview_delegates_to_inspect_command(tmp_path: Path) -> None:
    write_config(tmp_path)
    calls: list[list[str]] = []
    output: list[str] = []
    input_values = iter(["3", "1", "10"])

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [["inspect", str(tmp_path), "--project", "shop"]]
    rendered = "\n".join(output)
    assert "Inspect org/shop" in rendered
    assert "Inspect PrestaShop fields" in rendered


def test_menu_inspect_fields_delegates_to_fields_only(tmp_path: Path) -> None:
    write_config(tmp_path)
    calls: list[list[str]] = []
    input_values = iter(["3", "3", "10"])

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=lambda _line: None,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [["inspect", str(tmp_path), "--project", "shop", "--fields-only"]]


def test_menu_deploy_flow_delegates_to_existing_commands(tmp_path: Path) -> None:
    write_config(tmp_path)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    write_lock(lock, tmp_path / "locks" / "shop.lock.json")
    calls: list[list[str]] = []
    output: list[str] = []

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    input_values = iter(
        [
            "2",  # Deploy or update a shop
            "",  # default lock path
            "",  # resolve/update lock: yes
            "",  # apply plan: yes
            "",  # exit menu so host nginx syncs: yes
        ]
    )
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    rendered = "\n".join(output)
    assert "Step 1/6: Validate project configuration" in rendered
    assert "Step 6/6: Verify the deployment" in rendered
    assert "Host nginx configuration has been staged but is not active yet." in rendered
    assert calls[0] == ["validate", str(tmp_path), "--project", "shop"]
    assert calls[1][:4] == ["resolve", str(tmp_path), "--project", "shop"]
    assert calls[2][:4] == ["build", str(tmp_path), "--project", "shop"]
    assert calls[3][:4] == ["plan", str(tmp_path), "--project", "shop"]
    assert calls[4][:4] == ["apply", str(tmp_path), "--project", "shop"]
    assert calls[5] == ["verify", str(tmp_path), "--project", "shop"]


def test_menu_tls_status_delegates_to_tls_command(tmp_path: Path) -> None:
    write_config(tmp_path)
    calls: list[list[str]] = []
    input_values = iter(["4", "3", "10"])

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=lambda _line: None,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [["tls", "status", str(tmp_path), "--project", "shop"]]


def test_menu_new_shop_wizard_creates_config_secrets_and_lock(tmp_path: Path) -> None:
    from shopstack.cli import main

    calls: list[list[str]] = []

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        if argv[0] in {"init", "validate", "resolve"}:
            return main(list(argv))
        return 0

    input_values = iter(
        [
            "1",  # Set up a new shop
            str(tmp_path),  # deployment root
            "new-shop",  # project id
            "New Shop",  # shop name
            "new.example.test",  # domains
            "org",  # organisation id
            "Example Organisation",  # organisation name
            "",  # create secrets.env: yes
            "",  # generate DATABASE_PASSWORD: yes
            "",  # generate ADMIN_PASSWORD: yes
            "",  # deploy now: yes
            "",  # apply plan: yes
            "",  # exit menu so host nginx syncs: yes
        ]
    )
    output: list[str] = []
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: (_ for _ in ()).throw(AssertionError("unexpected prompt")),
    )

    assert app.run() == 42
    assert (tmp_path / ".shopstack-state" / "wizard.json").is_file()

    project_dir = tmp_path / "projects" / "new-shop"
    assert (tmp_path / "organisation.toml").is_file()
    assert (project_dir / "project.toml").is_file()
    secrets_file = project_dir / "secrets.env"
    assert secrets_file.stat().st_mode & 0o777 == 0o600
    secrets_text = secrets_file.read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in secrets_text.splitlines() if "=" in line)
    assert len(values["DATABASE_PASSWORD"]) == 32
    assert len(values["ADMIN_PASSWORD"]) == 24
    assert "Generated DATABASE_PASSWORD" in "\n".join(output)
    assert (tmp_path / "locks" / "new-shop.lock.json").is_file()
    assert [call[0] for call in calls] == [
        "init",
        "validate",
        "resolve",
        "build",
        "plan",
        "apply",
        "verify",
    ]


def test_menu_warns_and_blocks_new_shop_in_framework_repository(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('name = "shopstack"\n', encoding="utf-8")
    (tmp_path / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "src" / "shopstack").mkdir(parents=True)
    output: list[str] = []
    calls: list[list[str]] = []
    inputs = iter(["1", "10"])

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    rendered = "\n".join(output)
    assert "looks like the Shopstack framework repository" in rendered
    assert "Cannot set up a new shop inside the Shopstack framework repository" in rendered
    assert calls == []


def test_menu_rejects_host_path_outside_workspace_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("SHOPSTACK_HOST_WORKSPACE_ROOT", str(workspace))
    output: list[str] = []
    calls: list[list[str]] = []
    inputs = iter(["1", "/home/other/shop", "10"])

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=workspace,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    rendered = "\n".join(output)
    assert "Path is outside the directory you launched Shopstack from" in rendered
    assert calls == []


def test_menu_maps_host_path_under_workspace_root(tmp_path: Path) -> None:
    from shopstack.cli import main

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    output: list[str] = []
    calls: list[list[str]] = []
    target_host_path = workspace / "new-shop"
    input_values = iter(
        [
            "1",  # Set up a new shop
            str(target_host_path),  # host path under mounted workspace
            "new-shop",  # project id
            "New Shop",  # shop name
            "new.example.test",  # domains
            "org",  # organisation id
            "Example Organisation",  # organisation name
            "n",  # do not create secrets.env
            "10",  # Exit
        ]
    )

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        if argv[0] == "init":
            return main(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=workspace,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert (target_host_path / "projects" / "new-shop" / "project.toml").is_file()
    assert calls[0][0] == "init"
    assert calls[0][1] == str(target_host_path)


def test_menu_secret_prompt_validates_admin_password_length(tmp_path: Path) -> None:
    from shopstack.config import init_project, load_configuration

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    config = load_configuration(tmp_path, project_id="shop")[0].config
    output: list[str] = []
    secrets = iter(["db-password", "short", "long-enough-password"])
    inputs = iter(["", "n", "n"])
    app = MenuApp(
        lambda _argv: 0,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: next(secrets),
    )

    assert app._ensure_secrets(config) is True
    rendered = "\n".join(output)
    assert "ADMIN_PASSWORD must be between 8 and 72 characters" in rendered
    secrets_text = (tmp_path / "projects" / "shop" / "secrets.env").read_text(encoding="utf-8")
    assert "ADMIN_PASSWORD=long-enough-password" in secrets_text


def test_menu_cleanup_requires_project_id_and_delegates_destroy(tmp_path: Path) -> None:
    write_config(tmp_path)
    calls: list[list[str]] = []
    output: list[str] = []
    inputs = iter(
        [
            "9",  # Clean up a shop deployment
            "shop",  # type project id to confirm
            "y",  # proceed with permanent cleanup
            "",  # exit menu so host nginx syncs removal
        ]
    )

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [["destroy", str(tmp_path), "--project", "shop", "--approve"]]
    rendered = "\n".join(output)
    assert "WARNING: destructive cleanup." in rendered
    assert "Host nginx route removal is staged" in rendered
    assert "stops backup/TLS timers that are no longer needed" in rendered


def test_menu_cleanup_ignores_missing_secrets(tmp_path: Path) -> None:
    write_config(tmp_path)
    project_toml = tmp_path / "projects" / "shop" / "project.toml"
    project_toml.write_text(
        project_toml.read_text(encoding="utf-8")
        + '\n[[secrets]]\nname = "DATABASE_PASSWORD"\npurpose = "Database password"\n'
        + '\n[[secrets]]\nname = "RESTIC_PASSWORD"\npurpose = "Backup password"\n',
        encoding="utf-8",
    )
    secrets_file = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_file.write_text("DATABASE_PASSWORD=value\n", encoding="utf-8")
    secrets_file.chmod(0o600)
    calls: list[list[str]] = []
    output: list[str] = []
    inputs = iter(
        [
            "9",  # Clean up a shop deployment
            "shop",  # type project id to confirm
            "y",  # proceed with permanent cleanup
            "",  # exit menu so host nginx syncs removal
        ]
    )

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [["destroy", str(tmp_path), "--project", "shop", "--approve"]]
    rendered = "\n".join(output)
    assert "missing required secret" not in rendered
    assert "WARNING: destructive cleanup." in rendered


def test_menu_cleanup_falls_back_to_deployment_files_when_config_is_broken(
    tmp_path: Path,
) -> None:
    write_config(tmp_path)
    (tmp_path / "projects" / "shop" / "project.toml").write_text(
        "this is not valid toml",
        encoding="utf-8",
    )
    calls: list[list[str]] = []
    output: list[str] = []
    inputs = iter(
        [
            "9",  # Clean up a shop deployment
            "shop",  # type project id to confirm
            "y",  # proceed with permanent cleanup
            "",  # exit menu so host nginx syncs removal
        ]
    )

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [["destroy", str(tmp_path), "--project", "shop", "--approve"]]
    rendered = "\n".join(output)
    assert "Using project org/shop discovered from deployment files." in rendered
    assert "WARNING: destructive cleanup." in rendered


def test_menu_resumes_guided_setup_after_host_sync(tmp_path: Path) -> None:
    from shopstack.config import configure_backup, enable_tls, init_project

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    enable_tls(tmp_path, "shop", email="ops@example.test")
    configure_backup(
        tmp_path,
        "shop",
        destination_name="remote",
        destination_type="sftp",
        remote=None,
        user="backup",
        host="backup.example.test",
        path="/srv/backups/shop",
        schedule="0 2 * * *",
        timezone="UTC",
        required_secrets=["RESTIC_PASSWORD", "BACKUP_SFTP_PRIVATE_KEY"],
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text(
        "DATABASE_PASSWORD=db-password\n"
        "ADMIN_PASSWORD=admin-password\n"
        "RESTIC_PASSWORD=restic-password\n"
        "BACKUP_SFTP_PRIVATE_KEY=key-value\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)
    wizard_dir = tmp_path / ".shopstack-state"
    wizard_dir.mkdir(parents=True)
    tls_dir = wizard_dir / "org" / "shop" / "tls"
    tls_dir.mkdir(parents=True)
    (tls_dir / "cert.pem").write_text("certificate\n", encoding="utf-8")
    (tls_dir / "private_key.pem").write_text("key\n", encoding="utf-8")
    (wizard_dir / "wizard.json").write_text(
        '{"stage": "after_apply", "organisation_id": "org", "project_id": "shop"}\n',
        encoding="utf-8",
    )
    output: list[str] = []
    inputs = iter([""])  # exit after guided summary: yes

    app = MenuApp(
        lambda _argv: 0,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    rendered = "\n".join(output)
    assert "Continuing guided setup for org/shop" in rendered
    assert "Guided setup complete for org/shop." in rendered
    assert "Admin: unavailable (no recorded deployment)" in rendered
    assert "TLS: enabled; Backup: configured" in rendered
    assert "/admin/" not in rendered
    assert not (wizard_dir / "wizard.json").exists()


def test_guided_tls_rejects_invalid_email_and_reprompts(tmp_path: Path) -> None:
    from shopstack.config import init_project

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    (tmp_path / "locks").mkdir()
    (tmp_path / "locks" / "shop.lock.json").write_text("{}\n", encoding="utf-8")
    config = load_configuration(tmp_path, project_id="shop")[0].config
    output: list[str] = []
    inputs = _scripted(["", "rojarand.ddns.net", "ops@example.test"])
    app = MenuApp(
        lambda _argv: 0,
        root=tmp_path,
        input_func=inputs,
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app._guided_enable_tls(config) is True

    rendered = "\n".join(output)
    assert "Enter a valid email address" in rendered
    updated = load_configuration(tmp_path, project_id="shop")[0].config
    assert updated.settings.tls.enabled is True
    assert updated.settings.tls.email == "ops@example.test"


def test_guided_tls_failure_rolls_back_config_and_returns_none(tmp_path: Path) -> None:
    from shopstack.config import init_project

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    (tmp_path / "locks").mkdir()
    (tmp_path / "locks" / "shop.lock.json").write_text("{}\n", encoding="utf-8")
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    original = project_path.read_text(encoding="utf-8")
    config = load_configuration(tmp_path, project_id="shop")[0].config
    calls: list[list[str]] = []

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        if list(argv[:2]) == ["tls", "issue"]:
            return 1
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=_scripted(["", "ops@example.test"]),
        output=lambda _line: None,
        secret_input=lambda _prompt: "",
    )

    assert app._guided_enable_tls(config) is None

    assert project_path.read_text(encoding="utf-8") == original
    assert load_configuration(tmp_path, project_id="shop")[0].config.settings.tls.enabled is False
    assert any(call[:2] == ["tls", "issue"] for call in calls)


def test_guided_setup_pauses_on_tls_failure_without_configuring_backups(
    tmp_path: Path,
) -> None:
    from shopstack.config import init_project

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    (tmp_path / "locks").mkdir()
    (tmp_path / "locks" / "shop.lock.json").write_text("{}\n", encoding="utf-8")
    wizard_dir = tmp_path / ".shopstack-state"
    wizard_dir.mkdir(parents=True)
    (wizard_dir / "wizard.json").write_text(
        '{"stage": "after_apply", "organisation_id": "org", "project_id": "shop"}\n',
        encoding="utf-8",
    )
    output: list[str] = []

    def runner(argv: Sequence[str]) -> int:
        if list(argv[:2]) == ["tls", "issue"]:
            return 1
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=_scripted(["", "ops@example.test", "10"]),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0

    rendered = "\n".join(output)
    assert "HTTPS setup did not complete" in rendered
    assert "Step 2/3: Configure backups" not in rendered
    assert (wizard_dir / "wizard.json").is_file()


def test_menu_explains_backup_secret_locations_and_sftp_instructions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SHOPSTACK_HOST_FRAMEWORK_ROOT", "/opt/shopstack")
    output: list[str] = []
    valid_key = base64.b64encode(
        b"-----BEGIN OPENSSH PRIVATE KEY-----\nGOOD\n-----END OPENSSH PRIVATE KEY-----\n"
    ).decode("ascii")
    secret_values = iter([valid_key])
    app = MenuApp(
        lambda _argv: 0,
        root=tmp_path,
        input_func=lambda _prompt: "",
        output=output.append,
        secret_input=lambda _prompt: next(secret_values),
    )

    app._prompt_secret_value("BACKUP_SFTP_PRIVATE_KEY", "SSH private key")
    rendered = "\n".join(output)
    assert "not a path" in rendered
    assert "single-line base64 value" in rendered
    assert "base64 -w0 ~/.ssh/shopstack_backup_ed25519" in rendered
    assert "/opt/shopstack/BACKUP.md" in rendered
    assert "SFTP SSH key" in rendered


def test_guided_backup_configuration_retries_until_sftp_repository_initializes(
    tmp_path: Path,
) -> None:
    from shopstack.config import init_project

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text(
        "DATABASE_PASSWORD=db-password\nADMIN_PASSWORD=admin-password\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    bad_key = base64.b64encode(
        b"-----BEGIN OPENSSH PRIVATE KEY-----\nBAD\n-----END OPENSSH PRIVATE KEY-----\n"
    ).decode("ascii")
    good_key = base64.b64encode(
        b"-----BEGIN OPENSSH PRIVATE KEY-----\nGOOD\n-----END OPENSSH PRIVATE KEY-----\n"
    ).decode("ascii")
    calls: list[list[str]] = []
    init_attempts = 0
    output: list[str] = []

    def runner(argv: Sequence[str]) -> int:
        nonlocal init_attempts
        calls.append(list(argv))
        if list(argv[:2]) == ["backup", "init"]:
            init_attempts += 1
            return 1 if init_attempts == 1 else 0
        return 0

    inputs = iter(
        [
            "1",  # destination type: sftp
            "",  # destination name default
            "",  # SFTP user default
            "wrong.example.test",  # SFTP host
            "",  # SFTP path default
            "",  # schedule default
            "",  # timezone default
            "",  # generate RESTIC_PASSWORD: yes
            "y",  # retry after failed repository initialization
            "",  # destination type default: sftp
            "",  # destination name default
            "",  # SFTP user default
            "backup.example.test",  # corrected SFTP host
            "",  # SFTP path default
            "",  # schedule default
            "",  # timezone default
        ]
    )
    secrets = iter([bad_key, good_key])
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: next(secrets),
    )

    updated = app._guided_configure_backup(config)

    assert updated is not None
    assert init_attempts == 2
    rendered = "\n".join(output)
    assert "Backup repository initialization failed." in rendered
    assert "Backup repository initialized for destination 'remote-sftp'." in rendered
    assert [call[:2] for call in calls] == [
        ["validate", str(tmp_path)],
        ["backup", "init"],
        ["validate", str(tmp_path)],
        ["backup", "init"],
    ]
    project_text = (tmp_path / "projects" / "shop" / "project.toml").read_text(encoding="utf-8")
    assert 'host = "backup.example.test"' in project_text
    secrets_text = (tmp_path / "projects" / "shop" / "secrets.env").read_text(encoding="utf-8")
    assert f"BACKUP_SFTP_PRIVATE_KEY={good_key}" in secrets_text
    assert bad_key not in secrets_text


def test_guided_backup_configuration_can_stop_after_failed_repository_initialization(
    tmp_path: Path,
) -> None:
    from shopstack.config import init_project

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text(
        "DATABASE_PASSWORD=db-password\nADMIN_PASSWORD=admin-password\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    key = base64.b64encode(
        b"-----BEGIN OPENSSH PRIVATE KEY-----\nFAKE\n-----END OPENSSH PRIVATE KEY-----\n"
    ).decode("ascii")
    calls: list[list[str]] = []
    output: list[str] = []

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 1 if list(argv[:2]) == ["backup", "init"] else 0

    inputs = iter(
        [
            "1",  # destination type: sftp
            "",  # destination name default
            "",  # SFTP user default
            "backup.example.test",  # SFTP host
            "",  # SFTP path default
            "",  # schedule default
            "",  # timezone default
            "",  # generate RESTIC_PASSWORD: yes
            "n",  # do not retry
        ]
    )
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: key,
    )

    updated = app._guided_configure_backup(config)

    assert updated is not None
    assert [call[:2] for call in calls] == [
        ["validate", str(tmp_path)],
        ["backup", "init"],
    ]
    rendered = "\n".join(output)
    assert "Backup configuration saved, but repository initialization failed." in rendered


def test_menu_backup_snapshots_uses_project_destination(tmp_path: Path) -> None:
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    calls: list[list[str]] = []
    input_values = iter(["5", "2", "", "10"])

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=lambda _line: None,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [
        [
            "backup",
            "snapshots",
            str(tmp_path),
            "--project",
            "shop",
            "--destination",
            "remote",
        ]
    ]


def test_menu_restore_uses_project_destination_and_lists_snapshots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from collections.abc import Iterator
    from contextlib import contextmanager

    from shopstack.backup import SnapshotInfo
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    calls: list[list[str]] = []
    output: list[str] = []
    input_values = iter(["5", "4", "1", "", "1", "restored-shop", "10"])

    class _FakeEngine:
        def snapshots(self) -> list[SnapshotInfo]:
            return [
                SnapshotInfo(
                    id="snap-1",
                    time="2026-01-01T00:00:00Z",
                    hostname="backup-host",
                )
            ]

    @contextmanager
    def fake_engine(
        _repository: str,
        _loaded: object,
        *,
        restic_bin: str = "restic",
    ) -> Iterator[_FakeEngine]:
        yield _FakeEngine()

    monkeypatch.setattr("shopstack.menu.project_backup_engine", fake_engine)

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [
        [
            "restore",
            str(tmp_path),
            "--project",
            "shop",
            "--destination",
            "remote",
            "--snapshot",
            "snap-1",
            "--target",
            str(tmp_path / "restored-shop"),
        ]
    ]
    rendered = "\n".join(output)
    assert "Available snapshots (saved backup points):" in rendered
    assert "1. snap-1  2026-01-01T00:00:00Z  backup-host" in rendered
    assert "It does NOT overwrite or change the running shop." in rendered
    assert "Restored files are in:" in rendered
    assert "The running shop was not changed." in rendered


def test_menu_restore_defaults_target_and_rejects_nonempty_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from collections.abc import Iterator
    from contextlib import contextmanager

    from shopstack.backup import SnapshotInfo
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    nonempty = tmp_path / "restore-shop-snap-1"
    nonempty.mkdir()
    (nonempty / "existing.txt").write_text("keep", encoding="utf-8")
    calls: list[list[str]] = []
    output: list[str] = []
    input_values = iter(["5", "4", "1", "", "1", "", "restore-ok", "10"])

    class _FakeEngine:
        def snapshots(self) -> list[SnapshotInfo]:
            return [SnapshotInfo(id="snap-1", time="2026-01-01T00:00:00Z")]

    @contextmanager
    def fake_engine(
        _repository: str,
        _loaded: object,
        *,
        restic_bin: str = "restic",
    ) -> Iterator[_FakeEngine]:
        yield _FakeEngine()

    monkeypatch.setattr("shopstack.menu.project_backup_engine", fake_engine)

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert str(tmp_path / "restore-ok") in calls[0]
    rendered = "\n".join(output)
    assert "That folder already exists and is not empty." in rendered


def test_menu_recover_live_shop_asks_confirmation_and_delegates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from collections.abc import Iterator
    from contextlib import contextmanager

    from shopstack.backup import SnapshotInfo
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    calls: list[list[str]] = []
    output: list[str] = []
    input_values = iter(["5", "4", "2", "", "1", "", "y", "10"])

    class _FakeEngine:
        def snapshots(self) -> list[SnapshotInfo]:
            return [
                SnapshotInfo(
                    id="snap-1",
                    time="2026-01-01T00:00:00Z",
                    hostname="backup-host",
                )
            ]

    @contextmanager
    def fake_engine(
        _repository: str,
        _loaded: object,
        *,
        restic_bin: str = "restic",
    ) -> Iterator[_FakeEngine]:
        yield _FakeEngine()

    monkeypatch.setattr("shopstack.menu.project_backup_engine", fake_engine)

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [
        [
            "restore",
            str(tmp_path),
            "--project",
            "shop",
            "--destination",
            "remote",
            "--snapshot",
            "snap-1",
            "--target",
            str(tmp_path / "restore-shop-snap-1"),
            "--apply",
            "--approve",
        ]
    ]
    rendered = "\n".join(output)
    assert "Changes made after this backup was created will be lost." in rendered
    assert "WARNING: live shop recovery is destructive." in rendered
    assert "Recovery applied to the running shop." in rendered


def test_guided_backup_configuration_supports_sftp_and_google_drive(tmp_path: Path) -> None:
    from shopstack.config import init_project

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text(
        "DATABASE_PASSWORD=db-password\nADMIN_PASSWORD=admin-password\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    key = base64.b64encode(
        b"-----BEGIN OPENSSH PRIVATE KEY-----\nGOOD\n-----END OPENSSH PRIVATE KEY-----\n"
    ).decode("ascii")
    calls: list[list[str]] = []
    output: list[str] = []

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    inputs = iter(
        [
            "3",  # both destinations
            "",  # sftp destination name default
            "",  # SFTP user default
            "backup.example.test",  # SFTP host
            "",  # SFTP path default
            "",  # Google destination name default
            "",  # rclone remote default
            "",  # Google Drive path default
            "",  # schedule default
            "",  # timezone default
            "",  # generate RESTIC_PASSWORD: yes
        ]
    )
    rclone_config = base64.b64encode(b"[gdrive]\ntype = drive\n").decode("ascii")
    secret_inputs = iter([key, rclone_config])
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: next(secret_inputs),
    )

    updated = app._guided_configure_backup(config)

    assert updated is not None
    assert [destination.name for destination in updated.settings.backup.destinations] == [
        "remote-sftp",
        "google-drive",
    ]
    assert [call[:2] for call in calls] == [
        ["validate", str(tmp_path)],
        ["backup", "init"],
        ["backup", "init"],
    ]
    assert calls[1][-2:] == ["--destination", "remote-sftp"]
    assert calls[2][-2:] == ["--destination", "google-drive"]
    rendered = "\n".join(output)
    assert "Backup repository initialized for destination 'remote-sftp'." in rendered
    assert "Backup repository initialized for destination 'google-drive'." in rendered
    secrets_text = secrets_path.read_text(encoding="utf-8")
    assert f"BACKUP_SFTP_PRIVATE_KEY={key}" in secrets_text
    assert f"GOOGLE_DRIVE_CREDENTIALS={rclone_config}" in secrets_text
    assert app._backup_timer_pending is True


def test_menu_backup_create_offers_all_configured_destinations(tmp_path: Path) -> None:
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "GOOGLE_DRIVE_CREDENTIALS"
purpose = "Google Drive rclone credentials"

[[settings.backup.destinations]]
name = "google-drive"
type = "google-drive"
remote = "gdrive"
path = "shopstack/shop"
required_secrets = ["RESTIC_PASSWORD", "GOOGLE_DRIVE_CREDENTIALS"]
""",
        encoding="utf-8",
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text(
        secrets_path.read_text(encoding="utf-8") + "GOOGLE_DRIVE_CREDENTIALS=gdrive-config\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)
    lock_path = tmp_path / "locks" / "shop.lock.json"
    lock_path.parent.mkdir(parents=True)
    lock_path.write_text("{}\n", encoding="utf-8")
    calls: list[list[str]] = []
    output: list[str] = []
    input_values = iter(["5", "1", "", "10"])

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    assert calls == [
        [
            "backup",
            "create",
            str(tmp_path),
            "--project",
            "shop",
            "--lock",
            str(lock_path),
        ]
    ]
    rendered = "\n".join(output)
    assert "All configured destinations (remote, google-drive)" in rendered


def test_menu_can_reconfigure_backup_storage_for_existing_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from shopstack.config import ResolvedConfiguration
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    output: list[str] = []
    input_values = iter(["5", "6", "10"])

    app = MenuApp(
        lambda _argv: 0,
        root=tmp_path,
        input_func=lambda _prompt: next(input_values),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    def fake_configure(_config: object) -> ResolvedConfiguration | None:
        return load_configuration(tmp_path, project_id="shop")[0].config

    monkeypatch.setattr(app, "_guided_configure_backup", fake_configure)

    assert app.run() == 0
    rendered = "\n".join(output)
    assert "Backup storage configured: remote" in rendered


def test_configure_backup_can_add_google_without_reconfiguring_sftp(tmp_path: Path) -> None:
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    rclone_config = base64.b64encode(b"[gdrive]\ntype = drive\n").decode("ascii")
    calls: list[list[str]] = []
    output: list[str] = []

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    inputs = iter(["2", "", "", "", "4"])
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: rclone_config,
    )

    updated = app._guided_configure_backup(config)

    assert updated is not None
    destinations = updated.settings.backup.destinations
    assert [destination.name for destination in destinations] == ["remote", "google-drive"]
    sftp = destinations[0]
    assert sftp.user == "backup"
    assert sftp.host == "backup.example.test"
    assert sftp.path == "/srv/backups/shop"
    assert [call[:2] for call in calls] == [
        ["validate", str(tmp_path)],
        ["backup", "init"],
    ]
    assert calls[1][-2:] == ["--destination", "google-drive"]
    rendered = "\n".join(output)
    assert "Current backup storage:" in rendered
    assert "Backup repository initialized for destination 'google-drive'." in rendered
    assert app._backup_timer_pending is False


def test_configure_google_drive_prompts_when_credentials_lack_remote(tmp_path: Path) -> None:
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    old_remote_config = base64.b64encode(b"[rojarand-gdrive]\ntype = drive\n").decode("ascii")
    new_remote_config = base64.b64encode(b"[andro-gdrive]\ntype = drive\n").decode("ascii")
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "GOOGLE_DRIVE_CREDENTIALS"
purpose = "Google Drive rclone credentials"
""",
        encoding="utf-8",
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text(
        secrets_path.read_text(encoding="utf-8")
        + f"GOOGLE_DRIVE_CREDENTIALS={old_remote_config}\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    calls: list[list[str]] = []
    output: list[str] = []
    secret_inputs = iter([old_remote_config, new_remote_config])

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    inputs = iter(
        [
            "2",
            "andro-gdrive",
            "andro-gdrive",
            "backups/project-data/shopstack-rojarand-sample",
            "4",
        ]
    )
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: next(secret_inputs),
    )

    updated = app._guided_configure_backup(config)

    assert updated is not None
    google = next(
        destination
        for destination in updated.settings.backup.destinations
        if destination.type == "google-drive"
    )
    assert google.name == "andro-gdrive"
    assert google.remote == "andro-gdrive"
    assert google.path == "backups/project-data/shopstack-rojarand-sample"
    assert [call[:1] for call in calls] == [["validate"], ["backup"]]
    assert calls[1][-2:] == ["--destination", "andro-gdrive"]
    rendered = "\n".join(output)
    assert "does not contain rclone remote 'andro-gdrive'" in rendered
    assert "configured remotes: rojarand-gdrive" in rendered
    assert f"GOOGLE_DRIVE_CREDENTIALS={new_remote_config}" in secrets_path.read_text(
        encoding="utf-8"
    )


def test_configure_backup_can_remove_one_of_two_destinations(tmp_path: Path) -> None:
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    rclone_config = base64.b64encode(b"[gdrive]\ntype = drive\n").decode("ascii")
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "GOOGLE_DRIVE_CREDENTIALS"
purpose = "Google Drive rclone credentials"

[[settings.backup.destinations]]
name = "google-drive"
type = "google-drive"
remote = "gdrive"
path = "shopstack/shop"
required_secrets = ["RESTIC_PASSWORD", "GOOGLE_DRIVE_CREDENTIALS"]
""",
        encoding="utf-8",
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text(
        secrets_path.read_text(encoding="utf-8") + f"GOOGLE_DRIVE_CREDENTIALS={rclone_config}\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    calls: list[list[str]] = []
    output: list[str] = []

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    inputs = iter(["3", "1", "", "4"])
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    updated = app._guided_configure_backup(config)

    assert updated is not None
    assert [destination.name for destination in updated.settings.backup.destinations] == [
        "google-drive"
    ]
    assert calls == [["validate", str(tmp_path), "--project", "shop"]]
    rendered = "\n".join(output)
    assert "Removed backup destination 'remote' (sftp)." in rendered
    assert "does not delete remote backup data." in rendered


def test_configure_backup_can_remove_last_destination_and_disable_scheduled_backups(
    tmp_path: Path,
) -> None:
    from tests.test_backup import _sftp_backup_config

    _sftp_backup_config(tmp_path)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    calls: list[list[str]] = []
    output: list[str] = []

    def runner(argv: Sequence[str]) -> int:
        calls.append(list(argv))
        return 0

    inputs = iter(["3", "1", "y", "4"])
    app = MenuApp(
        runner,
        root=tmp_path,
        input_func=lambda _prompt: next(inputs),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    updated = app._guided_configure_backup(config)

    assert updated is not None
    assert updated.settings.backup.enabled is False
    assert updated.settings.backup.destinations == []
    assert calls == [["validate", str(tmp_path), "--project", "shop"]]
    rendered = "\n".join(output)
    assert "No destinations remain; periodic backups are disabled." in rendered


def test_menu_shows_pending_host_changes_notice(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SHOPSTACK_HOST_BACKUP_TIMER_PENDING", "1")
    output: list[str] = []
    app = MenuApp(
        lambda _argv: 0,
        root=tmp_path,
        input_func=_scripted(["10"]),
        output=output.append,
        secret_input=lambda _prompt: "",
    )

    assert app.run() == 0
    rendered = "\n".join(output)
    assert "Pending host changes: to take effect, you will be asked for your sudo password" in (
        rendered
    )
    assert rendered.index("Pending host changes") > rendered.index(
        "10. Exit (leave the interactive menu)"
    )
