"""Tests of the pre-flight's live HTTP client and of whole deploy commands.

These run the real :func:`~df12_pages.deploy._preflight.urllib_get` against
:class:`~tests.support.issuer_http.FakeIssuers`, which stands in for
``urlopen``, so everything above the socket runs as it does in a deploy.
"""

from __future__ import annotations

import datetime as dt
import http.client
import socket
import sys
import typing as typ
import urllib.error

import pytest

from df12_pages import cli, deploy
from df12_pages.deploy import _preflight as preflight
from df12_pages.deploy._preflight import CheckOutcome, HttpResponse
from df12_pages.deploy._report import describe_check
from tests.support.issuer_http import FakeIssuers, json_reply

if typ.TYPE_CHECKING:
    from pathlib import Path

NOW = dt.datetime(2026, 12, 2, 12, 0, tzinfo=dt.UTC)
ZONE_ID = "0123456789abcdef0123456789abcdef"
SCW_KEY_URL = f"{preflight.SCALEWAY_API}/iam/v1alpha1/api-keys/SCWKEY"
CF_USER_URL = f"{preflight.CLOUDFLARE_API}/user/tokens/verify"
CF_ACTIVE = {"success": True, "errors": [], "result": {"status": "active"}}

# -- the urllib boundary --------------------------------------------------------


