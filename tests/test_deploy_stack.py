"""Tests of the deploy stack's order of work: resolve, vet, save, then run.

The stack is handed a :class:`~tests.support.issuer_http.FakeHttp` in its
credential source's check context, so the issuers are answered without
patching the HTTP client. OpenTofu and the backend bucket are stubbed.
"""

from __future__ import annotations

import dataclasses as dc
import datetime as dt
import typing as typ

import pytest

from df12_pages import deploy
from df12_pages.deploy import _preflight as preflight
from df12_pages.deploy._http import HttpResponse
from tests.support.issuer_http import FakeHttp

if typ.TYPE_CHECKING:
    from pathlib import Path

NOW = dt.datetime(2026, 12, 2, 12, 0, tzinfo=dt.UTC)
SCW_KEY_URL = f"{preflight.SCALEWAY_API}/iam/v1alpha1/api-keys/SCWKEY"
CF_USER_URL = f"{preflight.CLOUDFLARE_API}/user/tokens/verify"
LIVE = {
    SCW_KEY_URL: HttpResponse(200, {"access_key": "SCWKEY", "expires_at": None}),
    CF_USER_URL: HttpResponse(
        200, {"success": True, "errors": [], "result": {"status": "active"}}
    ),
}
EXPIRED = {**LIVE, SCW_KEY_URL: HttpResponse(401, {"reason": "expired"})}

#: A secret holding a line break, which no HTTP header can carry.
_BROKEN_SECRET = "line-one\nline-two"  # noqa: S105 -- a test value, not a secret
_DISK_FULL = OSError(28, "No space left on device")

#: Environment variables that would outrank the test config's credentials.
_CREDENTIAL_ENV = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "SCW_ACCESS_KEY",
    "SCW_SECRET_KEY",
    "CLOUDFLARE_API_TOKEN",
    "CF_API_TOKEN",
    "AWS_DEFAULT_REGION",
    "AWS_S3_ENDPOINT",
    "DF12_CONFIG_FILE",
)


@pytest.fixture
def config_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Write a Scaleway deploy config, isolated from the environment, and enter it."""
    for name in _CREDENTIAL_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "config.toml"
    path.write_text(
        """
[auth]
aws_access_key_id = "SCWKEY"
aws_secret_access_key = "secret"
cloudflare_api_token = "tok"

[backend]
bucket = "df12-test"
region = "fr-par"
endpoint = "https://s3.fr-par.scw.cloud"

[site]
cloud_provider = "scaleway"
""".lstrip(),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def stack_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record what reaches the backend bucket and OpenTofu, running neither."""
    calls: list[str] = []
    monkeypatch.setattr(
        deploy, "ensure_backend_bucket", lambda *a, **k: calls.append("ensure")
    )
    monkeypatch.setattr(deploy, "run_tofu", lambda args, env: calls.append(args[0]))
    return calls


def _source(
    config_path: Path, http: FakeHttp, *, save: bool = True, preflight: bool = True
) -> deploy.CredentialSource:
    """Return a source for *config_path* whose checks ask *http*."""
    ctx = deploy.CheckContext(http, deploy.ExpiryPolicy(now=NOW))
    return deploy.CredentialSource(
        config_path=config_path, save=save, preflight=preflight, ctx=ctx
    )


def test_a_rejected_key_is_never_saved(
    config_path: Path, stack_calls: list[str]
) -> None:
    """Test that the stack vets the credentials before it writes them back."""
    before = config_path.read_bytes()

    with pytest.raises(deploy.CredentialError, match="Scaleway API key"):
        deploy.init_stack(_source(config_path, FakeHttp(EXPIRED)))

    assert config_path.read_bytes() == before, "a rejected key must not be saved"
    assert stack_calls == []


def test_a_vetted_key_is_saved_before_tofu_runs(
    config_path: Path, stack_calls: list[str]
) -> None:
    """Test that credentials the issuers accept are written back, then used."""
    http = FakeHttp(LIVE)

    deploy.init_stack(_source(config_path, http))

    assert "scw_access_key" in config_path.read_text(encoding="utf-8")
    assert [url for url, _ in http.requests] == [SCW_KEY_URL, CF_USER_URL]
    assert stack_calls == ["ensure", "init"]


def test_skipping_the_check_saves_the_credentials_unvetted(
    config_path: Path, stack_calls: list[str]
) -> None:
    """Test that --no-preflight asks no issuer and still saves, as it documents."""
    http = FakeHttp({})

    deploy.init_stack(_source(config_path, http, preflight=False))

    assert http.requests == [], "no issuer may be asked"
    assert "scw_access_key" in config_path.read_text(encoding="utf-8")
    assert stack_calls == ["ensure", "init"]


