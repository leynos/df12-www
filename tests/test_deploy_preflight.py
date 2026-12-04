"""Unit tests for the deploy credential pre-flight checks."""

from __future__ import annotations

import datetime as dt
import logging
import typing as typ

import pytest
from hypothesis import given
from hypothesis import strategies as st

from df12_pages import deploy
from df12_pages.deploy import _preflight as preflight
from df12_pages.deploy._preflight import CheckOutcome, HttpResponse
from df12_pages.deploy._report import describe_check, rejection_message
from tests.support.issuer_http import FakeHttp

if typ.TYPE_CHECKING:
    import collections.abc as cabc

NOW = dt.datetime(2026, 12, 2, 12, 0, tzinfo=dt.UTC)
ZONE_ID = "0123456789abcdef0123456789abcdef"
ACCOUNT_ID = "fedcba9876543210fedcba9876543210"
SCW_KEY_URL = f"{preflight.SCALEWAY_API}/iam/v1alpha1/api-keys/SCWKEY"
CF_USER_URL = f"{preflight.CLOUDFLARE_API}/user/tokens/verify"
CF_ZONE_URL = f"{preflight.CLOUDFLARE_API}/zones/{ZONE_ID}"
CF_ACCOUNT_URL = f"{preflight.CLOUDFLARE_API}/accounts/{ACCOUNT_ID}/tokens/verify"
CF_INVALID = HttpResponse(
    401, {"success": False, "errors": [{"code": 1000, "message": "Invalid API Token"}]}
)


POLICY = preflight.ExpiryPolicy(now=NOW)


def _ctx(http: FakeHttp) -> preflight.CheckContext:
    """Return a check context that serves *http* and reads the fixed clock."""
    return preflight.CheckContext(http, POLICY)


def _describe(check: preflight.CredentialCheck) -> str:
    """Return the operator's one-line report for *check*, as of :data:`NOW`."""
    return describe_check(check, now=NOW)


def _detail(check: preflight.CredentialCheck) -> str:
    """Return what the report says after the credential's name."""
    return _describe(check).split(": ", 1)[1]


def _scw_record(access_key: str = "SCWKEY", **fields: object) -> HttpResponse:
    """Build Scaleway IAM's record for an API key, with no expiry unless given."""
    return HttpResponse(200, {"access_key": access_key, "expires_at": None, **fields})


def _cf_active(expires_on: str | None = None) -> HttpResponse:
    """Build a successful Cloudflare token-verify envelope."""
    result: dict[str, typ.Any] = {"id": "tok", "status": "active"}
    if expires_on is not None:
        result["expires_on"] = expires_on
    return HttpResponse(200, {"success": True, "errors": [], "result": result})


def _check_scaleway(response: HttpResponse | OSError) -> preflight.CredentialCheck:
    """Run the Scaleway check against a single canned response."""
    http = FakeHttp({SCW_KEY_URL: response})
    return preflight.check_scaleway_key("SCWKEY", "secret", http, POLICY)


# -- expiry classification ----------------------------------------------------


@pytest.mark.parametrize(
    ("expires_at", "outcome", "detail"),
    [
        (None, CheckOutcome.VALID, "valid, with no expiry"),
        (NOW + dt.timedelta(days=90), CheckOutcome.VALID, "valid until 2027-03-02"),
        (
            NOW + dt.timedelta(days=1),
            CheckOutcome.EXPIRING,
            "expires on 2026-12-03 (in 1 day)",
        ),
        (
            NOW + dt.timedelta(hours=2),
            CheckOutcome.EXPIRING,
            "expires on 2026-12-02 (in under a day)",
        ),
        (
            NOW - dt.timedelta(days=1),
            CheckOutcome.REJECTED,
            "expired on 2026-12-01; create a new one and update config.toml",
        ),
    ],
)
def test_classify_expiry_reports(
    expires_at: dt.datetime | None, outcome: CheckOutcome, detail: str
) -> None:
    """Test that an expiry is judged and described for the operator."""
    check = preflight.classify_expiry("key", "Issuer", expires_at, POLICY)

    assert check.outcome is outcome, "the expiry must be judged correctly"
    assert _detail(check) == detail, "the report must state the expiry date"


