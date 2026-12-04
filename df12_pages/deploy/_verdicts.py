"""What a credential check concludes, and the expiry policy behind it.

A check returns a :class:`CredentialCheck` rather than raising, so that one
pass can report every credential. The check records *why* it reached its
verdict as a :class:`CheckReason`; each reason implies one of the four
:class:`CheckOutcome` verdicts. Turning a check into words for the operator
is the presentation layer's job, in :mod:`._report`.

:func:`classify_expiry` turns a parsed expiry into a check under an
:class:`ExpiryPolicy`: the time the check runs and how far ahead an expiry
warns. This module knows nothing of HTTP or of the issuers' wire formats.
ADR 0002 records the policy.
"""

from __future__ import annotations

import dataclasses as dc
import datetime as dt
import enum

#: How far ahead an approaching expiry is reported as a warning.
DEFAULT_WARN_WITHIN = dt.timedelta(days=30)


class CheckOutcome(enum.Enum):
    """How a credential fared in its pre-flight check."""

    VALID = "valid"
    EXPIRING = "expiring"
    UNVERIFIED = "unverified"
    REJECTED = "rejected"


class CheckReason(enum.Enum):
    """Why a check reached its verdict.

    Each member's value is the :class:`CheckOutcome` it implies.
    """

    NO_EXPIRY = CheckOutcome.VALID, "no-expiry"
    VALID_UNTIL = CheckOutcome.VALID, "valid-until"
    EXPIRES_SOON = CheckOutcome.EXPIRING, "expires-soon"
    EXPIRED = CheckOutcome.REJECTED, "expired"
    REFUSED = CheckOutcome.REJECTED, "refused"
    INACTIVE = CheckOutcome.REJECTED, "inactive"
    UNREADABLE_EXPIRY = CheckOutcome.UNVERIFIED, "unreadable-expiry"
    NO_STATUS = CheckOutcome.UNVERIFIED, "no-status"
    MALFORMED_RECORD = CheckOutcome.UNVERIFIED, "malformed-record"
    METADATA_FORBIDDEN = CheckOutcome.UNVERIFIED, "metadata-forbidden"
    VERIFICATION_REFUSED = CheckOutcome.UNVERIFIED, "verification-refused"
    NO_ACCOUNT = CheckOutcome.UNVERIFIED, "no-account"
    ISSUER_FAILED = CheckOutcome.UNVERIFIED, "issuer-failed"
    UNREACHABLE = CheckOutcome.UNVERIFIED, "unreachable"
    NOT_CONFIGURED = CheckOutcome.UNVERIFIED, "not-configured"
    UNSENDABLE = CheckOutcome.REJECTED, "unsendable"

    @property
    def outcome(self) -> CheckOutcome:
        """Return the verdict this reason implies."""
        return self.value[0]


@dc.dataclass(frozen=True, slots=True)
class CredentialCheck:
    """The result of checking one credential with the service that issued it.

    Attributes
    ----------
    credential : str
        Name of the credential, such as ``"Scaleway API key"``.
    issuer : str
        Name of the service that issued it, such as ``"Scaleway"``.
    reason : CheckReason
        Why the check reached its verdict.
    note : str or None
        What the issuer said, when the reason carries it: its refusal
        message, the status it reported, its HTTP failure, or the expiry
        value it sent.
    expires_at : datetime.datetime or None
        The expiry the issuer reported, when it reported one.
    """

    credential: str
    issuer: str
    reason: CheckReason
    note: str | None = None
    expires_at: dt.datetime | None = None

    @property
    def outcome(self) -> CheckOutcome:
        """Return the verdict; only :attr:`CheckOutcome.REJECTED` blocks a deploy."""
        return self.reason.outcome


@dc.dataclass(frozen=True, slots=True)
class ExpiryPolicy:
    """When a check runs, and how near an expiry must be to warn.

    Attributes
    ----------
    now : datetime.datetime
        Timezone-aware time of the check. The caller supplies it, so a test
        can fix it.
    warn_within : datetime.timedelta
        An expiry no further away than this is reported as approaching.
    """

    now: dt.datetime
    warn_within: dt.timedelta = DEFAULT_WARN_WITHIN


def classify_expiry(
    credential: str, issuer: str, expires_at: dt.datetime | None, policy: ExpiryPolicy
) -> CredentialCheck:
    """Judge a live credential by the expiry its issuer reported.

    Parameters
    ----------
    credential : str
        Name of the credential.
    issuer : str
        Name of the service that issued it.
    expires_at : datetime.datetime or None
        Timezone-aware expiry, or ``None`` for a credential that never expires.
    policy : ExpiryPolicy
        The time of the check and the warning window.

    Returns
    -------
    CredentialCheck
        ``EXPIRED`` once the expiry has passed, ``EXPIRES_SOON`` within
        the policy's warning window of it, and ``VALID_UNTIL`` or
        ``NO_EXPIRY`` otherwise.

    Examples
    --------
    >>> now = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    >>> policy = ExpiryPolicy(now=now)
    >>> check = classify_expiry("key", "Scaleway", now + dt.timedelta(days=3), policy)
    >>> check.reason is CheckReason.EXPIRES_SOON
    True
    >>> check.outcome
    <CheckOutcome.EXPIRING: 'expiring'>
    """
    if expires_at is None:
        return CredentialCheck(credential, issuer, CheckReason.NO_EXPIRY)
    remaining = expires_at - policy.now
    if remaining <= dt.timedelta(0):
        reason = CheckReason.EXPIRED
    elif remaining <= policy.warn_within:
        reason = CheckReason.EXPIRES_SOON
    else:
        reason = CheckReason.VALID_UNTIL
    return CredentialCheck(credential, issuer, reason, expires_at=expires_at)


__all__ = [
    "DEFAULT_WARN_WITHIN",
    "CheckOutcome",
    "CheckReason",
    "CredentialCheck",
    "ExpiryPolicy",
    "classify_expiry",
]