def test_skipping_the_check_with_no_save_writes_nothing(
    config_path: Path, stack_calls: list[str]
) -> None:
    """Test that --no-save still holds when --no-preflight skips the check."""
    before = config_path.read_bytes()
    http = FakeHttp({})

    deploy.init_stack(_source(config_path, http, save=False, preflight=False))

    assert http.requests == [], "no issuer may be asked"
    assert config_path.read_bytes() == before, "--no-save must not be overridden"
    assert stack_calls == ["ensure", "init"]


def test_preflight_stack_is_a_query(
    monkeypatch: pytest.MonkeyPatch, config_path: Path
) -> None:
    """Test that resolving a stack's credentials asks no issuer and writes nothing."""
    before = config_path.read_bytes()
    saved: list[object] = []
    monkeypatch.setattr(deploy, "save_credentials", lambda *a, **k: saved.append(a))
    http = FakeHttp(LIVE)

    deploy_config, creds = deploy.preflight_stack(
        _source(config_path, http, save=True, preflight=True)
    )

    assert creds.aws_access_key_id == "SCWKEY"
    assert deploy_config.site == {"cloud_provider": "scaleway"}
    assert http.requests == [], "the query must not ask the issuers"
    assert saved == []
    assert config_path.read_bytes() == before


def test_check_stack_credentials_asks_the_issuers_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, config_path: Path
) -> None:
    """Test that the stand-alone check uses the injected client and saves nothing."""
    before = config_path.read_bytes()
    saved: list[object] = []
    monkeypatch.setattr(deploy, "save_credentials", lambda *a, **k: saved.append(a))
    http = FakeHttp(LIVE)

    checks = deploy.check_stack_credentials(
        _source(config_path, http, save=True, preflight=False)
    )

    assert [c.outcome for c in checks] == [
        deploy.CheckOutcome.VALID,
        deploy.CheckOutcome.VALID,
    ], "the check must run even when the source says to skip it"
    assert [url for url, _ in http.requests] == [SCW_KEY_URL, CF_USER_URL]
    assert saved == []
    assert config_path.read_bytes() == before


def test_a_credential_with_a_line_break_stops_without_being_quoted(
    config_path: Path, stack_calls: list[str]
) -> None:
    """Test that a secret no header can carry is rejected unsent and unquoted.

    ``http.client`` would raise an error quoting the whole header, which
    carries the secret, so the check must refuse it before any request.
    """
    creds = deploy.CredentialSet(
        aws_access_key_id="SCWKEY",
        aws_secret_access_key=_BROKEN_SECRET,
        cloudflare_api_token="tok",
    ).with_fallbacks()
    http = FakeHttp(LIVE)
    source = dc.replace(_source(config_path, http, save=False), credentials=creds)

    with pytest.raises(deploy.CredentialError) as excinfo:
        deploy.init_stack(source)

    assert "line-one" not in str(excinfo.value)
    assert "Scaleway API key" in str(excinfo.value)
    assert SCW_KEY_URL not in [url for url, _ in http.requests]
    assert stack_calls == []


def test_a_failed_tfvars_write_still_removes_the_backend_file(
    monkeypatch: pytest.MonkeyPatch, config_path: Path, stack_calls: list[str]
) -> None:
    """Test that the backend file is cleaned up when the next file cannot be made."""
    written: list[Path] = []
    materialize = deploy._materialize_backend_file

    def record_backend(
        backend: deploy.BackendConfig, creds: deploy.CredentialSet
    ) -> Path:
        """Write the backend file as usual, remembering where."""
        path = materialize(backend, creds)
        written.append(path)
        return path

    def fail(*_args: object, **_kwargs: object) -> Path:
        """Fail as a full disk would."""
        raise _DISK_FULL

    monkeypatch.setattr(deploy, "_materialize_backend_file", record_backend)
    monkeypatch.setattr(deploy, "_materialize_tfvars", fail)

    with pytest.raises(OSError, match="No space left"):
        deploy.init_stack(_source(config_path, FakeHttp(LIVE), save=False))

    assert len(written) == 1
    assert not written[0].exists(), "the backend file must not be left behind"
    assert stack_calls == []


@pytest.mark.parametrize(
    ("endpoint", "on_scaleway"),
    [
        ("https://s3.fr-par.scw.cloud", True),
        ("s3.nl-ams.scw.cloud", True),
        ("https://scw.cloud", True),
        ("https://S3.FR-PAR.SCW.CLOUD:443/", True),
        ("https://scw.cloud.storage.example.org", False),
        ("https://example.org/scw.cloud", False),
        ("https://notscw.cloud", False),
        (None, False),
    ],
)
def test_the_backend_is_on_scaleway_only_by_its_host(
    endpoint: str | None, *, on_scaleway: bool
) -> None:
    """Test that a Scaleway key goes only to an endpoint Scaleway serves."""
    backend = deploy.BackendConfig(bucket="b", region="fr-par", endpoint=endpoint)

    assert backend.on_scaleway is on_scaleway
