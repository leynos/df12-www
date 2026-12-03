"""Credential pre-flight checks for the deploy pipeline.

Before ``pages init|plan|apply`` hands credentials to the ``aws`` CLI and
OpenTofu, this module asks each issuing service whether the credential is
still good and when it expires. An expired key otherwise surfaces late and
obliquely: an expired Scaleway key makes the backend ``head-bucket`` check
fail with a bare ``403 Forbidden``, and a revoked Cloudflare token fails
part-way through a plan.

Each check returns a :class:`CredentialCheck` rather than raising, so that a
caller can report every credential in one pass. Only a credential the issuer
positively rejects is fatal; a check that cannot reach the service, or a key
that may not read its own metadata, is reported as unverified and left for
the real command to judge.

The HTTP client is injectable, so the checks run offline under test.
"""

from __future__ import annotations

import dataclasses as dc
import datetime as dt
import enum
import http.client
import json
import typing as typ
import urllib.error
import urllib.parse
import urllib.request

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from ._backend import BackendConfig
    from ._credentials import CredentialSet

SCALEWAY_API = "https://api.scaleway.com"
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4"

#: How far ahead an approaching expiry is reported as a warning.
DEFAULT_WARN_WITHIN = dt.timedelta(days=30)

_HTTP_TIMEOUT_SECONDS = 15
_HTTP_OK = 200
#: Statuses with which Cloudflare refuses a token; any other failure is
#: Cloudflare failing to answer, which says nothing about the token.
_CLOUDFLARE_REFUSALS = frozenset({400, 401, 403})

SCALEWAY_LABEL = "Scaleway API key"
SCALEWAY_BACKEND_LABEL = "Scaleway API key for the state backend"
CLOUDFLARE_LABEL = "Cloudflare API token"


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


@dc.dataclass(frozen=True, slots=True)
class HttpResponse:
    """A status code and decoded JSON body, ``None`` when the body is not JSON."""

    status: int
    body: typ.Any = None


class HttpGet(typ.Protocol):
    """Perform an HTTP GET; raise :class:`OSError` when the service is unreachable."""

    def __call__(self, url: str, headers: cabc.Mapping[str, str]) -> HttpResponse:
        """Fetch *url* with *headers* and return the response."""
        ...


def urllib_get(url: str, headers: cabc.Mapping[str, str]) -> HttpResponse:
    """Fetch *url* with :mod:`urllib`, returning error statuses rather than raising.

    Parameters
    ----------
    url : str
        An ``https`` URL on one of the credential issuers' APIs.
    headers : Mapping[str, str]
        Request headers, carrying the credential under test.

    Returns
    -------
    HttpResponse
        The status code and the JSON body, or ``None`` for a non-JSON body.

    Raises
    ------
    OSError
        If the service cannot be reached, the request times out, or the reply
        is not well-formed HTTP, such as a garbled status line or a truncated
        body.
    """
    request = urllib.request.Request(url, headers=dict(headers))  # noqa: S310 -- callers pass fixed https API URLs
    try:
        with urllib.request.urlopen(request, timeout=_HTTP_TIMEOUT_SECONDS) as reply:  # noqa: S310 -- fixed https API URLs
            return HttpResponse(reply.status, _decode_json(reply.read()))
    except urllib.error.HTTPError as exc:
        return HttpResponse(exc.code, _decode_json(_read_error_body(exc)))
    except http.client.HTTPException as exc:
        raise _malformed_reply(exc) from exc


def _read_error_body(exc: urllib.error.HTTPError) -> bytes:
    """Read an error reply's body, raising a malformed one as :class:`OSError`."""
    try:
        return exc.read()
    except http.client.HTTPException as read_exc:
        raise _malformed_reply(read_exc) from read_exc


def _malformed_reply(exc: http.client.HTTPException) -> OSError:
    """Return the transport error that stands for a malformed HTTP reply."""
    msg = f"malformed HTTP reply ({type(exc).__name__})"
    return OSError(msg)


def _decode_json(raw: bytes) -> typ.Any:  # noqa: ANN401 -- arbitrary JSON document
    """Decode *raw* as JSON, returning ``None`` when it is not JSON."""
    try:
        return json.loads(raw)
    except ValueError:
        return None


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


def _as_mapping(value: object) -> dict[str, typ.Any]:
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