@given(
    offset=st.timedeltas(
        min_value=-dt.timedelta(days=3650), max_value=dt.timedelta(days=3650)
    )
)
def test_classify_expiry_partitions_time(offset: dt.timedelta) -> None:
    """Test that past, near, and far expiries fall in exactly one outcome."""
    window = preflight.DEFAULT_WARN_WITHIN
    check = preflight.classify_expiry("key", "Issuer", NOW + offset, POLICY)

    if offset <= dt.timedelta(0):
        expected = CheckOutcome.REJECTED
    elif offset <= window:
        expected = CheckOutcome.EXPIRING
    else:
        expected = CheckOutcome.VALID
    assert check.outcome is expected, "outcome must follow the expiry's distance"


_REPLACE = "create a new one and update config.toml"

#: The operator's line for each reason, for a check expiring in three days
#: whose note is ``"note"``.
_WORDING = {
    preflight.CheckReason.NO_EXPIRY: "valid, with no expiry",
    preflight.CheckReason.VALID_UNTIL: "valid until 2026-12-05",
    preflight.CheckReason.EXPIRES_SOON: "expires on 2026-12-05 (in 3 days)",
    preflight.CheckReason.EXPIRED: f"expired on 2026-12-05; {_REPLACE}",
    preflight.CheckReason.REFUSED: "was rejected by Issuer (note)",
    preflight.CheckReason.INACTIVE: f"is note; {_REPLACE}",
    preflight.CheckReason.UNREADABLE_EXPIRY: (
        "accepted, but its expiry date note could not be read"
    ),
    preflight.CheckReason.NO_STATUS: (
        "accepted, but not checked; Issuer did not report its status"
    ),
    preflight.CheckReason.MALFORMED_RECORD: (
        "accepted, but not checked; Issuer did not return the key's record"
    ),
    preflight.CheckReason.METADATA_FORBIDDEN: (
        "accepted, but expiry not checked; the credential may not read its own metadata"
    ),
    preflight.CheckReason.VERIFICATION_REFUSED: (
        "accepted, but expiry not checked; Issuer would not verify it (note)"
    ),
    preflight.CheckReason.NO_ACCOUNT: (
        "accepted, but expiry not checked; the zone names no account"
    ),
    preflight.CheckReason.ISSUER_FAILED: "not checked; Issuer answered note",
    preflight.CheckReason.UNREACHABLE: (
        "not checked; the Issuer API could not be reached (note)"
    ),
    preflight.CheckReason.NOT_CONFIGURED: "not configured",
    preflight.CheckReason.UNSENDABLE: (
        "cannot be sent to Issuer; it holds a line break or another character "
        "a request header cannot carry, so correct it in config.toml or "
        "wherever it is set"
    ),
}


def test_the_wording_table_covers_every_reason() -> None:
    """Test that no reason is left out of the expected wording."""
    assert set(_WORDING) == set(preflight.CheckReason)


@pytest.mark.parametrize("reason", list(preflight.CheckReason))
def test_every_reason_has_operator_wording(reason: preflight.CheckReason) -> None:
    """Test the exact line the report gives for every reason a check can give."""
    check = preflight.CredentialCheck(
        "Test credential", "Issuer", reason, "note", NOW + dt.timedelta(days=3)
    )

    assert _describe(check) == f"Test credential: {_WORDING[reason]}"


def test_rejection_message_is_none_without_a_rejection() -> None:
    """Test that checks that only pass or warn produce no error."""
    checks = [
        preflight.CredentialCheck("A", "Issuer", preflight.CheckReason.NO_EXPIRY),
        preflight.CredentialCheck(
            "B", "Issuer", preflight.CheckReason.UNREACHABLE, "down"
        ),
    ]

    assert rejection_message(checks) is None


