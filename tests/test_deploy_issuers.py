"""Unit tests for the Scaleway IAM and Cloudflare credential checks."""

from __future__ import annotations

import datetime as dt

import pytest

from df12_pages.deploy import _preflight as preflight
from df12_pages.deploy._preflight import CheckOutcome, HttpResponse
from tests.support.issuer_http import FakeHttp
from tests.support.preflight_cases import (
    ACCOUNT_ID,
    CF_ACCOUNT_URL,
    CF_INVALID,
    CF_USER_URL,
    CF_ZONE_URL,
    POLICY,
    SCW_KEY_URL,
    ZONE_ID,
    cf_active,
    check_scaleway_with,
    describe_line,
    detail_of,
    scw_record,
)

#: An expiry with no zone designator, and the instant it must be read as.
_ZONELESS = "2026-12-20T00:00:00"
_ZONELESS_UTC = dt.datetime(2026, 12, 20, tzinfo=dt.UTC)


def test_scaleway_reads_a_zoneless_expiry_as_utc() -> None:
    """Test that Scaleway's expiry without a zone is taken as UTC."""
    http = FakeHttp({SCW_KEY_URL: scw_record(expires_at=_ZONELESS)})

    check = preflight.check_scaleway_key("SCWKEY", "secret", http, POLICY)

    assert check.expires_at is not None
    assert check.expires_at.tzinfo is not None, "the expiry must be zone-aware"
    assert check.expires_at == _ZONELESS_UTC
    assert check.reason is preflight.CheckReason.EXPIRES_SOON


def test_cloudflare_reads_a_zoneless_expiry_as_utc() -> None:
    """Test that Cloudflare's expiry without a zone is taken as UTC."""
    http = FakeHttp({CF_USER_URL: cf_active(expires_on=_ZONELESS)})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.expires_at is not None
    assert check.expires_at.tzinfo is not None, "the expiry must be zone-aware"
    assert check.expires_at == _ZONELESS_UTC
    assert check.reason is preflight.CheckReason.EXPIRES_SOON


# -- Scaleway -----------------------------------------------------------------


def test_scaleway_key_reads_expiry_and_sends_secret() -> None:
    """Test that a readable key reports its expiry, authenticated by its secret."""
    http = FakeHttp({SCW_KEY_URL: scw_record(expires_at="2026-12-20T00:00:00Z")})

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
            scw_record(expires_at="soon"),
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
            scw_record("SCWOTHER"),
            CheckOutcome.UNVERIFIED,
            "accepted, but not checked; Scaleway did not return the key's record",
        ),
        (scw_record(), CheckOutcome.VALID, "valid, with no expiry"),
        (
            scw_record(expires_at=""),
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
    check = check_scaleway_with(response)

    assert check.outcome is outcome, "the verdict must follow Scaleway's answer"
    assert describe_line(check) == f"Scaleway API key: {detail}"


# -- Cloudflare ---------------------------------------------------------------


def test_cloudflare_user_token_reports_expiry() -> None:
    """Test that a user token is verified directly, with a bearer header."""
    http = FakeHttp({CF_USER_URL: cf_active("2027-06-01T00:00:00Z")})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.VALID
    assert detail_of(check) == "valid until 2027-06-01"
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
    assert detail_of(check) == (
        "is disabled; create a new one and update config.toml"
    ), "the report must name the token's state"


def test_cloudflare_account_token_is_verified_under_its_account() -> None:
    """Test that an account-owned token is verified via the zone's account."""
    zone = HttpResponse(
        200, {"success": True, "result": {"account": {"id": ACCOUNT_ID}}}
    )
    http = FakeHttp(
        {
            CF_USER_URL: CF_INVALID,
            CF_ZONE_URL: zone,
            CF_ACCOUNT_URL: cf_active("2026-12-10T00:00:00Z"),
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
    assert detail_of(check) == "was rejected by Cloudflare (Invalid access token)"


def test_cloudflare_token_without_zone_is_rejected_on_refusal() -> None:
    """Test that without a zone, a refused token cannot be retried and is rejected."""
    http = FakeHttp({CF_USER_URL: CF_INVALID})

    check = preflight.check_cloudflare_token("tok", None, http, POLICY)

    assert check.outcome is CheckOutcome.REJECTED
    assert detail_of(check) == "was rejected by Cloudflare (Invalid API Token)"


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
        assert detail_of(check) == f"not checked; Cloudflare answered HTTP {status}"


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
    assert detail_of(with_zone) == "was rejected by Cloudflare (Invalid request)"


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
    assert detail_of(check) == (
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
    assert "could not be reached" in detail_of(check)


def test_cloudflare_empty_expiry_is_unreadable() -> None:
    """Test that an empty expiry is a timestamp Cloudflare failed to give.

    Only an absent expiry means the token never expires.
    """
    http = FakeHttp({CF_USER_URL: cf_active(expires_on="")})

    check = preflight.check_cloudflare_token("tok", ZONE_ID, http, POLICY)

    assert check.outcome is CheckOutcome.UNVERIFIED
    assert detail_of(check) == "accepted, but its expiry date '' could not be read"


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
    assert [detail_of(c) for c in checks] == [
        _UNSENDABLE.format(issuer="Scaleway"),
        _UNSENDABLE.format(issuer="Cloudflare"),
    ]
    assert http.requests == []
