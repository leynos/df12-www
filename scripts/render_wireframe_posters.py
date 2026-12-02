"""Render poster stills for plates the site has patched or added.

The pinned wireframe-3js source ships a poster for each of its plates, but a
poster is a picture of the scene, so a local patch that redraws a scene makes
its source poster wrong. This script renders the replacement the way the
source's README describes: the plate at rest under reduced motion, normal
glow, a 929 x 494 canvas at device pixel ratio 1, exported as WebP.

It builds the pinned source with the local patches (reusing
``import_wireframe_plates``), serves the build on a loopback port, and drives
``agent-browser``. The stills land in ``scripts/wireframe-plates/posters/``,
where the importer copies them over the source's posters and records their
digests. Rendering depends on the local GPU stack, so the stills are
committed rather than rebuilt by ``--check``.

Run it from the repository root::

    make wireframe-posters WIREFRAME_3JS_SOURCE=../wireframe-3js
"""

from __future__ import annotations

import argparse
import base64
import binascii
import contextlib
import functools
import http.server
import json
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import typing as typ
from pathlib import Path

from scripts import import_wireframe_plates as plates

if typ.TYPE_CHECKING:
    import collections.abc as cabc

# The plates whose scenes the local patches change or add.
PATCHED = ("09", "10", "11", "15", "17", "21", "28", "31", "32", "33")
OUTPUT = plates.PATCHES / "posters"
SESSION = "wireframe-posters"
STAGE = """<!doctype html>
<meta charset="utf-8">
<style>html,body{margin:0;background:#040911}</style>
<wireframe-plate id="display" style="width:929px;height:494px"></wireframe-plate>
<script type="module">
import "./wireframe-plate.js";
const plate = document.querySelector("#display");
plate.setAttribute("plate", new URLSearchParams(location.search).get("plate"));
</script>
"""
EXPORT = """(async () => {
  const plate = document.querySelector("#display");
  for (let i = 0; i < 200 && plate.dataset.state !== "still"; i++)
    await new Promise((r) => setTimeout(r, 50));
  plate.renderer.draw(0, 1.02, true, Infinity);
  return plate.shadowRoot.querySelector("canvas").toDataURL("image/webp", 0.95);
})()"""


class PosterRenderError(RuntimeError):
    """A browser command or still export failed while rendering a plate."""


class _Quiet(http.server.SimpleHTTPRequestHandler):
    """Serve files without logging each request."""

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Discard the request log."""


@contextlib.contextmanager
def _serve(root: Path) -> cabc.Iterator[int]:
    """Serve ``root`` on a free loopback port for the life of the block."""
    handler = functools.partial(_Quiet, directory=str(root))
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()


def _browser(
    *argv: str,
    tool_lookup: cabc.Callable[[str], str | None] = shutil.which,
    runner: cabc.Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Run one agent-browser command in this script's session."""
    tool = tool_lookup("agent-browser")
    if tool is None:
        message = "agent-browser is not on PATH"
        raise PosterRenderError(message)
    try:
        completed = runner(
            [tool, "--session", SESSION, *argv],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        message = f"agent-browser {argv[0]} could not run: {error}"
        raise PosterRenderError(message) from error
    if completed.returncode != 0:
        message = f"agent-browser {argv[0]} failed: {completed.stderr.strip()}"
        raise PosterRenderError(message)
    return completed.stdout.strip()


def _render(port: int, plate: str) -> bytes:
    """Return the WebP still of one plate from the served build."""
    _browser("open", f"http://127.0.0.1:{port}/poster-stage.html?plate={plate}")
    raw = _browser("eval", EXPORT)
    try:
        url = json.loads(raw) if raw.startswith('"') else raw
    except json.JSONDecodeError as error:
        message = f"plate {plate} returned an invalid browser export"
        raise PosterRenderError(message) from error
    prefix = "data:image/webp;base64,"
    if not isinstance(url, str) or not url.startswith(prefix):
        message = f"plate {plate} did not export a WebP still"
        raise PosterRenderError(message)
    try:
        return base64.b64decode(url.removeprefix(prefix), validate=True)
    except binascii.Error as error:
        message = f"plate {plate} returned invalid WebP data"
        raise PosterRenderError(message) from error


def main() -> None:
    """Build the patched plates and render each patched plate's poster."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="a wireframe-3js checkout")
    parser.add_argument("plates", nargs="*", default=PATCHED, help="plate IDs")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="wireframe-posters-") as name:
            scratch = Path(name)
            built = plates.build_sources(args.source, scratch)
            dist = built.parent
            (dist / "poster-stage.html").write_text(STAGE, encoding="utf-8")
            OUTPUT.mkdir(parents=True, exist_ok=True)
            with _serve(dist) as port:
                try:
                    _browser("set", "viewport", "1440", "1000")
                    _browser("set", "media", "dark", "reduced-motion")
                    for plate in args.plates:
                        (OUTPUT / f"{plate}.webp").write_bytes(_render(port, plate))
                        print(f"rendered plate {plate}")
                finally:
                    failure = sys.exception()
                    try:
                        _browser("close")
                    except PosterRenderError:
                        if failure is None:
                            raise
    except (plates.PlateBuildError, PosterRenderError) as error:
        if isinstance(error, plates.PlateBuildError):
            sys.stderr.write(error.stdout)
            sys.stderr.write(error.stderr)
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
