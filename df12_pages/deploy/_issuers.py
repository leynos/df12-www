"""The two issuers' protocols: Scaleway IAM and Cloudflare token verification.

Each check authenticates a request for the credential's own metadata with
the credential under test, so it needs no privilege the credential lacks.
This module is the adapter between the issuers' wire formats and the
verdict layer: it reads each JSON reply, parses any expiry into a
:class:`datetime.datetime`, and hands the domain only parsed values.
"""

from __future__ import annotations

import datetime as dt
import typing as typ
import urllib.parse

from ._verdicts import CheckReason, CredentialCheck, ExpiryPolicy, classify_expiry

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from ._http import HttpGet, HttpResponse

SCALEWAY_API = "https://api.scaleway.com"
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4"

_HTTP_OK = 200
#: Statuses with which Cloudflare refuses a token; any other failure is
#: Cloudflare failing to answer, which says nothing about the token.
_CLOUDFLARE_REFUSALS = frozenset({400, 401, 403})

SCALEWAY_LABEL = "Scaleway API key"
SCALEWAY = "Scaleway"
CLOUDFLARE_LABEL = "Cloudflare API token"
CLOUDFLARE = "Cloudflare"


def _json_object(value: object) -> dict[str, typ.Any]:
    """Return *value* when it is a JSON object, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def _parse_timestamp(value: object) -> dt.datetime | None:
    """Parse an ISO 8601 timestamp, reading a missing zone as UTC.

    Only an absent expiry, ``None``, means the credential never expires. An
    empty string is a timestamp the issuer failed to give.

    Raises
    ------
    TypeError
        If *value* is present but is not a string.
    ValueError
        If *value* is a string but not an ISO 8601 timestamp, including an
        empty one.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        msg = f"expected an ISO 8601 timestamp, got {value!r}"
        raise TypeError(msg)
    parsed = dt.datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)


def _classify_reported_expiry(
    credential: str, issuer: str, raw_expiry: object, policy: ExpiryPolicy
) -> CredentialCheck:
    """Parse an expiry field as the issuer sent it, then judge it."""
    try:
        expires_at = _parse_timestamp(raw_expiry)
    except TypeError, ValueError:
        return CredentialCheck(
            credential, issuer, CheckReason.UNREADABLE_EXPIRY, repr(raw_expiry)
        )
    return classify_expiry(credential, issuer, expires_at, policy)


def _sendable(value: str) -> bool:
    """Whether *value* can travel in an HTTP header: printable ASCII only.

    A line break or other control character makes ``http.client`` raise an
    error that quotes the whole value, so such a credential is never sent.
    """
    return all(" " <= char <= "~" for char in value)


def _unreachable(credential: str, issuer: str, exc: OSError) -> CredentialCheck:
    """Report a check that could not reach its issuer."""
    return CredentialCheck(credential, issuer, CheckReason.UNREACHABLE, str(exc))


def _scaleway_check(reason: CheckReason, note: str | None = None) -> CredentialCheck:
    """Return a Scaleway key check for *reason*."""
    return CredentialCheck(SCALEWAY_LABEL, SCALEWAY, reason, note)


def _judge_scaleway_record(
    body: object, access_key: str, policy: ExpiryPolicy
) -> CredentialCheck:
    """Classify the API-key record a successful IAM read returned.

    Only a JSON object naming the key is a record. Anything else, such as a
    proxy's HTML page, says nothing about the key.
    """
    record = _json_object(body)
    if record.get("access_key") != access_key:
        return _scaleway_check(CheckReason.MALFORMED_RECORD)
    return _classify_reported_expiry(
        SCALEWAY_LABEL, SCALEWAY, record.get("expires_at"), policy
    )


def _scaleway_refusal(body: dict[str, typ.Any]) -> CredentialCheck:
    """Classify Scaleway's ``401``: an expired key, or another refusal."""
    if body.get("reason") == "expired":
        return _scaleway_check(CheckReason.EXPIRED)
    reason = body.get("reason") or body.get("message") or "unauthorized"
    return _scaleway_check(CheckReason.REFUSED, str(reason))


def check_scaleway_key(
    access_key: str, secret_key: str, http_get: HttpGet, policy: ExpiryPolicy
) -> CredentialCheck:
    """Ask Scaleway IAM whether an API key is live and when it expires.

    The key authenticates a request for its own metadata. Scaleway refuses an
    expired key with a ``401`` naming the reason, so expiry is detected even
    when the key may not read IAM; reading the expiry date of a live key
    needs IAM read access, and a key without it is reported as unverified.

    Parameters
    ----------
    access_key : str
        The key's access key, which is also its IAM identifier.
    secret_key : str
        The key's secret, sent as ``X-Auth-Token``.
    http_get : HttpGet
        The HTTP client that asks Scaleway.
    policy : ExpiryPolicy
        The time of the check and the warning window.

    Returns
    -------
    CredentialCheck
        The verdict for the key. A secret that cannot be sent in a header is
        rejected without a request, and without quoting it.
    """
    if not _sendable(secret_key):
        return _scaleway_check(CheckReason.UNSENDABLE)
    key_id = urllib.parse.quote(access_key, safe="")
    url = f"{SCALEWAY_API}/iam/v1alpha1/api-keys/{key_id}"
    try:
        response = http_get(url, {"X-Auth-Token": secret_key})
    except OSError as exc:
        return _unreachable(SCALEWAY_LABEL, SCALEWAY, exc)
    match response.status:
        case 200:
            return _judge_scaleway_record(response.body, access_key, policy)
        case 401:
            return _scaleway_refusal(_json_object(response.body))
        case 403:
            return _scaleway_check(CheckReason.METADATA_FORBIDDEN)
        case status:
            return _scaleway_check(CheckReason.ISSUER_FAILED, f"HTTP {status}")


