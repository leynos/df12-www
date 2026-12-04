"""Stand-ins for the credential issuers' HTTP APIs.

:class:`FakeHttp` is an injectable ``HttpGet``: a test hands it to an
issuer check as an argument, to the stack in a
:class:`~df12_pages.deploy._preflight.CheckContext`, or through a
:class:`~df12_pages.deploy.CredentialSource`. The tests that
need the real client, :func:`df12_pages.deploy._preflight.urllib_get`, patch
``urllib.request.urlopen`` with a :class:`FakeIssuers` instead, so that
everything above the socket runs as it does in a deploy: the request is
built, an error status arrives as :class:`urllib.error.HTTPError`, and the
body is read and decoded.
"""

from __future__ import annotations

import email.message
import io
import json
import typing as typ
import urllib.error
import urllib.request

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from types import TracebackType

    import pytest

    from df12_pages.deploy._http import HttpResponse

_FIRST_ERROR_STATUS = 400


class FakeHttp:
    """Serve canned responses by URL and record the requests made."""

    def __init__(self, responses: cabc.Mapping[str, HttpResponse | OSError]) -> None:
        """Store the canned responses, keyed by URL."""
        self.responses = dict(responses)
        self.requests: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, headers: cabc.Mapping[str, str]) -> HttpResponse:
        """Return the canned response for *url*, raising it if it is an error."""
        self.requests.append((url, dict(headers)))
        response = self.responses[url]
        if isinstance(response, OSError):
            raise response
        return response


#: A reply the fake serves: a status and raw body, or an exception to raise.
type Reply = tuple[int, bytes] | BaseException


def json_reply(status: int, body: object) -> tuple[int, bytes]:
    """Return a reply carrying *body* encoded as JSON."""
    return status, json.dumps(body).encode()


class _Body(io.BytesIO):
    """A response body whose ``read`` raises *failure* instead, when one is set."""

    def __init__(self, raw: bytes, failure: BaseException | None = None) -> None:
        """Hold *raw*, and the exception ``read`` raises in its place."""
        super().__init__(raw)
        self.failure = failure

    def read(self, size: int | None = -1) -> bytes:
        """Return the body, or raise the configured failure."""
        if self.failure is not None:
            raise self.failure
        return super().read(size)


class _Response:
    """The context manager ``urlopen`` returns for a successful status."""

    def __init__(self, status: int, body: _Body) -> None:
        """Hold the status and body served."""
        self.status = status
        self._body = body

    def __enter__(self) -> _Response:
        """Return the response itself, as ``http.client.HTTPResponse`` does."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the body."""
        self._body.close()

    def read(self) -> bytes:
        """Return the whole body."""
        return self._body.read()


class FakeIssuers:
    """Serve canned replies by URL in place of ``urlopen``, recording requests.

    Attributes
    ----------
    replies : dict[str, Reply]
        What each URL answers.
    read_failures : dict[str, BaseException]
        An exception raised when the body served for a URL is read, standing
        for a truncated reply.
    requests : list[tuple[str, dict[str, str], float | None]]
        Each request's URL, headers as ``urllib`` normalises them, and timeout.
    """

    def __init__(
        self,
        replies: cabc.Mapping[str, Reply],
        read_failures: cabc.Mapping[str, BaseException] | None = None,
    ) -> None:
        """Store the replies and any body-read failures, keyed by URL."""
        self.replies = dict(replies)
        self.read_failures = dict(read_failures or {})
        self.requests: list[tuple[str, dict[str, str], float | None]] = []

    def __call__(
        self, request: urllib.request.Request, timeout: float | None = None
    ) -> _Response:
        """Answer *request* as the issuer would, raising an error status."""
        url = request.full_url
        self.requests.append((url, dict(request.header_items()), timeout))
        reply = self.replies[url]
        if isinstance(reply, BaseException):
            raise reply
        status, raw = reply
        body = _Body(raw, self.read_failures.get(url))
        if status >= _FIRST_ERROR_STATUS:
            headers = email.message.Message()
            raise urllib.error.HTTPError(url, status, "error", headers, body)
        return _Response(status, body)

    def install(self, monkeypatch: pytest.MonkeyPatch) -> FakeIssuers:
        """Patch ``urllib.request.urlopen`` to this fake and return it."""
        monkeypatch.setattr(urllib.request, "urlopen", self)
        return self
