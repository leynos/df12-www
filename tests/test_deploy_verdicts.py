"""Unit tests for the pre-flight's expiry policy and its operator wording."""

from __future__ import annotations

import datetime as dt

import pytest
from hypothesis import given
from hypothesis import strategies as st

from df12_pages.deploy import _preflight as preflight
from df12_pages.deploy._preflight import CheckOutcome
from df12_pages.deploy._report import rejection_message
from tests.support.preflight_cases import (
    NOW,
    POLICY,
    describe_line,
    detail_of,
)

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
    assert detail_of(check) == detail, "the report must state the expiry date"


@pytest.mark.parametrize(
    ("expires_at", "reason"),
    [
        pytest.param(NOW, preflight.CheckReason.EXPIRED, id="at-now"),
        pytest.param(
            NOW + preflight.DEFAULT_WARN_WITHIN,
            preflight.CheckReason.EXPIRES_SOON,
            id="at-window-edge",
        ),
        pytest.param(
            NOW + preflight.DEFAULT_WARN_WITHIN + dt.timedelta(microseconds=1),
            preflight.CheckReason.VALID_UNTIL,
            id="just-past-window",
        ),
    ],
)
def test_classify_expiry_boundaries(
    expires_at: dt.datetime, reason: preflight.CheckReason
) -> None:
    """Test that both comparisons are inclusive.

    A credential expiring at the moment of the check has expired, and one
    expiring exactly at the window's edge still warns.
    """
    check = preflight.classify_expiry("key", "Issuer", expires_at, POLICY)

    assert check.reason is reason
    assert check.expires_at == expires_at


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

    assert describe_line(check) == f"Test credential: {_WORDING[reason]}"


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
