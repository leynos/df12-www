"""BDD tests for the deploy configuration workflow."""

from __future__ import annotations

import typing as typ
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_bdd import given, scenarios, then, when

from df12_pages import deploy

scenarios("../features/deploy_config.feature")


@pytest.fixture(autouse=True)
def preflight_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stub the credential pre-flight so no test reaches a real issuer."""
    calls: list[str] = []
    monkeypatch.setattr(
        deploy,
        "preflight_credentials",
        lambda *args, **kwargs: calls.append("preflight"),
    )
    return calls


@pytest.fixture
def context() -> dict[str, object]:
    """Provide a shared mutable context dictionary for BDD steps."""
    return {}


def _write_config(tmp_path: Path) -> Path:
    """Write a deploy config TOML file under *tmp_path* and return its path."""
    path = tmp_path / "config.toml"
    path.write_text(
        """
[auth]
aws_access_key_id = "AKIA_CFG"
aws_secret_access_key = "SECRET_CFG"
cloudflare_api_token = "cf-token"
github_token = "gh-token"

[backend]
bucket = "df12-test"
region = "fr-par"
endpoint = "https://s3.fr-par.scw.cloud"

[site]
domain_name = "example.com"
root_domain = "example.com"
environment = "dev"
project_name = "df12-www"
cloud_provider = "scaleway"
cloudflare_zone_id = "0123456789abcdef0123456789abcdef"
cloudflare_proxied = true
scaleway_project_id = "11111111-2222-3333-4444-555555555555"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return path


@given("a deploy config file with backend and site values")
def a_deploy_config_file_with_backend_and_site_values(
    tmp_path: Path, context: dict[str, object]
) -> None:
    """Write a valid deploy config file into a temporary directory."""
    context["config_path"] = _write_config(tmp_path)


@when("I initialise the stack with the config")
def i_initialise_the_stack_with_the_config(
    monkeypatch: pytest.MonkeyPatch, context: dict[str, object]
) -> None:
    """Run init_stack with monkeypatched subprocess calls."""
    calls: list[list[str]] = []

    def fake_ensure(*args: typ.Any, **kwargs: typ.Any) -> None:  # noqa: ANN401
        """Record that the backend-bucket check was called, ignoring arguments."""
        calls.append(["ensure"])

    def fake_run(args: list[str], env: dict[str, str]) -> SimpleNamespace:
        """Record the tofu argv and capture the backend and tfvars paths it names."""
        calls.append(args)
        context["backend_path"] = Path(args[args.index("-backend-config") + 1])
        context["tfvars_path"] = Path(args[args.index("-var-file") + 1])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(deploy, "ensure_backend_bucket", fake_ensure)
    monkeypatch.setattr(deploy, "run_tofu", fake_run)

    config_path = context["config_path"]
    assert isinstance(config_path, Path)
    deploy.init_stack(deploy.CredentialSource(config_path=config_path, save=False))

    context["calls"] = calls


@then("a temporary backend file is passed to tofu init")
def a_temporary_backend_file_is_passed_to_tofu_init(context: dict[str, object]) -> None:
    """Verify the backend file path passed to tofu init is a temp file."""
    backend_path = context["backend_path"]
    assert isinstance(backend_path, Path)
    assert backend_path.name.startswith("df12-backend-")
    assert backend_path.suffix == ".tfbackend"
    assert not backend_path.exists()


@then("a temporary tfvars file is passed to tofu init")
def a_temporary_tfvars_file_is_passed_to_tofu_init(context: dict[str, object]) -> None:
    """Verify the tfvars file path passed to tofu init is a temp file."""
    tfvars_path = context["tfvars_path"]
    assert isinstance(tfvars_path, Path)
    assert tfvars_path.name.startswith("df12-vars-")
    assert tfvars_path.suffix == ".tfvars"
    assert not tfvars_path.exists()