def _classify_reported_expiry(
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


def _unreachable(credential: str, service: str, exc: OSError) -> CredentialCheck:
    """Report a check that could not reach its service."""
    return CredentialCheck(
        credential,
        CheckOutcome.UNVERIFIED,
        f"not checked; the {service} API could not be reached ({exc})",
    )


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
        return _unreachable(SCALEWAY_LABEL, "Scaleway", exc)
    body = _as_mapping(response.body)
    match response.status:
        case 200:
            return _classify_reported_expiry(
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
        and _as_mapping(response.body).get("success") is True
    )


def _cloudflare_error(response: HttpResponse) -> str:
    """Return the first error message in a Cloudflare envelope."""
    errors = _as_mapping(response.body).get("errors")
    if isinstance(errors, list) and errors:
        message = _as_mapping(errors[0]).get("message")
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
    record = _as_mapping(_as_mapping(response.body).get("result"))
    status = record.get("status")
    if not isinstance(status, str) or not status:
        detail = "accepted, but not checked; Cloudflare did not report its status"
        return CredentialCheck(CLOUDFLARE_LABEL, CheckOutcome.UNVERIFIED, detail)
    if status != "active":
        return CredentialCheck(
            CLOUDFLARE_LABEL,
            CheckOutcome.REJECTED,
            f"is {status}; create a new token and update config.toml",
        )
    return _classify_reported_expiry(CLOUDFLARE_LABEL, record.get("expires_on"), ctx)


def _zone_account_id(zone: HttpResponse) -> str | None:
    """Return the ID of the account that owns a zone, as a zone read reports it."""
    result = _as_mapping(_as_mapping(zone.body).get("result"))
    account_id = _as_mapping(result.get("account")).get("id")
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
        return _unreachable(CLOUDFLARE_LABEL, "Cloudflare", exc)


def _deploys_to_scaleway(site: cabc.Mapping[str, typ.Any]) -> bool:
    """Whether the site's ``cloud_provider`` is Scaleway; OpenTofu defaults to AWS."""
    return str(site.get("cloud_provider") or "aws").strip().lower() == "scaleway"


type _KeyPair = tuple[object, object]


def _provider_key(creds: CredentialSet, site: cabc.Mapping[str, typ.Any]) -> _KeyPair:
    """Return the Scaleway key the tfvars will carry: ``[site]``'s first."""
    return (
        site.get("scaleway_access_key", creds.scw_access_key),
        site.get("scaleway_secret_key", creds.scw_secret_key),
    )


def _scaleway_keys(
    creds: CredentialSet,
    site: cabc.Mapping[str, typ.Any],
    backend: BackendConfig | None,
) -> list[tuple[str, _KeyPair]]:
    """Name each distinct Scaleway key the deploy will use, provider's first.

    The provider authenticates with the key the tfvars carry, and a state
    backend in Scaleway Object Storage with the AWS-style pair; when the two
    are the same key it is checked once.
    """
    keys: list[tuple[str, _KeyPair]] = []
    if _deploys_to_scaleway(site):
        keys.append((SCALEWAY_LABEL, _provider_key(creds, site)))
    if backend is not None and backend.on_scaleway:
        backend_key = (creds.aws_access_key_id, creds.aws_secret_access_key)
        if backend_key not in [key for _, key in keys]:
            keys.append((SCALEWAY_BACKEND_LABEL, backend_key))
    return keys


def _scaleway_checks(
    creds: CredentialSet,
    site: cabc.Mapping[str, typ.Any],
    backend: BackendConfig | None,
    ctx: CheckContext,
) -> list[CredentialCheck]:
    """Check each Scaleway key the deploy will use that is fully configured."""
    return [
        dc.replace(check_scaleway_key(str(access), str(secret), ctx), credential=label)
        for label, (access, secret) in _scaleway_keys(creds, site, backend)
        if access and secret
    ]


def _cloudflare_check(
    creds: CredentialSet, site: cabc.Mapping[str, typ.Any], ctx: CheckContext
) -> CredentialCheck:
    """Check the Cloudflare token the tfvars will carry: ``[site]``'s first."""
    token = site.get("cloudflare_api_token") or creds.cloudflare_api_token
    if not token:
        return CredentialCheck(
            CLOUDFLARE_LABEL, CheckOutcome.UNVERIFIED, "not configured"
        )
    zone_id = site.get("cloudflare_zone_id")
    return check_cloudflare_token(str(token), str(zone_id) if zone_id else None, ctx)


def check_credentials(
    creds: CredentialSet,
    site: cabc.Mapping[str, typ.Any],
    ctx: CheckContext | None = None,
    *,
    backend: BackendConfig | None = None,
) -> list[CredentialCheck]:
    """Check every deploy credential that has an issuer able to report on it.

    Each credential checked is the one the deploy will use. The provider's
    Scaleway key is checked when the site deploys to Scaleway: the
    ``[site]`` table's ``scaleway_access_key`` and ``scaleway_secret_key``,
    when it sets them, and otherwise the resolved pair. The backend's
    AWS-style pair is checked as a Scaleway key when the state lives in
    Scaleway Object Storage, unless it is the provider's key. The Cloudflare
    token is the ``[site]`` table's, when it sets one, and otherwise the
    resolved credential.

    Parameters
    ----------
    creds : CredentialSet
        Resolved credentials, after fallbacks.
    site : Mapping[str, Any]
        The ``[site]`` table of ``config.toml``.
    ctx : CheckContext or None, optional
        HTTP client, clock, and warning window; defaults to a live context.
    backend : BackendConfig or None, optional
        The resolved state backend; without it, no backend key is checked.

    Returns
    -------
    list[CredentialCheck]
        One check per credential, in a stable order.
    """
    context = ctx or CheckContext()
    checks = _scaleway_checks(creds, site, backend, context)
    checks.append(_cloudflare_check(creds, site, context))
    return checks


__all__ = [
    "CLOUDFLARE_API",
    "CLOUDFLARE_LABEL",
    "DEFAULT_WARN_WITHIN",
    "SCALEWAY_API",
    "SCALEWAY_BACKEND_LABEL",
    "SCALEWAY_LABEL",
    "CheckContext",
    "CheckOutcome",
    "CredentialCheck",
    "HttpGet",
    "HttpResponse",
    "check_cloudflare_token",
    "check_credentials",
    "check_scaleway_key",
    "classify_expiry",
    "urllib_get",
]
