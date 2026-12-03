"""The two issuers' protocols: Scaleway IAM and Cloudflare token verification.

Each check authenticates a request for the credential's own metadata with
the credential under test, so it needs no privilege the credential lacks,
and classifies the issuer's answer as a :class:`CredentialCheck`.
"""

from __future__ import annotations

import typing as typ
import urllib.parse

from ._verdicts import (
    CheckContext,
    CheckOutcome,
    CredentialCheck,
    classify_reported_expiry,
    json_object,
    unreachable_check,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from ._http import HttpResponse

SCALEWAY_API = "https://api.scaleway.com"
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4"

_HTTP_OK = 200
#: Statuses with which Cloudflare refuses a token; any other failure is
#: Cloudflare failing to answer, which says nothing about the token.
_CLOUDFLARE_REFUSALS = frozenset({400, 401, 403})

SCALEWAY_LABEL = "Scaleway API key"
CLOUDFLARE_LABEL = "Cloudflare API token"


def check_scaleway_key(
    access_key: str, secret_key: str, ctx: CheckContext | None = None
) -> CredentialCheck:
    """Ask Scaleway IAM whether an API key is live and when it expires.

    The key authenticates a request for its own metadata. Scaleway refuses an
    expired key with a ``401`` naming the reason, so expiry is detected even
    when the key may not read IAM; reading the expiry date of a live key
    needs IAM read access (for example the ``IAMReadOnly`` permission set),
    and a key without it is reported as unverified.

    Parameters
    ----------
    access_key : str
        The key's access key, which is also its IAM identifier.
    secret_key : str
        The key's secret, sent as ``X-Auth-Token``.
    ctx : CheckContext or None, optional
        HTTP client, clock, and warning window; defaults to a live context.

    Returns
    -------
    CredentialCheck
        The verdict for the key.
    """
    context = ctx or CheckContext()
    key_id = urllib.parse.quote(access_key, safe="")
    url = f"{SCALEWAY_API}/iam/v1alpha1/api-keys/{key_id}"
    try:
        response = context.http_get(url, {"X-Auth-Token": secret_key})
    except OSError as exc:
        return unreachable_check(SCALEWAY_LABEL, "Scaleway", exc)
    body = json_object(response.body)
    match response.status:
        case 200:
            return classify_reported_expiry(
                SCALEWAY_LABEL, body.get("expires_at"), context
            )
        case 401 if body.get("reason") == "expired":
            detail = "has expired; create a new key and update config.toml"
            return CredentialCheck(SCALEWAY_LABEL, CheckOutcome.REJECTED, detail)
        case 401:
            reason = body.get("reason") or body.get("message") or "unauthorized"
            detail = f"was rejected by Scaleway ({reason})"
            return CredentialCheck(SCALEWAY_LABEL, CheckOutcome.REJECTED, detail)
        case 403:
            detail = (
                "accepted, but expiry not checked; the key may not read IAM "
                "(grant it IAMReadOnly to check)"
            )
            return CredentialCheck(SCALEWAY_LABEL, CheckOutcome.UNVERIFIED, detail)
        case status:
            detail = f"not checked; Scaleway answered HTTP {status}"
            return CredentialCheck(SCALEWAY_LABEL, CheckOutcome.UNVERIFIED, detail)


def _cloudflare_succeeded(response: HttpResponse) -> bool:
    """Whether a Cloudflare API envelope reports success."""
    return (
        response.status == _HTTP_OK
        and json_object(response.body).get("success") is True
    )


def _cloudflare_error(response: HttpResponse) -> str:
    """Return the first error message in a Cloudflare envelope."""
    errors = json_object(response.body).get("errors")
    if isinstance(errors, list) and errors:
        message = json_object(errors[0]).get("message")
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
    if _cloudflare_refused(response):
        return CredentialCheck(
            CLOUDFLARE_LABEL,
            CheckOutcome.REJECTED,
            f"was rejected by Cloudflare ({_cloudflare_error(response)})",
        )
    return CredentialCheck(
        CLOUDFLARE_LABEL,
        CheckOutcome.UNVERIFIED,
        f"not checked; Cloudflare answered {_cloudflare_error(response)}",
    )


def _judge_cloudflare_token(
    response: HttpResponse, ctx: CheckContext
) -> CredentialCheck:
    """Classify the token a successful token-verify call describes.

    Only a status Cloudflare states rejects the token; a reply without one
    establishes nothing about it.
    """
    record = json_object(json_object(response.body).get("result"))
    status = record.get("status")
    if not isinstance(status, str) or not status.strip():
        detail = "accepted, but not checked; Cloudflare did not report its status"
        return CredentialCheck(CLOUDFLARE_LABEL, CheckOutcome.UNVERIFIED, detail)
    if status != "active":
        return CredentialCheck(
            CLOUDFLARE_LABEL,
            CheckOutcome.REJECTED,
            f"is {status}; create a new token and update config.toml",
        )
    return classify_reported_expiry(CLOUDFLARE_LABEL, record.get("expires_on"), ctx)


def _zone_account_id(zone: HttpResponse) -> str | None:
    """Return the ID of the account that owns a zone, as a zone read reports it."""
    result = json_object(json_object(zone.body).get("result"))
    account_id = json_object(result.get("account")).get("id")
    return account_id if isinstance(account_id, str) and account_id else None


def _check_account_owned_token(
    headers: cabc.Mapping[str, str], zone_id: str, ctx: CheckContext
) -> CredentialCheck:
    """Verify a token the user-token endpoint refused as account-owned.

    An account-owned token is verified under its account, which is found by
    reading the deploy's zone. A token that cannot read the zone it is meant
    to manage is useless to the deploy, so a refusal there is a rejection.
    """
    zone_path = urllib.parse.quote(zone_id, safe="")
    zone = ctx.http_get(f"{CLOUDFLARE_API}/zones/{zone_path}", headers)
    if not _cloudflare_succeeded(zone):
        return _cloudflare_failure(zone)
    account_id = _zone_account_id(zone)
    if account_id is None:
        detail = "accepted, but expiry not checked; the zone names no account"
        return CredentialCheck(CLOUDFLARE_LABEL, CheckOutcome.UNVERIFIED, detail)
    account_path = urllib.parse.quote(account_id, safe="")
    verify = ctx.http_get(
        f"{CLOUDFLARE_API}/accounts/{account_path}/tokens/verify", headers
    )
    if _cloudflare_succeeded(verify):
        return _judge_cloudflare_token(verify, ctx)
    detail = (
        "accepted, but expiry not checked; Cloudflare would not verify it "
        f"({_cloudflare_error(verify)})"
    )
    return CredentialCheck(CLOUDFLARE_LABEL, CheckOutcome.UNVERIFIED, detail)


def check_cloudflare_token(
    token: str, zone_id: str | None, ctx: CheckContext | None = None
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
    ctx : CheckContext or None, optional
        HTTP client, clock, and warning window; defaults to a live context.

    Returns
    -------
    CredentialCheck
        The verdict for the token.
    """
    context = ctx or CheckContext()
    headers = {"Authorization": f"Bearer {token}"}
    try:
        user = context.http_get(f"{CLOUDFLARE_API}/user/tokens/verify", headers)
        if _cloudflare_succeeded(user):
            return _judge_cloudflare_token(user, context)
        if not (zone_id and _cloudflare_refused(user)):
            return _cloudflare_failure(user)
        return _check_account_owned_token(headers, zone_id, context)
    except OSError as exc:
        return unreachable_check(CLOUDFLARE_LABEL, "Cloudflare", exc)


__all__ = [
    "CLOUDFLARE_API",
    "CLOUDFLARE_LABEL",
    "SCALEWAY_API",
    "SCALEWAY_LABEL",
    "check_cloudflare_token",
    "check_scaleway_key",
]