def _cloudflare_check(reason: CheckReason, note: str | None = None) -> CredentialCheck:
    """Return a Cloudflare token check for *reason*."""
    return CredentialCheck(CLOUDFLARE_LABEL, CLOUDFLARE, reason, note)


def _cloudflare_succeeded(response: HttpResponse) -> bool:
    """Whether a Cloudflare API envelope reports success."""
    return (
        response.status == _HTTP_OK
        and _json_object(response.body).get("success") is True
    )


def _cloudflare_error(response: HttpResponse) -> str:
    """Return the first error message in a Cloudflare envelope."""
    errors = _json_object(response.body).get("errors")
    if isinstance(errors, list) and errors:
        message = _json_object(errors[0]).get("message")
        if message:
            return str(message)
    return f"HTTP {response.status}"


def _cloudflare_refused(response: HttpResponse) -> bool:
    """Whether Cloudflare refused the token, rather than failing to answer."""
    return response.status in _CLOUDFLARE_REFUSALS


def _cloudflare_failure(response: HttpResponse) -> CredentialCheck:
    """Report an unsuccessful Cloudflare answer.

    A refusal rejects the token, quoting Cloudflare's reason. Any other
    failure, such as a rate limit or a server error, establishes nothing
    about the token, so it is reported as unverified.
    """
    reason = (
        CheckReason.REFUSED
        if _cloudflare_refused(response)
        else CheckReason.ISSUER_FAILED
    )
    return _cloudflare_check(reason, _cloudflare_error(response))


def _judge_cloudflare_token(
    response: HttpResponse, policy: ExpiryPolicy
) -> CredentialCheck:
    """Classify the token a successful token-verify call describes.

    Only a status Cloudflare states rejects the token; a reply without one
    establishes nothing about it.
    """
    record = _json_object(_json_object(response.body).get("result"))
    status = record.get("status")
    if not isinstance(status, str) or not status.strip():
        return _cloudflare_check(CheckReason.NO_STATUS)
    if status != "active":
        return _cloudflare_check(CheckReason.INACTIVE, status)
    return _classify_reported_expiry(
        CLOUDFLARE_LABEL, CLOUDFLARE, record.get("expires_on"), policy
    )


def _zone_account_id(zone: HttpResponse) -> str | None:
    """Return the ID of the account that owns a zone, as a zone read reports it."""
    result = _json_object(_json_object(zone.body).get("result"))
    account_id = _json_object(result.get("account")).get("id")
    return account_id if isinstance(account_id, str) and account_id else None


def _check_account_owned_token(
    headers: cabc.Mapping[str, str],
    zone_id: str,
    http_get: HttpGet,
    policy: ExpiryPolicy,
) -> CredentialCheck:
    """Verify a token the user-token endpoint refused as account-owned.

    An account-owned token is verified under its account, which is found by
    reading the deploy's zone. A token that cannot read the zone it is meant
    to manage is useless to the deploy, so a refusal there is a rejection.
    """
    zone_path = urllib.parse.quote(zone_id, safe="")
    zone = http_get(f"{CLOUDFLARE_API}/zones/{zone_path}", headers)
    if not _cloudflare_succeeded(zone):
        return _cloudflare_failure(zone)
    account_id = _zone_account_id(zone)
    if account_id is None:
        return _cloudflare_check(CheckReason.NO_ACCOUNT)
    account_path = urllib.parse.quote(account_id, safe="")
    verify = http_get(
        f"{CLOUDFLARE_API}/accounts/{account_path}/tokens/verify", headers
    )
    if _cloudflare_succeeded(verify):
        return _judge_cloudflare_token(verify, policy)
    return _cloudflare_check(
        CheckReason.VERIFICATION_REFUSED, _cloudflare_error(verify)
    )


def check_cloudflare_token(
    token: str, zone_id: str | None, http_get: HttpGet, policy: ExpiryPolicy
) -> CredentialCheck:
    """Ask Cloudflare whether an API token is active and when it expires.

    A user token is verified directly and needs no permissions to do so.
    Cloudflare's user endpoint refuses an account-owned token as invalid, so
    a refusal there is followed up under the account that owns *zone_id*.

    Parameters
    ----------
    token : str
        The API token, sent as a bearer token.
    zone_id : str or None
        The deploy's zone, used to find the account of an account-owned
        token. Without it, a token the user endpoint refuses is rejected.
    http_get : HttpGet
        The HTTP client that asks Cloudflare.
    policy : ExpiryPolicy
        The time of the check and the warning window.

    Returns
    -------
    CredentialCheck
        The verdict for the token. A token that cannot be sent in a header is
        rejected without a request, and without quoting it.
    """
    if not _sendable(token):
        return _cloudflare_check(CheckReason.UNSENDABLE)
    headers = {"Authorization": f"Bearer {token}"}
    try:
        user = http_get(f"{CLOUDFLARE_API}/user/tokens/verify", headers)
        if _cloudflare_succeeded(user):
            return _judge_cloudflare_token(user, policy)
        if not (zone_id and _cloudflare_refused(user)):
            return _cloudflare_failure(user)
        return _check_account_owned_token(headers, zone_id, http_get, policy)
    except OSError as exc:
        return _unreachable(CLOUDFLARE_LABEL, CLOUDFLARE, exc)


__all__ = [
    "CLOUDFLARE",
    "CLOUDFLARE_API",
    "CLOUDFLARE_LABEL",
    "SCALEWAY",
    "SCALEWAY_API",
    "SCALEWAY_LABEL",
    "check_cloudflare_token",
    "check_scaleway_key",
]
