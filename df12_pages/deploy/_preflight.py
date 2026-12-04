"""Credential pre-flight checks for the deploy pipeline.

Before ``pages init|plan|apply`` hands credentials to the ``aws`` CLI and
OpenTofu, the pre-flight asks each issuing service whether the credential is
still good and when it expires. An expired key otherwise surfaces late and
obliquely: an expired Scaleway key makes the backend ``head-bucket`` check
fail with a bare ``403 Forbidden``, and a revoked Cloudflare token fails
part-way through a plan.

This module decides which credentials a deploy uses, and so which to check:
:func:`check_credentials` is its entry point. The work is split by reason to
change:

* :mod:`._http` is the HTTP client, injectable so the checks run offline.
* :mod:`._verdicts` holds the four verdicts and the expiry policy.
* :mod:`._issuers` speaks Scaleway IAM's and Cloudflare's protocols.
* :mod:`._report` words the checks for the operator.

:func:`live_check_context` is where the live HTTP client is chosen; nothing
beneath this module defaults one.

The names a caller needs from all four are exported here.
"""

from __future__ import annotations

import dataclasses as dc
import typing as typ

from ._http import HttpGet, HttpResponse, urllib_get
from ._issuers import (
    CLOUDFLARE,
    CLOUDFLARE_API,
    CLOUDFLARE_LABEL,
    SCALEWAY_API,
    SCALEWAY_LABEL,
    check_cloudflare_token,
    check_scaleway_key,
)
from ._verdicts import (
    DEFAULT_WARN_WITHIN,
    CheckContext,
    CheckOutcome,
    CheckReason,
    CredentialCheck,
    classify_expiry,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from ._backend import BackendConfig
    from ._credentials import CredentialSet

SCALEWAY_BACKEND_LABEL = "Scaleway API key for the state backend"


def live_check_context() -> CheckContext:
    """Return the context a real deploy checks with: the live client, now."""
    return CheckContext(http_get=urllib_get)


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
    """Check the Cloudflare token the tfvars will carry: ``[site]``'s first.

    The tfvars keep a ``[site]`` value whenever the key is present, even an
    empty one, so the same presence rule chooses the token checked here.
    """
    token = site.get("cloudflare_api_token", creds.cloudflare_api_token)
    if not token:
        return CredentialCheck(CLOUDFLARE_LABEL, CLOUDFLARE, CheckReason.NOT_CONFIGURED)
    zone_id = site.get("cloudflare_zone_id")
    return check_cloudflare_token(str(token), str(zone_id) if zone_id else None, ctx)


def check_credentials(
    creds: CredentialSet,
    site: cabc.Mapping[str, typ.Any],
    ctx: CheckContext,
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
    token is the ``[site]`` table's, when the table has the key, and
    otherwise the resolved credential.

    Parameters
    ----------
    creds : CredentialSet
        Resolved credentials, after fallbacks.
    site : Mapping[str, Any]
        The ``[site]`` table of ``config.toml``.
    ctx : CheckContext
        HTTP client, clock, and warning window; see
        :func:`live_check_context` for a deploy's.
    backend : BackendConfig or None, optional
        The resolved state backend; without it, no backend key is checked.

    Returns
    -------
    list[CredentialCheck]
        One check per credential, in a stable order.
    """
    checks = _scaleway_checks(creds, site, backend, ctx)
    checks.append(_cloudflare_check(creds, site, ctx))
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
    "CheckReason",
    "CredentialCheck",
    "HttpGet",
    "HttpResponse",
    "check_cloudflare_token",
    "check_credentials",
    "check_scaleway_key",
    "classify_expiry",
    "live_check_context",
    "urllib_get",
]
