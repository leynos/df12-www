"""Tests of how the deploy commands' flags reach the deploy pipeline."""

from __future__ import annotations

import sys
import typing as typ

import pytest

from df12_pages import cli, deploy, deploy_commands

if typ.TYPE_CHECKING:
    from pathlib import Path


def _write_config(tmp_path: Path) -> Path:
    """Write a deploy config holding a backend key, and return its path."""
    path = tmp_path / "config.toml"
    path.write_text(
        """
[auth]
aws_access_key_id = "AKIA_CFG"
aws_secret_access_key = "SECRET_CFG"

[backend]
bucket = "df12-test"
region = "fr-par"
""".lstrip(),
        encoding="utf-8",
    )
    return path


def test_pages_preflight_succeeds_quietly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Test that `pages preflight` exits 0 with no error when nothing is rejected."""
    monkeypatch.setattr(deploy_commands, "check_stack_credentials", lambda *a, **k: [])
    monkeypatch.setattr(sys, "argv", ["pages", "preflight"])

    with pytest.raises(SystemExit) as excinfo:
        cli.main()

    assert excinfo.value.code == 0
    assert capsys.readouterr().err == ""


def test_pages_preflight_reports_rejection(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Test that `pages preflight` exits 1 with one error line on rejection."""

    def reject(*args: object, **kwargs: object) -> None:
        """Fail as the pre-flight does when a credential is rejected."""
        msg = "credential pre-flight failed for Cloudflare API token"
        raise deploy.CredentialError(msg)

    monkeypatch.setattr(deploy_commands, "check_stack_credentials", reject)
    monkeypatch.setattr(sys, "argv", ["pages", "preflight"])

    with pytest.raises(SystemExit) as excinfo:
        cli.main()

    assert excinfo.value.code == 1
    assert capsys.readouterr().err == (
        "error: credential pre-flight failed for Cloudflare API token\n"
    )


@pytest.mark.parametrize("command", ["init", "plan", "apply"])
@pytest.mark.parametrize("skip", [False, True], ids=["default", "no-preflight"])
def test_commands_forward_the_preflight_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str, *, skip: bool
) -> None:
    """Test that each stack command runs the pre-flight unless told not to."""
    config_path = _write_config(tmp_path)
    sources: list[deploy.CredentialSource] = []
    monkeypatch.setattr(
        deploy_commands,
        f"{command}_stack",
        lambda source, **kwargs: sources.append(source),
    )
    flags = ["--no-preflight"] if skip else []

    with pytest.raises(SystemExit) as excinfo:
        cli.app([command, "--config-path", str(config_path), *flags])

    assert excinfo.value.code == 0, f"a successful {command} must exit cleanly"
    assert [source.preflight for source in sources] == [not skip]
    assert sources[0].config_path == config_path


def test_init_passes_credential_overrides_to_resolution(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that `pages init` hands its credential flags to resolve_credentials."""
    config_path = _write_config(tmp_path)
    resolved = deploy.CredentialSet(aws_access_key_id="k", aws_secret_access_key="s")
    received: list[dict[str, object]] = []

    def fake_resolve(**kwargs: object) -> deploy.CredentialSet:
        """Record the keyword arguments and return fixed credentials."""
        received.append(kwargs)
        return resolved

    sources: list[deploy.CredentialSource] = []
    monkeypatch.setattr(deploy_commands, "resolve_credentials", fake_resolve)
    monkeypatch.setattr(deploy_commands, "init_stack", sources.append)

    with pytest.raises(SystemExit):
        cli.app(
            [
                "init",
                "--config-path",
                str(config_path),
                "--scw-access-key",
                "SCWCLI",
                "--scw-secret-key",
                "scw-cli-secret",
                "--cloudflare-api-token",
                "cf-cli",
                "--region",
                "nl-ams",
                "--no-save",
            ]
        )

    assert received == [
        {
            "config_path": config_path,
            "aws_access_key_id": None,
            "aws_secret_access_key": None,
            "scw_access_key": "SCWCLI",
            "scw_secret_key": "scw-cli-secret",
            "cloudflare_api_token": "cf-cli",
            "github_token": None,
            "region": "nl-ams",
            "s3_endpoint": None,
            "save": False,
        }
    ], "every override must reach resolution, which must never write"
    assert [(s.credentials, s.save) for s in sources] == [(resolved, False)], (
        "--no-save must reach the stack, which saves only after the pre-flight"
    )
