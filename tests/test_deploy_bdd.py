"""BDD tests for the deploy configuration workflow."""

from __future__ import annotations

import datetime as dt
import logging
import typing as typ
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_bdd import given, scenarios, then, when

from df12_pages import deploy
from df12_pages.deploy import _preflight as preflight
from df12_pages.deploy._http import HttpResponse
from tests.support.issuer_http import FakeHttp

scenarios("../features/deploy_config.feature")

_SCALEWAY_KEY_URL = f"{preflight.SCALEWAY_API}/iam/v1alpha1/api-keys/AKIA_CFG"
_CLOUDFLARE_VERIFY_URL = f"{preflight.CLOUDFLARE_API}/user/tokens/verify"
_NOW = dt.datetime(2026, 12, 2, 12, 0, tzinfo=dt.UTC)

#: Environment variables that would outrank the config file's credentials.
_CREDENTIAL_ENV = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "SCW_ACCESS_KEY",
    "SCW_SECRET_KEY",
    "CLOUDFLARE_API_TOKEN",
    "CF_API_TOKEN",
)


@pytest.fixture
def preflight_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stub the credential pre-flight for a scenario that is not about it."""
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


@pytest.fixture
def issuers(monkeypatch: pytest.MonkeyPatch) -> FakeHttp:
    """Answer the issuers' APIs from a mapping the scenario's steps fill in.

    The stack is handed this client in its credential source's check
    context, so only the HTTP client is replaced: the pre-flight itself
    runs, from the credentials in the config file to the verdicts.
    """
    for name in _CREDENTIAL_ENV:
        monkeypatch.delenv(name, raising=False)
    return FakeHttp({})


@pytest.fixture
def stack_calls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Record what reaches the backend bucket and OpenTofu, running neither."""
    monkeypatch.chdir(tmp_path)
    calls: list[str] = []
    monkeypatch.setattr(
        deploy, "ensure_backend_bucket", lambda *a, **k: calls.append("ensure")
    )
    monkeypatch.setattr(deploy, "run_tofu", lambda args, env: calls.append(args[0]))
    return calls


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


@given("Scaleway reports the key as expired")
def scaleway_reports_the_key_as_expired(issuers: FakeHttp) -> None:
    """Refuse the Scaleway key as Scaleway IAM refuses an expired one."""
    issuers.responses[_SCALEWAY_KEY_URL] = HttpResponse(401, {"reason": "expired"})


@given("Scaleway reports the key as live")
def scaleway_reports_the_key_as_live(issuers: FakeHttp) -> None:
    """Describe the Scaleway key as live, with no expiry."""
    issuers.responses[_SCALEWAY_KEY_URL] = HttpResponse(
        200, {"access_key": "AKIA_CFG", "expires_at": None}
    )


@given("Cloudflare reports the token as active")
def cloudflare_reports_the_token_as_active(issuers: FakeHttp) -> None:
    """Describe the Cloudflare token as active, with no expiry."""
    issuers.responses[_CLOUDFLARE_VERIFY_URL] = HttpResponse(
        200, {"success": True, "errors": [], "result": {"status": "active"}}
    )


@given("Cloudflare cannot be reached")
def cloudflare_cannot_be_reached(issuers: FakeHttp) -> None:
    """Fail to connect to the Cloudflare API."""
    issuers.responses[_CLOUDFLARE_VERIFY_URL] = urllib.error.URLError("refused")


def _unsaved(context: dict[str, object], http: FakeHttp) -> deploy.CredentialSource:
    """Return a credential source for the scenario's config, never written back.

    Its check context asks *http* rather than the network.
    """
    config_path = context["config_path"]
    assert isinstance(config_path, Path)
    ctx = deploy.CheckContext(http, deploy.ExpiryPolicy(now=_NOW))
    return deploy.CredentialSource(config_path=config_path, save=False, ctx=ctx)


@when("I try to initialise the stack with the config")
def i_try_to_initialise_the_stack(
    context: dict[str, object], issuers: FakeHttp, stack_calls: list[str]
) -> None:
    """Run init_stack, keeping the credential error it raises."""
    with pytest.raises(deploy.CredentialError) as excinfo:
        deploy.init_stack(_unsaved(context, issuers))
    context["error"] = excinfo.value


@when("I plan the stack with the config")
def i_plan_the_stack(
    caplog: pytest.LogCaptureFixture,
    context: dict[str, object],
    issuers: FakeHttp,
    stack_calls: list[str],
) -> None:
    """Run plan_stack in the scenario's directory, capturing the pre-flight's report.

    OpenTofu is stubbed, so the default plan file is never written.
    """
    caplog.set_level(logging.INFO, logger="df12_pages.deploy")
    deploy.plan_stack(_unsaved(context, issuers))


@then("the command stops with a credential error naming the Scaleway API key")
def the_command_stops_naming_the_scaleway_key(context: dict[str, object]) -> None:
    """Verify the error names the rejected key and the way past the check."""
    assert str(context["error"]) == (
        "credential pre-flight failed for Scaleway API key; replace the "
        "credential, or pass --no-preflight to skip the check"
    )


@then("neither the backend bucket nor tofu was touched")
def neither_the_backend_nor_tofu_was_touched(stack_calls: list[str]) -> None:
    """Verify the rejection came before any backend or OpenTofu work."""
    assert stack_calls == []


@then("the Cloudflare API token is reported as unverified")
def the_cloudflare_token_is_reported_as_unverified(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify the outage was reported as a warning, not an error."""
    reports = [(r.levelno, r.getMessage()) for r in caplog.records]
    warning = (
        "Cloudflare API token: not checked; the Cloudflare API could not be "
        "reached (<urlopen error refused>)"
    )
    assert (logging.WARNING, warning) in reports


@then("tofu plan runs")
def tofu_plan_runs(stack_calls: list[str]) -> None:
    """Verify the plan went ahead in full."""
    assert stack_calls == ["ensure", "init", "plan"]


@when("I initialise the stack with the config")
def i_initialise_the_stack_with_the_config(
    monkeypatch: pytest.MonkeyPatch,
    context: dict[str, object],
    preflight_calls: list[str],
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
