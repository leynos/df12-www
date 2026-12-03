"""What a credential check concludes, and the expiry policy behind it.

A check returns a :class:`CredentialCheck` carrying one of four
:class:`CheckOutcome` verdicts rather than raising, so that one pass can
report every credential. :func:`classify_expiry` turns an issuer's reported
expiry into a verdict. :class:`CheckContext` holds what every check shares:
the HTTP client, the clock, and the warning window. ADR 0002 records the
policy.
"""

from __future__ import annotations

import dataclasses as dc
import datetime as dt
import enum
import typing as typ

from ._http import HttpGet, urllib_get

#: How far ahead an approaching expiry is reported as a warning.
DEFAULT_WARN_WITHIN = dt.timedelta(days=30)


class CheckOutcome(enum.Enum):
    """How a credential fared in its pre-flight check."""

    VALID = "valid"
    EXPIRING = "expiring"
    UNVERIFIED = "unverified"
    REJECTED = "rejected"


@dc.dataclass(frozen=True, slots=True)
class CredentialCheck:
    """The result of checking one credential with the service that issued it.

    Attributes
    ----------
    credential : str
        Human-readable name of the credential, such as ``"Scaleway API key"``.
    outcome : CheckOutcome
        The verdict; only :attr:`CheckOutcome.REJECTED` blocks a deploy.
    detail : str
        A sentence fragment completing ``"<credential>: "`` for the operator.
    expires_at : datetime.datetime or None
        The expiry the issuer reported, when it reported one.
    """

    credential: str
    outcome: CheckOutcome
    detail: str
    expires_at: dt.datetime | None = None

    def describe(self) -> str:
        """Return the one-line report for this check."""
        return f"{self.credential}: {self.detail}"


def _utc_now() -> dt.datetime:
    """Return the current time in UTC."""
    return dt.datetime.now(dt.UTC)


@dc.dataclass(frozen=True, slots=True)
class CheckContext:
    """What every check shares: its HTTP client, its clock, and its warning window.

    Attributes
    ----------
    http_get : HttpGet
        HTTP client; defaults to :func:`urllib_get`.
    now : datetime.datetime
        Timezone-aware current time; defaults to the system clock when the
        context is created.
    warn_within : datetime.timedelta
        An expiry no further away than this is reported as approaching.
    """

    http_get: HttpGet = urllib_get
    now: dt.datetime = dc.field(default_factory=_utc_now)
    warn_within: dt.timedelta = DEFAULT_WARN_WITHIN


def json_object(value: object) -> dict[str, typ.Any]:
    """Return *value* when it is a JSON object, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def _parse_timestamp(value: object) -> dt.datetime | None:
    """Parse an ISO 8601 timestamp, reading a missing zone as UTC.

    Raises
    ------
    TypeError
        If *value* is present but is not a string.
    ValueError
        If *value* is a string but not an ISO 8601 timestamp.
    """
    if value in {None, ""}:
        return None
    if not isinstance(value, str):
        msg = f"expected an ISO 8601 timestamp, got {value!r}"
        raise TypeError(msg)
    parsed = dt.datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)


def classify_expiry(
    credential: str,
    expires_at: dt.datetime | None,
    *,
    now: dt.datetime,
    warn_within: dt.timedelta = DEFAULT_WARN_WITHIN,
) -> CredentialCheck:
    """Judge a live credential by the expiry its issuer reported.

    Parameters
    ----------
    credential : str
        Name of the credential, used in the report.
    expires_at : datetime.datetime or None
        Timezone-aware expiry, or ``None`` for a credential that never expires.
    now : datetime.datetime
        Timezone-aware current time.
    warn_within : datetime.timedelta, optional
        An expiry no further away than this is reported as approaching.

    Returns
    -------
    CredentialCheck
        ``REJECTED`` once the expiry has passed, ``EXPIRING`` within
        *warn_within* of it, and ``VALID`` otherwise.

    Examples
    --------
    >>> now = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    >>> check = classify_expiry("key", now + dt.timedelta(days=3), now=now)
    >>> check.outcome, check.detail
    (<CheckOutcome.EXPIRING: 'expiring'>, 'expires on 2026-12-04 (in 3 days)')
    """
    if expires_at is None:
        return CredentialCheck(credential, CheckOutcome.VALID, "valid, with no expiry")
    day = expires_at.astimezone(dt.UTC).date().isoformat()
    remaining = expires_at - now
    if remaining <= dt.timedelta(0):
        return CredentialCheck(
            credential,
            CheckOutcome.REJECTED,
            f"expired on {day}; create a new one and update config.toml",
            expires_at,
        )
    if remaining <= warn_within:
        days = remaining.days
        when = "in under a day" if days == 0 else f"in {days} day{'s' * (days != 1)}"
        return CredentialCheck(
            credential, CheckOutcome.EXPIRING, f"expires on {day} ({when})", expires_at
        )
    return CredentialCheck(
        credential, CheckOutcome.VALID, f"valid until {day}", expires_at
    )


def classify_reported_expiry(
    credential: str, raw_expiry: object, ctx: CheckContext
) -> CredentialCheck:
    """Classify an expiry field as the issuer returned it."""
    try:
        expires_at = _parse_timestamp(raw_expiry)
    except TypeError, ValueError:
        return CredentialCheck(
            credential,
            CheckOutcome.UNVERIFIED,
            f"accepted, but its expiry date {raw_expiry!r} could not be read",
        )
    return classify_expiry(
        credential, expires_at, now=ctx.now, warn_within=ctx.warn_within
    )


def unreachable_check(credential: str, service: str, exc: OSError) -> CredentialCheck:
    """Report a check that could not reach its service."""
    return CredentialCheck(
        credential,
        CheckOutcome.UNVERIFIED,
        f"not checked; the {service} API could not be reached ({exc})",
    )


__all__ = [
    "DEFAULT_WARN_WITHIN",
    "CheckContext",
    "CheckOutcome",
    "CredentialCheck",
    "classify_expiry",
    "classify_reported_expiry",
    "json_object",
    "unreachable_check",
]