def test_rejection_message_names_every_rejected_credential() -> None:
    """Test the exact error, naming only the rejected credentials in order."""
    checks = [
        preflight.CredentialCheck(
            "Scaleway API key", "Scaleway", preflight.CheckReason.EXPIRED
        ),
        preflight.CredentialCheck("Other", "Issuer", preflight.CheckReason.NO_EXPIRY),
        preflight.CredentialCheck(
            "Cloudflare API token", "Cloudflare", preflight.CheckReason.INACTIVE
        ),
    ]

    assert rejection_message(checks) == (
        "credential pre-flight failed for Scaleway API key, Cloudflare API token; "
        "replace the credential, or pass --no-preflight to skip the check"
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


# -- Scaleway -----------------------------------------------------------------


def test_scaleway_key_reads_expiry_and_sends_secret() -> None:
    """Test that a readable key reports its expiry, authenticated by its secret."""
    http = FakeHttp({SCW_KEY_URL: _scw_record(expires_at="2026-12-20T00:00:00Z")})

    check = preflight.check_scaleway_key("SCWKEY", "secret", http, POLICY)

    assert check.outcome is CheckOutcome.EXPIRING, "an expiry in 17 days must warn"
    assert check.expires_at == dt.datetime(2026, 12, 20, tzinfo=dt.UTC)
    assert http.requests == [(SCW_KEY_URL, {"X-Auth-Token": "secret"})], (
        "the key must authenticate the request for its own metadata"
    )


@pytest.mark.parametrize(
    ("response", "outcome", "detail"),
    [
        (
            HttpResponse(
                401,
                {
                    "message": "authentication is denied",
                    "method": "api_key",
                    "reason": "expired",
                    "type": "denied_authentication",
                },
            ),
            CheckOutcome.REJECTED,
            "has expired; create a new one and update config.toml",
        ),
        (
            HttpResponse(401, {"reason": "invalid_argument"}),
            CheckOutcome.REJECTED,
            "was rejected by Scaleway (invalid_argument)",
        ),
        (
            HttpResponse(403, {"type": "permission_denied"}),
            CheckOutcome.UNVERIFIED,
            (
                "accepted, but expiry not checked; the key may not read IAM "
                "(grant it IAMReadOnly to check)"
            ),
        ),
        (
            HttpResponse(503, None),
            CheckOutcome.UNVERIFIED,
            "not checked; Scaleway answered HTTP 503",
        ),
        (
            _scw_record(expires_at="soon"),
            CheckOutcome.UNVERIFIED,
            "accepted, but its expiry date 'soon' could not be read",
        ),
        (
            TimeoutError("timed out"),
            CheckOutcome.UNVERIFIED,
            "not checked; the Scaleway API could not be reached (timed out)",
        ),
        (
            HttpResponse(200, None),
            CheckOutcome.UNVERIFIED,
            "accepted, but not checked; Scaleway did not return the key's record",
        ),
        (
            HttpResponse(200, {}),
            CheckOutcome.UNVERIFIED,
            "accepted, but not checked; Scaleway did not return the key's record",
        ),
        (
            _scw_record("SCWOTHER"),
            CheckOutcome.UNVERIFIED,
            "accepted, but not checked; Scaleway did not return the key's record",
        ),
        (_scw_record(), CheckOutcome.VALID, "valid, with no expiry"),
        (
            _scw_record(expires_at=""),
            CheckOutcome.UNVERIFIED,
            "accepted, but its expiry date '' could not be read",
        ),
    ],
    ids=[
        "expired",
        "refused",
        "no-iam-read",
        "server-error",
        "unreadable-expiry",
        "unreachable",
        "non-json-record",
        "empty-record",
        "another-keys-record",
        "record-without-expiry",
        "empty-expiry",
    ],
)
def test_scaleway_key_outcomes(
    response: HttpResponse | OSError, outcome: CheckOutcome, detail: str
) -> None:
    """Test that each Scaleway answer maps to the right verdict.

    A ``200`` proves only that the key authenticated. The key's own record
    says it is valid; a proxy's HTML page or another key's record does not.
    """
    check = _check_scaleway(response)

    assert check.outcome is outcome, "the verdict must follow Scaleway's answer"
    assert _describe(check) == f"Scaleway API key: {detail}"


# -- Cloudflare ---------------------------------------------------------------


def test_cloudflare_user_token_reports_expiry() -> None:
    """Test that a user token is verified directly, with a bearer header."""
    http = FakeHttp({CF_USER_URL: _cf_active("2027-06-01T00:00:00Z")})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.VALID
    assert _detail(check) == "valid until 2027-06-01"
    assert http.requests == [(CF_USER_URL, {"Authorization": "Bearer tok"})], (
        "a live user token must need only the one verify call"
    )


def test_cloudflare_disabled_token_is_rejected() -> None:
    """Test that a token Cloudflare reports as disabled blocks the deploy."""
    response = HttpResponse(
        200, {"success": True, "result": {"id": "tok", "status": "disabled"}}
    )
    http = FakeHttp({CF_USER_URL: response})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.REJECTED
    assert _detail(check) == ("is disabled; create a new one and update config.toml"), (
        "the report must name the token's state"
    )


def test_cloudflare_account_token_is_verified_under_its_account() -> None:
    """Test that an account-owned token is verified via the zone's account."""
    zone = HttpResponse(
        200, {"success": True, "result": {"account": {"id": ACCOUNT_ID}}}
    )
    http = FakeHttp(
        {
            CF_USER_URL: CF_INVALID,
            CF_ZONE_URL: zone,
            CF_ACCOUNT_URL: _cf_active("2026-12-10T00:00:00Z"),
        }
    )

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.EXPIRING, "an account token's expiry counts"
    assert [url for url, _ in http.requests] == [
        CF_USER_URL,
        CF_ZONE_URL,
        CF_ACCOUNT_URL,
    ], "the account must be found from the zone before verifying"


def test_cloudflare_invalid_token_is_rejected() -> None:
    """Test that a token refused both as user token and for the zone is rejected."""
    zone = HttpResponse(
        403,
        {
            "success": False,
            "errors": [{"code": 9109, "message": "Invalid access token"}],
        },
    )
    http = FakeHttp({CF_USER_URL: CF_INVALID, CF_ZONE_URL: zone})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.REJECTED
    assert _detail(check) == "was rejected by Cloudflare (Invalid access token)"


def test_cloudflare_token_without_zone_is_rejected_on_refusal() -> None:
    """Test that without a zone, a refused token cannot be retried and is rejected."""
    http = FakeHttp({CF_USER_URL: CF_INVALID})

    check = preflight.check_cloudflare_token("tok", None, http, POLICY)

    assert check.outcome is CheckOutcome.REJECTED
    assert _detail(check) == "was rejected by Cloudflare (Invalid API Token)"


def test_cloudflare_account_verify_refusal_is_unverified() -> None:
    """Test that a token able to read the zone but not verify is left unverified."""
    zone = HttpResponse(
        200, {"success": True, "result": {"account": {"id": ACCOUNT_ID}}}
    )
    http = FakeHttp(
        {CF_USER_URL: CF_INVALID, CF_ZONE_URL: zone, CF_ACCOUNT_URL: CF_INVALID}
    )

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.UNVERIFIED, (
        "a token that works for the zone must not block the deploy"
    )


@pytest.mark.parametrize("status", [429, 500, 503])
def test_cloudflare_failing_to_answer_is_unverified(status: int) -> None:
    """Test that a rate limit or server error leaves the token unverified.

    Neither establishes anything about the token, so neither may block a
    deploy, whether or not a zone is configured for the account-owned retry.
    """
    failure = HttpResponse(status, {"success": False, "errors": []})
    for zone_id in (None, ZONE_ID):
        http = FakeHttp({CF_USER_URL: failure})

        check = preflight.check_cloudflare_token("tok", zone_id, http, POLICY)

        assert check.outcome is CheckOutcome.UNVERIFIED, f"zone {zone_id!r}"
        assert _detail(check) == f"not checked; Cloudflare answered HTTP {status}"


def test_cloudflare_zone_read_failing_to_answer_is_unverified() -> None:
    """Test that a server error on the zone read leaves the token unverified."""
    zone = HttpResponse(503, {"success": False, "errors": []})
    http = FakeHttp({CF_USER_URL: CF_INVALID, CF_ZONE_URL: zone})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.UNVERIFIED


def test_cloudflare_bad_request_is_rejected() -> None:
    """Test that an HTTP 400 is a refusal, on the user endpoint and the zone read.

    Cloudflare answers a malformed or unusable token with 400, which says
    the token cannot be used, unlike a rate limit or a server error.
    """
    bad_request = HttpResponse(
        400,
        {"success": False, "errors": [{"code": 1000, "message": "Invalid request"}]},
    )
    user_refused = FakeHttp({CF_USER_URL: bad_request})
    zone_refused = FakeHttp({CF_USER_URL: CF_INVALID, CF_ZONE_URL: bad_request})

    without_zone = preflight.check_cloudflare_token("tok", None, user_refused, POLICY)
    with_zone = preflight.check_cloudflare_token("tok", ZONE_ID, zone_refused, POLICY)

    assert without_zone.outcome is CheckOutcome.REJECTED
    assert with_zone.outcome is CheckOutcome.REJECTED
    assert _detail(with_zone) == "was rejected by Cloudflare (Invalid request)"


@pytest.mark.parametrize(
    "result",
    [
        None,
        {},
        {"id": "tok"},
        {"id": "tok", "status": ""},
        {"id": "tok", "status": "  "},
        {"status": 3},
    ],
    ids=[
        "no-result",
        "empty",
        "no-status",
        "blank-status",
        "whitespace-status",
        "non-string-status",
    ],
)
def test_cloudflare_token_without_status_is_unverified(result: object) -> None:
    """Test that a verify reply that states no status does not block a deploy."""
    response = HttpResponse(200, {"success": True, "result": result})
    http = FakeHttp({CF_USER_URL: response})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.UNVERIFIED, (
        "only a status Cloudflare states may reject the token"
    )
    assert _detail(check) == (
        "accepted, but not checked; Cloudflare did not report its status"
    )


_CF_UNSUCCESSFUL = HttpResponse(
    200, {"success": False, "errors": [{"code": 7003, "message": "Upstream error"}]}
)
_CF_ZONE = HttpResponse(
    200, {"success": True, "result": {"account": {"id": ACCOUNT_ID}}}
)


@pytest.mark.parametrize(
    ("replies", "zone_id", "asked"),
    [
        ({CF_USER_URL: _CF_UNSUCCESSFUL}, ZONE_ID, [CF_USER_URL]),
        ({CF_USER_URL: _CF_UNSUCCESSFUL}, None, [CF_USER_URL]),
        (
            {CF_USER_URL: CF_INVALID, CF_ZONE_URL: _CF_UNSUCCESSFUL},
            ZONE_ID,
            [CF_USER_URL, CF_ZONE_URL],
        ),
        (
            {
                CF_USER_URL: CF_INVALID,
                CF_ZONE_URL: _CF_ZONE,
                CF_ACCOUNT_URL: _CF_UNSUCCESSFUL,
            },
            ZONE_ID,
            [CF_USER_URL, CF_ZONE_URL, CF_ACCOUNT_URL],
        ),
    ],
    ids=["user-endpoint", "user-endpoint-no-zone", "zone-read", "account-verify"],
)
def test_cloudflare_ok_status_without_success_is_unverified(
    replies: dict[str, HttpResponse], zone_id: str | None, asked: list[str]
) -> None:
    """Test that an HTTP 200 reporting ``success: false`` blocks nothing.

    The status says Cloudflare answered, and the envelope says it could not
    do what was asked; neither refuses the token. A zone read that fails
    this way stops the check there, without verifying under the account.
    """
    http = FakeHttp(replies)

    check = preflight.check_cloudflare_token("tok", zone_id, http, POLICY)

    assert check.outcome is CheckOutcome.UNVERIFIED
    assert [url for url, _ in http.requests] == asked


def test_cloudflare_unreachable_is_unverified() -> None:
    """Test that a network failure leaves the token unverified, not rejected."""
    http = FakeHttp({CF_USER_URL: ConnectionRefusedError("refused")})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.UNVERIFIED
    assert "could not be reached" in _detail(check)


def test_cloudflare_empty_expiry_is_unreadable() -> None:
    """Test that an empty expiry is a timestamp Cloudflare failed to give.

    Only an absent expiry means the token never expires.
    """
    http = FakeHttp({CF_USER_URL: _cf_active(expires_on="")})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.UNVERIFIED
    assert _detail(check) == "accepted, but its expiry date '' could not be read"


_UNSENDABLE = (
    "cannot be sent to {issuer}; it holds a line break or another character a "
    "request header cannot carry, so correct it in config.toml or wherever it "
    "is set"
)


@pytest.mark.parametrize("value", ["tok\nen", "tok\ren", "tok\x00en", "tök"])
def test_a_credential_no_header_can_carry_is_rejected_unsent(value: str) -> None:
    """Test that each issuer refuses such a credential before any request.

    ``http.client`` would raise an error quoting the whole header value, so
    the value must not reach it, and the report must not quote it either.
    """
    http = FakeHttp({})

    checks = [
        preflight.check_scaleway_key("SCWKEY", value, http, POLICY),
        preflight.check_cloudflare_token(value, ZONE_ID, http, POLICY),
    ]

    assert [c.outcome for c in checks] == [CheckOutcome.REJECTED] * 2
    assert [_detail(c) for c in checks] == [
        _UNSENDABLE.format(issuer="Scaleway"),
        _UNSENDABLE.format(issuer="Cloudflare"),
    ]
    assert http.requests == []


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
    http = FakeHttp({CF_USER_URL: _cf_active()})

    checks = _check_credentials(_creds(), {"cloud_provider": "aws"}, _ctx(http))

    assert [c.credential for c in checks] == [preflight.CLOUDFLARE_LABEL]


def test_check_credentials_prefers_site_scaleway_key() -> None:
    """Test that the provider key checked is the one the tfvars will carry."""
    site_key_url = f"{preflight.SCALEWAY_API}/iam/v1alpha1/api-keys/SITEKEY"
    http = FakeHttp({site_key_url: _scw_record(), CF_USER_URL: _cf_active()})
    site = {
        "cloud_provider": "scaleway",
        "scaleway_access_key": "SITEKEY",
        "scaleway_secret_key": "site-secret",
    }

    checks = _check_credentials(_creds(), site, _ctx(http))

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
            SCW_KEY_URL: _scw_record(),
            backend_url: HttpResponse(401, {"reason": "expired"}),
            CF_USER_URL: _cf_active(),
        }
    )

    checks = _check_credentials(
        creds, {"cloud_provider": "scaleway"}, _ctx(http), backend=_scaleway_backend()
    )

    assert [(c.credential, c.outcome) for c in checks] == [
        (preflight.SCALEWAY_LABEL, CheckOutcome.VALID),
        (preflight.SCALEWAY_BACKEND_LABEL, CheckOutcome.REJECTED),
        (preflight.CLOUDFLARE_LABEL, CheckOutcome.VALID),
    ], "an expired backend key must be caught before the bucket check"
    assert http.requests[1] == (backend_url, {"X-Auth-Token": "backend-secret"})


