"""Operator wording for credential checks.

The verdict layer records why a check reached its verdict; this module says
it to the operator. The advice that names a file, a flag, or an issuer's
permission set (``config.toml``, ``--no-preflight``, ``IAMReadOnly``) lives
here and nowhere else, so a change of wording or of command line touches
only this module.
"""

from __future__ import annotations

import datetime as dt
import typing as typ

from ._verdicts import CheckOutcome, CheckReason, CredentialCheck

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_REPLACE = "create a new one and update config.toml"

#: What a credential that may not read its own metadata needs, by issuer.
_METADATA_HINTS = {
    "Scaleway": "the key may not read IAM (grant it IAMReadOnly to check)",
}
_METADATA_HINT = "the credential may not read its own metadata"


def _day(when: dt.datetime | None) -> str:
    """Return an expiry's UTC date."""
    return when.astimezone(dt.UTC).date().isoformat() if when else "an unknown date"


def _expires_soon(check: CredentialCheck, now: dt.datetime) -> str:
    """Describe an approaching expiry, with the whole days left."""
    if check.expires_at is None:
        return "expires soon"
    days = (check.expires_at - now).days
    when = "in under a day" if days == 0 else f"in {days} day{'s' * (days != 1)}"
    return f"expires on {_day(check.expires_at)} ({when})"


def _expired(check: CredentialCheck) -> str:
    """Describe a passed expiry, dated when the issuer gave the date."""
    if check.expires_at is None:
        return f"has expired; {_REPLACE}"
    return f"expired on {_day(check.expires_at)}; {_REPLACE}"


type _Render = cabc.Callable[[CredentialCheck, dt.datetime], str]

_DETAILS: dict[CheckReason, _Render] = {
    CheckReason.NO_EXPIRY: lambda _c, _n: "valid, with no expiry",
    CheckReason.VALID_UNTIL: lambda c, _n: f"valid until {_day(c.expires_at)}",
    CheckReason.EXPIRES_SOON: _expires_soon,
    CheckReason.EXPIRED: lambda c, _n: _expired(c),
    CheckReason.REFUSED: lambda c, _n: f"was rejected by {c.issuer} ({c.note})",
    CheckReason.INACTIVE: lambda c, _n: f"is {c.note}; {_REPLACE}",
    CheckReason.UNREADABLE_EXPIRY: lambda c, _n: (
        f"accepted, but its expiry date {c.note} could not be read"
    ),
    CheckReason.NO_STATUS: lambda c, _n: (
        f"accepted, but not checked; {c.issuer} did not report its status"
    ),
    CheckReason.MALFORMED_RECORD: lambda c, _n: (
        f"accepted, but not checked; {c.issuer} did not return the key's record"
    ),
    CheckReason.METADATA_FORBIDDEN: lambda c, _n: (
        "accepted, but expiry not checked; "
        + _METADATA_HINTS.get(c.issuer, _METADATA_HINT)
    ),
    CheckReason.VERIFICATION_REFUSED: lambda c, _n: (
        f"accepted, but expiry not checked; {c.issuer} would not verify it ({c.note})"
    ),
    CheckReason.NO_ACCOUNT: lambda _c, _n: (
        "accepted, but expiry not checked; the zone names no account"
    ),
    CheckReason.ISSUER_FAILED: lambda c, _n: (
        f"not checked; {c.issuer} answered {c.note}"
    ),
    CheckReason.UNREACHABLE: lambda c, _n: (
        f"not checked; the {c.issuer} API could not be reached ({c.note})"
    ),
    CheckReason.NOT_CONFIGURED: lambda _c, _n: "not configured",
    CheckReason.UNSENDABLE: lambda c, _n: (
        f"cannot be sent to {c.issuer}; it holds a line break or another "
        "character a request header cannot carry, so correct it in config.toml "
        "or wherever it is set"
    ),
}


def describe_check(check: CredentialCheck, *, now: dt.datetime) -> str:
    """Return the one-line report for *check*.

    Parameters
    ----------
    check : CredentialCheck
        The check to describe.
    now : datetime.datetime
        The time the check ran, from which an approaching expiry is counted.

    Returns
    -------
    str
        ``"<credential>: <what the check found>"``.

    Examples
    --------
    >>> from df12_pages.deploy._verdicts import CheckReason, CredentialCheck
    >>> check = CredentialCheck("Cloudflare API token", "Cloudflare",
    ...                         CheckReason.REFUSED, "Invalid API Token")
    >>> describe_check(check, now=dt.datetime.now(dt.UTC))
    'Cloudflare API token: was rejected by Cloudflare (Invalid API Token)'
    """
    return f"{check.credential}: {_DETAILS[check.reason](check, now)}"


def rejection_message(checks: cabc.Iterable[CredentialCheck]) -> str | None:
    """Return the error for the checks an issuer rejected, or ``None`` if none was.

    Examples
    --------
    >>> rejection_message([]) is None
    True
    """
    rejected = [c.credential for c in checks if c.outcome is CheckOutcome.REJECTED]
    if not rejected:
        return None
    return (
        f"credential pre-flight failed for {', '.join(rejected)}; "
        "replace the credential, or pass --no-preflight to skip the check"
    )


__all__ = ["describe_check", "rejection_message"]
