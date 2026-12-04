"""Unit tests for choosing and running the deploy's credential checks."""

from __future__ import annotations

import datetime as dt
import logging
import typing as typ

import pytest

from df12_pages import deploy
from df12_pages.deploy import _preflight as preflight
from df12_pages.deploy._preflight import CheckOutcome, HttpResponse
from tests.support.issuer_http import FakeHttp
from tests.support.preflight_cases import (
    CF_USER_URL,
    SCW_KEY_URL,
    cf_active,
    describe_line,
    issuer_ctx,
    scw_record,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc


# -- orchestration ------------------------------------------------------------


def _check_credentials(
    creds: deploy.CredentialSet,
    site: cabc.Mapping[str, object],
    ctx: preflight.CheckContext,
    *,
    backend: deploy.BackendConfig | None = None,
) -> list[preflight.CredentialCheck]:
    """Run :func:`check_credentials` over a ``[site]`` table as config parses it."""
    deploy_site = preflight.DeploySite.from_mapping(site)
    return preflight.check_credentials(creds, deploy_site, ctx, backend=backend)


def _preflight_credentials(
    creds: deploy.CredentialSet,
    site: cabc.Mapping[str, object],
    ctx: preflight.CheckContext,
) -> list[preflight.CredentialCheck]:
    """Run :func:`preflight_credentials` over a ``[site]`` table as config parses it."""
    site_settings = preflight.DeploySite.from_mapping(site)
    return deploy.preflight_credentials(creds, site_settings, ctx)


def _creds() -> deploy.CredentialSet:
    """Return resolved credentials holding a Scaleway key and a Cloudflare token."""
    return deploy.CredentialSet(
        aws_access_key_id="SCWKEY",
        aws_secret_access_key="secret",
        cloudflare_api_token="tok",
    ).with_fallbacks()


def test_check_credentials_skips_scaleway_for_aws_sites() -> None:
    """Test that the Scaleway key is checked only for Scaleway deploys."""
    http = FakeHttp({CF_USER_URL: cf_active()})

    checks = _check_credentials(_creds(), {"cloud_provider": "aws"}, issuer_ctx(http))

    assert [c.credential for c in checks] == [preflight.CLOUDFLARE_LABEL]


def test_check_credentials_prefers_site_scaleway_key() -> None:
    """Test that the provider key checked is the one the tfvars will carry."""
    site_key_url = f"{preflight.SCALEWAY_API}/iam/v1alpha1/api-keys/SITEKEY"
    http = FakeHttp({site_key_url: scw_record(), CF_USER_URL: cf_active()})
    site = {
        "cloud_provider": "scaleway",
        "scaleway_access_key": "SITEKEY",
        "scaleway_secret_key": "site-secret",
    }

    checks = _check_credentials(_creds(), site, issuer_ctx(http))

    assert [c.credential for c in checks] == [
        preflight.SCALEWAY_LABEL,
        preflight.CLOUDFLARE_LABEL,
    ]
    assert http.requests[0] == (site_key_url, {"X-Auth-Token": "site-secret"}), (
        "the resolved key, which OpenTofu never sees, must not be checked"
    )


def _scaleway_backend() -> deploy.BackendConfig:
    """Return a state backend in Scaleway Object Storage."""
    return deploy.BackendConfig(
        bucket="state", region="fr-par", endpoint="https://s3.fr-par.scw.cloud"
    )


def test_check_credentials_checks_a_distinct_backend_key() -> None:
    """Test that a backend key other than the provider's is checked as well."""
    creds = deploy.CredentialSet(
        aws_access_key_id="BACKENDKEY",
        aws_secret_access_key="backend-secret",
        scw_access_key="SCWKEY",
        scw_secret_key="secret",
        cloudflare_api_token="tok",
    )
    backend_url = f"{preflight.SCALEWAY_API}/iam/v1alpha1/api-keys/BACKENDKEY"
    http = FakeHttp(
        {
            SCW_KEY_URL: scw_record(),
            backend_url: HttpResponse(401, {"reason": "expired"}),
            CF_USER_URL: cf_active(),
        }
    )

    checks = _check_credentials(
        creds,
        {"cloud_provider": "scaleway"},
        issuer_ctx(http),
        backend=_scaleway_backend(),
    )

    assert [(c.credential, c.outcome) for c in checks] == [
        (preflight.SCALEWAY_LABEL, CheckOutcome.VALID),
        (preflight.SCALEWAY_BACKEND_LABEL, CheckOutcome.REJECTED),
        (preflight.CLOUDFLARE_LABEL, CheckOutcome.VALID),
    ], "an expired backend key must be caught before the bucket check"
    assert http.requests[1] == (backend_url, {"X-Auth-Token": "backend-secret"})


def test_check_credentials_checks_a_shared_backend_key_once() -> None:
    """Test that a backend using the provider's own key costs no second check."""
    http = FakeHttp({SCW_KEY_URL: scw_record(), CF_USER_URL: cf_active()})

    checks = _check_credentials(
        _creds(),
        {"cloud_provider": "scaleway"},
        issuer_ctx(http),
        backend=_scaleway_backend(),
    )

    assert [c.credential for c in checks] == [
        preflight.SCALEWAY_LABEL,
        preflight.CLOUDFLARE_LABEL,
    ]
    assert [url for url, _ in http.requests] == [SCW_KEY_URL, CF_USER_URL]


def test_check_credentials_checks_the_backend_key_of_an_aws_site() -> None:
    """Test that Scaleway state is checked even when the site is not on Scaleway."""
    http = FakeHttp({SCW_KEY_URL: scw_record(), CF_USER_URL: cf_active()})

    checks = _check_credentials(
        _creds(),
        {"cloud_provider": "aws"},
        issuer_ctx(http),
        backend=_scaleway_backend(),
    )

    assert [c.credential for c in checks] == [
        preflight.SCALEWAY_BACKEND_LABEL,
        preflight.CLOUDFLARE_LABEL,
    ]


@pytest.mark.parametrize("provider", ["Scaleway", " scaleway ", "SCALEWAY"])
def test_check_credentials_reads_the_provider_loosely(provider: str) -> None:
    """Test that the provider's case and surrounding space do not hide the key."""
    http = FakeHttp({SCW_KEY_URL: scw_record(), CF_USER_URL: cf_active()})

    checks = _check_credentials(
        _creds(), {"cloud_provider": provider}, issuer_ctx(http)
    )

    assert [(c.credential, c.outcome) for c in checks] == [
        (preflight.SCALEWAY_LABEL, CheckOutcome.VALID),
        (preflight.CLOUDFLARE_LABEL, CheckOutcome.VALID),
    ]
    assert http.requests[0] == (SCW_KEY_URL, {"X-Auth-Token": "secret"})


@pytest.mark.parametrize(
    ("creds", "site"),
    [
        pytest.param(_creds(), {"scaleway_access_key": ""}, id="empty-site-access-key"),
        pytest.param(_creds(), {"scaleway_secret_key": ""}, id="empty-site-secret"),
        pytest.param(
            deploy.CredentialSet(scw_access_key="SCWKEY", cloudflare_api_token="tok"),
            {},
            id="resolved-pair-without-secret",
        ),
        pytest.param(
            deploy.CredentialSet(scw_secret_key="secret", cloudflare_api_token="tok"),
            {},
            id="resolved-pair-without-access-key",
        ),
    ],
)
def test_an_incomplete_provider_key_is_reported_and_not_sent(
    creds: deploy.CredentialSet, site: dict[str, str]
) -> None:
    """Test that a pair missing a half is reported as not configured, unsent."""
    http = FakeHttp({CF_USER_URL: cf_active()})

    checks = _check_credentials(
        creds, {"cloud_provider": "scaleway", **site}, issuer_ctx(http)
    )

    assert [(c.credential, c.reason) for c in checks] == [
        (preflight.SCALEWAY_LABEL, preflight.CheckReason.NOT_CONFIGURED),
        (preflight.CLOUDFLARE_LABEL, preflight.CheckReason.NO_EXPIRY),
    ]
    assert [url for url, _ in http.requests] == [CF_USER_URL], (
        "no Scaleway request may be sent with a missing half"
    )


@pytest.mark.parametrize(
    "backend_pair",
    [
        pytest.param({"aws_access_key_id": "BACKENDKEY"}, id="without-secret"),
        pytest.param({"aws_secret_access_key": "backend-secret"}, id="without-key"),
    ],
)
def test_an_incomplete_backend_key_is_reported_and_not_sent(
    backend_pair: dict[str, str],
) -> None:
    """Test that the backend pair is judged apart from a complete provider key."""
    creds = deploy.CredentialSet(
        scw_access_key="SCWKEY",
        scw_secret_key="secret",
        cloudflare_api_token="tok",
        **backend_pair,
    )
    http = FakeHttp({SCW_KEY_URL: scw_record(), CF_USER_URL: cf_active()})

    checks = _check_credentials(
        creds,
        {"cloud_provider": "scaleway"},
        issuer_ctx(http),
        backend=_scaleway_backend(),
    )

    assert [(c.credential, c.reason) for c in checks] == [
        (preflight.SCALEWAY_LABEL, preflight.CheckReason.NO_EXPIRY),
        (preflight.SCALEWAY_BACKEND_LABEL, preflight.CheckReason.NOT_CONFIGURED),
        (preflight.CLOUDFLARE_LABEL, preflight.CheckReason.NO_EXPIRY),
    ]
    assert [url for url, _ in http.requests] == [SCW_KEY_URL, CF_USER_URL]


def test_check_credentials_prefers_site_cloudflare_token() -> None:
    """Test that the token checked is the one the tfvars will carry."""
    http = FakeHttp({SCW_KEY_URL: scw_record(), CF_USER_URL: cf_active()})

    checks = _check_credentials(
        _creds(),
        {"cloud_provider": "scaleway", "cloudflare_api_token": "site-tok"},
        issuer_ctx(http),
    )

    assert [c.outcome for c in checks] == [CheckOutcome.VALID, CheckOutcome.VALID]
    assert http.requests[-1] == (CF_USER_URL, {"Authorization": "Bearer site-tok"})


@pytest.mark.parametrize(
    ("resolved", "site"),
    [(None, {}), ("tok", {"cloudflare_api_token": ""})],
    ids=["none-anywhere", "empty-in-site"],
)
def test_check_credentials_reports_missing_cloudflare_token(
    resolved: str | None, site: dict[str, str]
) -> None:
    """Test that a token the tfvars will not carry is reported as not configured.

    An empty ``[site]`` token reaches the tfvars as ``""``, outranking the
    resolved one, so the resolved token is not the one to check.
    """
    creds = deploy.CredentialSet(
        aws_access_key_id="k", aws_secret_access_key="s", cloudflare_api_token=resolved
    )
    http = FakeHttp({})

    checks = _check_credentials(creds, site, issuer_ctx(http))

    assert [describe_line(c) for c in checks] == [
        "Cloudflare API token: not configured"
    ]
    assert http.requests == [], "no token may be sent"


def test_preflight_credentials_raises_on_rejection(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a rejected credential stops the deploy and every check is logged."""
    http = FakeHttp(
        {
            SCW_KEY_URL: HttpResponse(401, {"reason": "expired"}),
            CF_USER_URL: cf_active(),
        }
    )
    caplog.set_level(logging.INFO, logger="df12_pages.deploy")

    with pytest.raises(deploy.CredentialError) as excinfo:
        _preflight_credentials(
            _creds(), {"cloud_provider": "scaleway"}, issuer_ctx(http)
        )

    assert str(excinfo.value) == (
        "credential pre-flight failed for Scaleway API key; replace the "
        "credential, or pass --no-preflight to skip the check"
    )
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (
            logging.ERROR,
            "Scaleway API key: has expired; create a new one and update config.toml",
        ),
        (logging.INFO, "Cloudflare API token: valid, with no expiry"),
    ], "every credential must be reported at a level matching its verdict"


def test_preflight_credentials_passes_warnings() -> None:
    """Test that unverified and expiring credentials do not stop the deploy."""
    http = FakeHttp(
        {SCW_KEY_URL: HttpResponse(403, {}), CF_USER_URL: ConnectionError("down")}
    )

    checks = _preflight_credentials(
        _creds(), {"cloud_provider": "scaleway"}, issuer_ctx(http)
    )

    assert [c.outcome for c in checks] == [
        CheckOutcome.UNVERIFIED,
        CheckOutcome.UNVERIFIED,
    ]


def test_preflight_credentials_warns_of_an_approaching_expiry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a key expiring within the warning window warns but passes."""
    expiring = scw_record(expires_at="2026-12-12T00:00:00Z")
    http = FakeHttp({SCW_KEY_URL: expiring, CF_USER_URL: cf_active()})
    caplog.set_level(logging.INFO, logger="df12_pages.deploy")

    checks = _preflight_credentials(
        _creds(), {"cloud_provider": "scaleway"}, issuer_ctx(http)
    )

    assert [c.outcome for c in checks] == [CheckOutcome.EXPIRING, CheckOutcome.VALID]
    assert (
        logging.WARNING,
        "Scaleway API key: expires on 2026-12-12 (in 9 days)",
    ) in [(r.levelno, r.getMessage()) for r in caplog.records], (
        "an approaching expiry must be reported as a warning"
    )


def test_live_check_context_uses_urllib_and_the_current_utc_time() -> None:
    """Test that a deploy's context asks over urllib at the time it is built."""
    before = dt.datetime.now(dt.UTC)

    ctx = preflight.live_check_context()

    after = dt.datetime.now(dt.UTC)
    assert ctx.http_get is preflight.urllib_get
    assert ctx.expiry.now.utcoffset() == dt.timedelta(0)
    assert before <= ctx.expiry.now <= after
    assert ctx.expiry.warn_within == preflight.DEFAULT_WARN_WITHIN