def test_check_credentials_checks_a_shared_backend_key_once() -> None:
    """Test that a backend using the provider's own key costs no second check."""
    http = FakeHttp({SCW_KEY_URL: _scw_record(), CF_USER_URL: _cf_active()})

    checks = _check_credentials(
        _creds(),
        {"cloud_provider": "scaleway"},
        _ctx(http),
        backend=_scaleway_backend(),
    )

    assert [c.credential for c in checks] == [
        preflight.SCALEWAY_LABEL,
        preflight.CLOUDFLARE_LABEL,
    ]
    assert [url for url, _ in http.requests] == [SCW_KEY_URL, CF_USER_URL]


def test_check_credentials_checks_the_backend_key_of_an_aws_site() -> None:
    """Test that Scaleway state is checked even when the site is not on Scaleway."""
    http = FakeHttp({SCW_KEY_URL: _scw_record(), CF_USER_URL: _cf_active()})

    checks = _check_credentials(
        _creds(), {"cloud_provider": "aws"}, _ctx(http), backend=_scaleway_backend()
    )

    assert [c.credential for c in checks] == [
        preflight.SCALEWAY_BACKEND_LABEL,
        preflight.CLOUDFLARE_LABEL,
    ]


@pytest.mark.parametrize("provider", ["Scaleway", " scaleway ", "SCALEWAY"])
def test_check_credentials_reads_the_provider_loosely(provider: str) -> None:
    """Test that the provider's case and surrounding space do not hide the key."""
    http = FakeHttp({SCW_KEY_URL: _scw_record(), CF_USER_URL: _cf_active()})

    checks = _check_credentials(_creds(), {"cloud_provider": provider}, _ctx(http))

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
    http = FakeHttp({CF_USER_URL: _cf_active()})

    checks = _check_credentials(
        creds, {"cloud_provider": "scaleway", **site}, _ctx(http)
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
    http = FakeHttp({SCW_KEY_URL: _scw_record(), CF_USER_URL: _cf_active()})

    checks = _check_credentials(
        creds, {"cloud_provider": "scaleway"}, _ctx(http), backend=_scaleway_backend()
    )

    assert [(c.credential, c.reason) for c in checks] == [
        (preflight.SCALEWAY_LABEL, preflight.CheckReason.NO_EXPIRY),
        (preflight.SCALEWAY_BACKEND_LABEL, preflight.CheckReason.NOT_CONFIGURED),
        (preflight.CLOUDFLARE_LABEL, preflight.CheckReason.NO_EXPIRY),
    ]
    assert [url for url, _ in http.requests] == [SCW_KEY_URL, CF_USER_URL]


def test_check_credentials_prefers_site_cloudflare_token() -> None:
    """Test that the token checked is the one the tfvars will carry."""
    http = FakeHttp({SCW_KEY_URL: _scw_record(), CF_USER_URL: _cf_active()})

    checks = _check_credentials(
        _creds(),
        {"cloud_provider": "scaleway", "cloudflare_api_token": "site-tok"},
        _ctx(http),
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

    checks = _check_credentials(creds, site, _ctx(http))

    assert [_describe(c) for c in checks] == ["Cloudflare API token: not configured"]
    assert http.requests == [], "no token may be sent"


def test_preflight_credentials_raises_on_rejection(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a rejected credential stops the deploy and every check is logged."""
    http = FakeHttp(
        {
            SCW_KEY_URL: HttpResponse(401, {"reason": "expired"}),
            CF_USER_URL: _cf_active(),
        }
    )
    caplog.set_level(logging.INFO, logger="df12_pages.deploy")

    with pytest.raises(deploy.CredentialError) as excinfo:
        _preflight_credentials(_creds(), {"cloud_provider": "scaleway"}, _ctx(http))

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
        _creds(), {"cloud_provider": "scaleway"}, _ctx(http)
    )

    assert [c.outcome for c in checks] == [
        CheckOutcome.UNVERIFIED,
        CheckOutcome.UNVERIFIED,
    ]


def test_preflight_credentials_warns_of_an_approaching_expiry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a key expiring within the warning window warns but passes."""
    expiring = _scw_record(expires_at="2026-12-12T00:00:00Z")
    http = FakeHttp({SCW_KEY_URL: expiring, CF_USER_URL: _cf_active()})
    caplog.set_level(logging.INFO, logger="df12_pages.deploy")

    checks = _preflight_credentials(
        _creds(), {"cloud_provider": "scaleway"}, _ctx(http)
    )

    assert [c.outcome for c in checks] == [CheckOutcome.EXPIRING, CheckOutcome.VALID]
    assert (
        logging.WARNING,
        "Scaleway API key: expires on 2026-12-12 (in 9 days)",
    ) in [(r.levelno, r.getMessage()) for r in caplog.records], (
        "an approaching expiry must be reported as a warning"
    )