@pytest.mark.parametrize("status", [200, 401, 429, 500])
def test_urllib_get_returns_status_and_json(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    """Test that every status, refusals and failures alike, comes back unraised."""
    body = {"success": status == 200, "errors": []}  # noqa: PLR2004 -- the OK status
    FakeIssuers({CF_USER_URL: json_reply(status, body)}).install(monkeypatch)

    response = preflight.urllib_get(CF_USER_URL, {})

    assert response == HttpResponse(status, body)


@pytest.mark.parametrize("status", [200, 503])
def test_urllib_get_reads_a_non_json_body_as_none(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    """Test that a body that is not JSON, such as a proxy's HTML, decodes to None."""
    FakeIssuers({CF_USER_URL: (status, b"<html>Bad gateway</html>")}).install(
        monkeypatch
    )

    assert preflight.urllib_get(CF_USER_URL, {}) == HttpResponse(status, None)


def test_urllib_get_sends_headers_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that the credential travels in the headers, under a bounded wait."""
    issuers = FakeIssuers({SCW_KEY_URL: json_reply(200, {})}).install(monkeypatch)

    preflight.urllib_get(SCW_KEY_URL, {"X-Auth-Token": "secret"})

    assert issuers.requests == [(SCW_KEY_URL, {"X-auth-token": "secret"}, 15)], (
        "the request must carry its headers and the 15-second timeout"
    )


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.URLError("unreachable"),
        TimeoutError("timed out"),
        socket.gaierror("no such host"),
    ],
    ids=["url-error", "timeout", "dns"],
)
def test_urllib_get_propagates_an_unreachable_issuer(
    monkeypatch: pytest.MonkeyPatch, failure: OSError
) -> None:
    """Test that failing to reach the issuer surfaces as OSError."""
    FakeIssuers({CF_USER_URL: failure}).install(monkeypatch)

    with pytest.raises(OSError, match=r".") as excinfo:
        preflight.urllib_get(CF_USER_URL, {})

    assert excinfo.value is failure


@pytest.mark.parametrize(
    ("status", "where"),
    [(200, "status-line"), (200, "body"), (503, "error-body")],
)
def test_urllib_get_raises_a_malformed_reply_as_oserror(
    monkeypatch: pytest.MonkeyPatch, status: int, where: str
) -> None:
    """Test that a garbled or truncated reply is the declared transport error.

    ``http.client`` raises these as ``HTTPException``, which is not an
    ``OSError``, so without the conversion the checks' ``OSError`` handlers
    would miss them and the pre-flight would abort the command.
    """
    if where == "status-line":
        failure: http.client.HTTPException = http.client.BadStatusLine("garbled")
        issuers = FakeIssuers({CF_USER_URL: failure})
    else:
        failure = http.client.IncompleteRead(b"{", 10)
        issuers = FakeIssuers(
            {CF_USER_URL: (status, b"{}")}, read_failures={CF_USER_URL: failure}
        )
    issuers.install(monkeypatch)

    with pytest.raises(OSError, match="malformed HTTP reply") as excinfo:
        preflight.urllib_get(CF_USER_URL, {})

    assert excinfo.value.__cause__ is failure


def test_urllib_get_never_quotes_a_header_it_cannot_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that a header error, which quotes the header, is replaced unchained.

    ``http.client`` raises ``ValueError("Invalid header value b'...'")``,
    quoting the credential, so the transport raises a plain ``OSError``
    outside the handler, carrying neither a cause nor a context that could
    print the credential.
    """
    leaked = ValueError("Invalid header value b'Bearer secret-token\\n'")
    FakeIssuers({CF_USER_URL: leaked}).install(monkeypatch)

    with pytest.raises(OSError, match="header value is not valid") as excinfo:
        preflight.urllib_get(CF_USER_URL, {"Authorization": "Bearer secret-token"})

    assert "secret-token" not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None


def test_checks_run_through_urllib(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that the live client carries each issuer's verdict to the checks."""
    FakeIssuers(
        {
            SCW_KEY_URL: json_reply(401, {"reason": "expired"}),
            CF_USER_URL: json_reply(
                400, {"success": False, "errors": [{"message": "Invalid request"}]}
            ),
        }
    ).install(monkeypatch)
    policy = preflight.ExpiryPolicy(now=NOW)

    scaleway = preflight.check_scaleway_key(
        "SCWKEY", "secret", preflight.urllib_get, policy
    )
    cloudflare = preflight.check_cloudflare_token(
        "tok", None, preflight.urllib_get, policy
    )

    assert scaleway.outcome is CheckOutcome.REJECTED
    assert describe_check(cloudflare, now=NOW) == (
        "Cloudflare API token: was rejected by Cloudflare (Invalid request)"
    )


def test_checks_survive_a_malformed_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that a garbled reply leaves both credentials unverified, not crashed."""
    garbled = http.client.BadStatusLine("garbled")
    FakeIssuers({SCW_KEY_URL: garbled, CF_USER_URL: garbled}).install(monkeypatch)
    policy = preflight.ExpiryPolicy(now=NOW)

    scaleway = preflight.check_scaleway_key(
        "SCWKEY", "secret", preflight.urllib_get, policy
    )
    cloudflare = preflight.check_cloudflare_token(
        "tok", ZONE_ID, preflight.urllib_get, policy
    )

    assert scaleway.outcome is CheckOutcome.UNVERIFIED
    assert cloudflare.outcome is CheckOutcome.UNVERIFIED


# -- end to end, from the entry point to the issuers' replies -----------------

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
def deploy_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Write a Scaleway deploy config, isolate it from the environment, and enter it.

    Returns
    -------
    Path
        The config file, whose Scaleway key and Cloudflare token are the ones
        :data:`SCW_KEY_URL` and :data:`CF_USER_URL` are asked about.
    """
    for name in _CREDENTIAL_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "config.toml"
    path.write_text(
        f"""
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
cloudflare_zone_id = "{ZONE_ID}"
""".lstrip(),
        encoding="utf-8",
    )
    return path


def _record_stack_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stub the backend bucket and OpenTofu, recording what reaches them."""
    calls: list[str] = []
    monkeypatch.setattr(
        deploy, "ensure_backend_bucket", lambda *a, **k: calls.append("ensure")
    )
    monkeypatch.setattr(deploy, "run_tofu", lambda args, env: calls.append(args[0]))
    return calls


def _run_main(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int | str | None:
    """Run the console entry point with *argv* and return its exit code."""
    monkeypatch.setattr(sys, "argv", ["pages", *argv])
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    return excinfo.value.code


_REJECTED_SCALEWAY = (
    "error: credential pre-flight failed for Scaleway API key; replace the "
    "credential, or pass --no-preflight to skip the check\n"
)


@pytest.mark.parametrize("command", ["preflight", "init", "plan", "apply"])
def test_a_rejected_key_stops_the_command_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    deploy_dir: Path,
    command: str,
) -> None:
    """Test that an expired key stops each command before anything is written.

    The rejected key must not reach the config file either: the error tells
    the operator to replace it, so storing it first would undo their fix.
    """
    before = deploy_dir.read_bytes()
    FakeIssuers(
        {
            SCW_KEY_URL: json_reply(401, {"reason": "expired"}),
            CF_USER_URL: json_reply(200, CF_ACTIVE),
        }
    ).install(monkeypatch)
    calls = _record_stack_calls(monkeypatch)

    code = _run_main(monkeypatch, command, "--config-path", str(deploy_dir))

    assert code == 1
    assert capsys.readouterr().err == _REJECTED_SCALEWAY, (
        "stderr must be exactly one error line naming the rejected key"
    )
    assert calls == [], "neither the backend bucket nor tofu may run"
    assert deploy_dir.read_bytes() == before, "a rejected key must not be saved"


def test_pages_preflight_never_writes_the_config(
    monkeypatch: pytest.MonkeyPatch, deploy_dir: Path
) -> None:
    """Test that the stand-alone check reads the config and leaves it alone."""
    before = deploy_dir.read_bytes()
    FakeIssuers(
        {
            SCW_KEY_URL: json_reply(200, {"access_key": "SCWKEY", "expires_at": None}),
            CF_USER_URL: json_reply(200, CF_ACTIVE),
        }
    ).install(monkeypatch)

    code = _run_main(monkeypatch, "preflight", "--config-path", str(deploy_dir))

    assert code == 0
    assert deploy_dir.read_bytes() == before


def test_an_unverified_token_lets_apply_continue_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    deploy_dir: Path,
) -> None:
    """Test that a Cloudflare outage only warns, and the apply goes ahead."""
    FakeIssuers(
        {
            SCW_KEY_URL: json_reply(200, {"access_key": "SCWKEY", "expires_at": None}),
            CF_USER_URL: urllib.error.URLError("connection refused"),
        }
    ).install(monkeypatch)
    calls = _record_stack_calls(monkeypatch)

    code = _run_main(monkeypatch, "apply", "--config-path", str(deploy_dir))

    assert code == 0
    assert capsys.readouterr().err == ""
    assert calls == ["ensure", "init", "apply"], "the apply must run in full"
    assert "scw_access_key" in deploy_dir.read_text(encoding="utf-8"), (
        "credentials that pass the check must still be saved"
    )
