"""The HTTP client the credential checks ask the issuers through.

:func:`urllib_get` returns every reply, error statuses included, as an
:class:`HttpResponse`, so that a check can tell an issuer's refusal from an
issuer that cannot be asked. It raises :class:`OSError`, and only that, when
the issuer cannot be reached or its reply is not well-formed HTTP. Checks
take any :class:`HttpGet`, so tests can answer for the issuers.
"""

from __future__ import annotations

import dataclasses as dc
import http.client
import json
import typing as typ
import urllib.error
import urllib.request

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_HTTP_TIMEOUT_SECONDS = 15
_UNSENDABLE_REQUEST = "request could not be sent; a header value is not valid"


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
        If the service cannot be reached, the request times out, the reply
        is not well-formed HTTP, such as a garbled status line or a truncated
        body, or a header cannot be sent. The last never quotes the header,
        which carries a credential.
    """
    try:
        request = urllib.request.Request(url, headers=dict(headers))  # noqa: S310 -- callers pass fixed https API URLs
        with urllib.request.urlopen(request, timeout=_HTTP_TIMEOUT_SECONDS) as reply:  # noqa: S310 -- fixed https API URLs
            return HttpResponse(reply.status, _decode_json(reply.read()))
    except urllib.error.HTTPError as exc:
        return HttpResponse(exc.code, _decode_json(_read_error_body(exc)))
    except http.client.HTTPException as exc:
        raise _malformed_reply(exc) from exc
    except ValueError:
        # http.client quotes an illegal header value whole, and the value is
        # a credential. Raising outside the handler leaves the replacement
        # with neither a cause nor a context that could carry it.
        pass
    raise OSError(_UNSENDABLE_REQUEST)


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


__all__ = ["HttpGet", "HttpResponse", "urllib_get"]
