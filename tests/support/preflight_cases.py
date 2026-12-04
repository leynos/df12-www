"""Shared cases for the credential pre-flight's unit tests.

The fixed clock, the issuers' URLs, and builders for the replies Scaleway
IAM and Cloudflare send, used by ``tests/test_deploy_verdicts.py``,
``tests/test_deploy_issuers.py`` and ``tests/test_deploy_preflight.py``.
"""

from __future__ import annotations

import datetime as dt
import typing as typ

from df12_pages.deploy import _preflight as preflight
from df12_pages.deploy._preflight import HttpResponse
from df12_pages.deploy._report import describe_check
from tests.support.issuer_http import FakeHttp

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


def issuer_ctx(http: FakeHttp) -> preflight.CheckContext:
    """Return a check context that serves *http* and reads the fixed clock."""
    return preflight.CheckContext(http, POLICY)


def describe_line(check: preflight.CredentialCheck) -> str:
    """Return the operator's one-line report for *check*, as of :data:`NOW`."""
    return describe_check(check, now=NOW)


def detail_of(check: preflight.CredentialCheck) -> str:
    """Return what the report says after the credential's name."""
    return describe_line(check).split(": ", 1)[1]


def scw_record(access_key: str = "SCWKEY", **fields: object) -> HttpResponse:
    """Build Scaleway IAM's record for an API key, with no expiry unless given."""
    return HttpResponse(200, {"access_key": access_key, "expires_at": None, **fields})


def cf_active(expires_on: str | None = None) -> HttpResponse:
    """Build a successful Cloudflare token-verify envelope."""
    result: dict[str, typ.Any] = {"id": "tok", "status": "active"}
    if expires_on is not None:
        result["expires_on"] = expires_on
    return HttpResponse(200, {"success": True, "errors": [], "result": result})


def check_scaleway_with(response: HttpResponse | OSError) -> preflight.CredentialCheck:
    """Run the Scaleway check against a single canned response."""
    http = FakeHttp({SCW_KEY_URL: response})
    return preflight.check_scaleway_key("SCWKEY", "secret", http, POLICY)
