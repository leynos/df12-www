"""Unit tests for the wireframe sub-site's asset scripts.

``scripts/build_wireframe_logo_assets.py`` keys the supplied logotype and
scales it to the published sizes, ``scripts/import_wireframe_plates.py``
vendors the plate runtime and, under ``--check``, reports drift, and
``scripts/render_wireframe_posters.py`` renders the posters of the plates the
local patches redraw. Neither the real logotype, a ``wireframe-3js`` checkout,
a browser, nor a GPU is needed here: the logo tests draw a small synthetic
master, the plate test replaces the build step with files written to a
temporary directory, and the poster tests put a fake ``agent-browser`` first
on ``PATH``.
"""

from __future__ import annotations

import base64
import dataclasses as dc
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import typing as typ
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from scripts import build_wireframe_logo_assets as logo
from scripts import import_wireframe_plates as plates
from scripts import render_wireframe_posters as posters

if typ.TYPE_CHECKING:
    import collections.abc as cabc

#: The width each published logo asset is scaled to, by file name.
LOGO_WIDTHS = {
    "lockup-1600.webp": 1600,
    "lockup-800.webp": 800,
    "lockup-480.webp": 480,
    "wordmark-1400.webp": 1400,
    "wordmark-700.webp": 700,
    "symbol-192.webp": 192,
    "favicon-32.png": 32,
    "favicon-48.png": 48,
    "apple-touch-icon.png": 180,
}

#: The master's near-black green ground, as the script describes it.
GROUND = (0, 4, 0)
#: A beam colour, bright enough to be fully lit once keyed.
BEAM = (255, 255, 255)
#: The channels of an RGBA pixel, and the alpha of a fully opaque one.
RGBA_CHANNELS = 4
OPAQUE = 255
#: The synthetic master's beams, as (left, top, right, bottom) boxes: the
#: symbol left of ``WORDMARK_FROM`` and the wordmark right of it.
SYMBOL_BEAM = (150, 100, 250, 200)
WORDMARK_BEAM = (650, 120, 900, 180)
#: The margin the script pads the lockup and wordmark crops by.
CROP_PAD = 40
#: The canvas colour the favicon and touch icon are composited onto.
TILE_GROUND = (3, 14, 12)
#: The tolerance, in published pixels, for where a scaled beam lands.
SCALE_SLACK = 3


@pytest.fixture
def master(tmp_path: Path) -> Path:
    """Draw a synthetic logotype: a symbol, then a wordmark, on the ground."""
    pixels = np.zeros((300, 1000, 3), dtype=np.uint8)
    pixels[...] = GROUND
    for left, top, right, bottom in (SYMBOL_BEAM, WORDMARK_BEAM):
        pixels[top:bottom, left:right] = BEAM
    path = tmp_path / "logotype.png"
    Image.fromarray(pixels, "RGB").save(path)
    return path


def test_the_logo_build_keys_the_ground_and_scales_each_asset(master: Path) -> None:
    """Near-black becomes transparent, beams stay opaque, and widths hold."""
    assets = logo.build(master)
    assert {name: image.width for name, image in assets.items()} == LOGO_WIDTHS
    symbol = np.asarray(assets["symbol-192.webp"].convert("RGBA"))
    assert symbol.shape[2] == RGBA_CHANNELS, "the symbol must carry an alpha channel"
    corners = [symbol[0, 0], symbol[0, -1], symbol[-1, 0], symbol[-1, -1]]
    assert all(pixel[3] == 0 for pixel in corners), "the ground was not keyed out"
    centre = symbol[symbol.shape[0] // 2, symbol.shape[1] // 2]
    assert centre[3] == OPAQUE, "a lit beam lost its opacity"


def _padded_size(box: tuple[int, int, int, int]) -> tuple[int, int]:
    """Return the size of ``box`` once padded by ``CROP_PAD`` on every side."""
    left, top, right, bottom = box
    return right - left + 2 * CROP_PAD, bottom - top + 2 * CROP_PAD


def test_the_wordmark_is_cut_from_the_padded_box_around_its_beams(
    master: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wordmark is its own beams padded by 40 pixels, then feathered.

    The script bounds the lit pixels right of ``WORDMARK_FROM``, pads that box
    by 40 pixels, and feathers the crop; the lockup is the padded box around
    every beam. The crops reaching ``_feathered`` must have exactly those
    sizes, and the published wordmark must hold its beam where the padding
    puts it, scaled to the published width.
    """
    feathered: list[tuple[int, int]] = []
    original = logo._feathered

    def spy(image: Image.Image) -> Image.Image:
        """Record the size of each crop the build feathers."""
        feathered.append(image.size)
        return original(image)

    monkeypatch.setattr(logo, "_feathered", spy)
    assets = logo.build(master)
    beams = (SYMBOL_BEAM, WORDMARK_BEAM)
    everything = (
        min(box[0] for box in beams),
        min(box[1] for box in beams),
        max(box[2] for box in beams),
        max(box[3] for box in beams),
    )
    crop_width, crop_height = _padded_size(WORDMARK_BEAM)
    assert sorted(feathered) == sorted(
        [_padded_size(everything), (crop_width, crop_height)]
    ), "the lockup and wordmark crops must both be padded and feathered"

    wordmark = assets["wordmark-1400.webp"]
    scale = wordmark.width / crop_width
    assert wordmark.size == (1400, round(crop_height * scale))
    alpha = np.asarray(wordmark.convert("RGBA"))[..., 3]
    ys, xs = np.nonzero(alpha > OPAQUE // 2)
    left, top, right, bottom = WORDMARK_BEAM
    expected = (
        CROP_PAD * scale,
        CROP_PAD * scale,
        (CROP_PAD + right - left) * scale,
        (CROP_PAD + bottom - top) * scale,
    )
    found = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    assert all(
        abs(got - want) <= SCALE_SLACK
        for got, want in zip(found, expected, strict=True)
    ), f"the wordmark's beam sits at {found}, expected about {expected}"


def test_feathering_ramps_the_alpha_to_nothing_at_every_edge() -> None:
    """An opaque crop fades smoothly to transparent over ``FEATHER`` pixels."""
    opaque = Image.new("RGBA", (240, 200), (*BEAM, OPAQUE))
    alpha = np.asarray(logo._feathered(opaque))[..., 3].astype(int)
    for edge in (alpha[0], alpha[-1], alpha[:, 0], alpha[:, -1]):
        assert not edge.any(), "a crop edge kept some of its alpha"
    row = alpha[alpha.shape[0] // 2]
    ramp = row[: logo.FEATHER + 1]
    assert (np.diff(ramp) >= 0).all(), "the feather does not rise monotonically"
    partial = ramp[(ramp > 0) & (ramp < OPAQUE)]
    assert len(set(partial)) > logo.FEATHER // 2, "the edge is a step, not a ramp"
    assert (row[logo.FEATHER : -logo.FEATHER] == OPAQUE).all()
    assert (row == row[::-1]).all(), "the two edges are feathered differently"


def test_the_favicon_and_touch_icon_sit_on_the_canvas_ground(master: Path) -> None:
    """The tab icons are opaque, on the canvas colour, with the symbol lit."""
    assets = logo.build(master)
    for name in ("favicon-32.png", "favicon-48.png", "apple-touch-icon.png"):
        image = assets[name]
        pixels = np.asarray(image.convert("RGBA"))
        assert (pixels[..., 3] == OPAQUE).all(), f"{name} is not opaque"
        corners = [pixels[0, 0], pixels[0, -1], pixels[-1, 0], pixels[-1, -1]]
        assert all(tuple(pixel[:3]) == TILE_GROUND for pixel in corners), (
            f"{name} is not composited onto the canvas colour"
        )
        centre = pixels[image.height // 2, image.width // 2]
        assert centre[:3].max() > OPAQUE // 2, f"{name} lost the symbol's beam"
    assert assets["apple-touch-icon.png"].mode == "RGB"


@pytest.fixture
def vendored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Stand in for a fresh build, and vendor a copy that matches it."""
    built = tmp_path / "built"
    files = {
        "wireframe-plate.js": built / "wireframe-plate.js",
        "three-LICENSE.txt": built / "three-LICENSE.txt",
        "posters/03.webp": built / "posters" / "03.webp",
    }
    for name, path in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"built {name}\n", encoding="utf-8")
    patches = tmp_path / "patches"
    (patches / "posters").mkdir(parents=True)
    destination = tmp_path / "vendor"
    monkeypatch.setattr(plates, "PATCHES", patches)
    monkeypatch.setattr(plates, "OVERRIDES", patches / "posters")
    monkeypatch.setattr(plates, "DESTINATION", destination)
    monkeypatch.setattr(plates, "_build", lambda _source, _scratch: files)
    plates._write(files, plates._provenance(files))
    monkeypatch.setattr(
        sys, "argv", ["import_wireframe_plates.py", str(tmp_path), "--check"]
    )
    return files


def test_the_plate_check_passes_when_the_vendored_copy_matches(
    vendored: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """``--check`` accepts a vendored copy identical to the build."""
    assert vendored
    plates.main()
    assert "vendored plates match" in capsys.readouterr().out


def test_the_plate_check_names_each_differing_file(vendored: dict[str, Path]) -> None:
    """``--check`` names changed, missing and unexpected files."""
    assert "posters/03.webp" in vendored
    (plates.DESTINATION / "posters" / "03.webp").write_text("edited\n", "utf-8")
    (plates.DESTINATION / "three-LICENSE.txt").unlink()
    (plates.DESTINATION / "posters" / "stale.webp").touch()
    with pytest.raises(SystemExit) as excinfo:
        plates.main()
    message = excinfo.value.code
    assert isinstance(message, str), "a mismatch must exit non-zero"
    assert "posters/03.webp" in message
    assert "three-LICENSE.txt" in message
    assert "posters/stale.webp" in message
    assert "wireframe-plate.js" not in message, "an unchanged file was reported"


def test_precomputed_plate_comparison_never_runs_a_build(
    vendored: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The byte comparison consumes built files without invoking tools."""

    def refuse_build(*_args: object) -> None:
        """Fail if comparison tries to rebuild the source."""
        pytest.fail("precomputed comparison invoked the build")

    monkeypatch.setattr(plates, "_build", refuse_build)
    assert plates._differences(vendored, plates._provenance(vendored)) == []


def test_build_sources_accepts_a_runner_and_tool_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The library build can expose its commands without starting processes."""
    calls: list[tuple[list[str], bytes | None]] = []
    patches = tmp_path / "patches"
    patches.mkdir()
    (patches / "one.patch").write_text("patch", encoding="utf-8")
    monkeypatch.setattr(plates, "PATCHES", patches)

    def runner(argv: list[str], _cwd: Path, stdin: bytes | None) -> bytes:
        """Record the command and fake a pinned archive."""
        calls.append((argv, stdin))
        return b"archive" if "archive" in argv else b""

    built = plates.build_sources(
        tmp_path,
        tmp_path,
        runner=runner,
        tool_lookup=lambda name: f"/fake/{name}",
    )
    assert built == tmp_path / "dist" / "wireframe-plate.js"
    assert [args[0][0] for args in calls] == [
        "/fake/git",
        "/fake/tar",
        "/fake/git",
        "/fake/make",
    ]
    assert calls[1][1] == b"archive"


@pytest.mark.parametrize("directory_exists", [False, True], ids=["missing", "empty"])
def test_build_refuses_to_run_without_patches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, directory_exists: bool
) -> None:
    """An absent or empty patch directory stops the import before export."""
    patch_directory = tmp_path / "patches"
    if directory_exists:
        patch_directory.mkdir()
    monkeypatch.setattr(plates, "PATCHES", patch_directory)

    def refuse_tool(name: str) -> str:
        """Fail if the build attempts to resolve a tool."""
        pytest.fail(f"looked up {name} before checking the patches")

    with pytest.raises(plates.PlateBuildError, match="no plate patches found"):
        plates.build_sources(tmp_path, tmp_path, tool_lookup=refuse_tool)


def test_import_keeps_the_vendored_copy_when_built_files_are_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An incomplete build is reported before any vendored file is replaced."""
    destination = tmp_path / "vendor"
    destination.mkdir()
    existing = destination / "wireframe-plate.js"
    existing.write_bytes(b"previous build")
    monkeypatch.setattr(plates, "DESTINATION", destination)
    monkeypatch.setattr(plates, "OVERRIDES", tmp_path / "overrides")
    monkeypatch.setattr(plates, "POSTERS", ("03",))
    monkeypatch.setattr(
        plates, "build_sources", lambda _source, scratch: scratch / existing.name
    )
    monkeypatch.setattr(sys, "argv", ["import", str(tmp_path)])
    with pytest.raises(SystemExit, match="missing built plate files") as excinfo:
        plates.main()
    assert "posters/03.webp" in str(excinfo.value)
    assert "three-LICENSE.txt" in str(excinfo.value)
    assert "wireframe-plate.js" in str(excinfo.value)
    assert existing.read_bytes() == b"previous build"


def test_plate_tool_and_process_failures_are_typed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Library callers receive a build error rather than process exit."""
    monkeypatch.setattr(plates.shutil, "which", lambda _name: None)
    with pytest.raises(plates.PlateBuildError, match="git is not on PATH"):
        plates._tool("git")
    failed = subprocess.CompletedProcess(["git"], 3, b"out", b"bad")
    monkeypatch.setattr(plates.subprocess, "run", lambda *_args, **_kwargs: failed)
    with pytest.raises(plates.PlateBuildError, match="git exited 3") as excinfo:
        plates._run(["git"], Path())
    assert excinfo.value.stdout == "out"
    assert excinfo.value.stderr == "bad"


def test_plate_cli_reports_a_typed_build_failure(
    vendored: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The CLI prints subprocess details and exits nonzero on build failure."""
    assert vendored

    def fail_build(_source: Path, _scratch: Path) -> dict[str, Path]:
        """Simulate a failed process behind the build helper."""
        message = "make build exited 2"
        raise plates.PlateBuildError(message, "build output\n", "failed\n")

    monkeypatch.setattr(plates, "_build", fail_build)
    with pytest.raises(SystemExit, match="make build exited 2"):
        plates.main()
    assert capsys.readouterr().err == "build output\nfailed\n"


#: A stand-in for agent-browser: it logs each argv and answers ``eval`` with
#: whatever data URL the test puts in ``FAKE_AGENT_BROWSER_EXPORT``.
FAKE_AGENT_BROWSER = """
import json, os, sys
argv = sys.argv[1:]
with open(os.environ["FAKE_AGENT_BROWSER_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(argv) + "\\n")
if "eval" in argv:
    print(json.dumps(os.environ["FAKE_AGENT_BROWSER_EXPORT"]))
"""
#: Data URLs the fake can export: a PNG the script must refuse, and a WebP.
PNG_STILL = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n").decode()
WEBP_BYTES = b"RIFF\x00\x00\x00\x00WEBPVP8 "
WEBP_STILL = "data:image/webp;base64," + base64.b64encode(WEBP_BYTES).decode()


@pytest.fixture
def browser_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a fake ``agent-browser`` first on ``PATH`` and return its argv log."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tool = bin_dir / "agent-browser"
    tool.write_text(f"#!{sys.executable}\n{FAKE_AGENT_BROWSER}", encoding="utf-8")
    tool.chmod(0o755)
    log = tmp_path / "agent-browser.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_AGENT_BROWSER_LOG", str(log))
    monkeypatch.setenv("FAKE_AGENT_BROWSER_EXPORT", WEBP_STILL)
    return log


def _browser_calls(log: Path) -> list[list[str]]:
    """Return each argv the fake agent-browser was run with, in order."""
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text("utf-8").splitlines()]


@pytest.fixture
def poster_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Replace the plate build with an empty dist; return the poster directory."""

    def build_sources(_source: Path, scratch: Path) -> Path:
        """Stand in for building wireframe-3js with the local patches."""
        dist = scratch / "dist"
        dist.mkdir()
        return dist / "wireframe-plate.js"

    output = tmp_path / "posters"
    monkeypatch.setattr(posters.plates, "build_sources", build_sources)
    monkeypatch.setattr(posters, "OUTPUT", output)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return output


def test_render_returns_the_webp_still_the_browser_exports(browser_log: Path) -> None:
    """A WebP data URL from the browser decodes to the still's bytes."""
    assert posters._render(8080, "10") == WEBP_BYTES
    calls = _browser_calls(browser_log)
    assert [call[:3] for call in calls] == [
        ["--session", posters.SESSION, "open"],
        ["--session", posters.SESSION, "eval"],
    ]
    assert calls[0][3] == "http://127.0.0.1:8080/poster-stage.html?plate=10"


def test_browser_tool_and_runner_can_be_injected() -> None:
    """A library caller can run browser commands without ambient tool lookup."""
    calls: list[list[str]] = []

    def runner(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """Record a browser command and supply a successful response."""
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "ready\n", "")

    assert (
        posters._browser(
            "close", tool_lookup=lambda _name: "/fake/browser", runner=runner
        )
        == "ready"
    )
    assert calls == [["/fake/browser", "--session", posters.SESSION, "close"]]
    with pytest.raises(posters.PosterRenderError, match="not on PATH"):
        posters._browser("close", tool_lookup=lambda _name: None, runner=runner)


def test_render_refuses_a_still_that_is_not_webp(
    browser_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A browser that exports anything but WebP stops the run with an error."""
    monkeypatch.setenv("FAKE_AGENT_BROWSER_EXPORT", PNG_STILL)
    with pytest.raises(
        posters.PosterRenderError, match="plate 10 did not export a WebP still"
    ):
        posters._render(8080, "10")
    assert _browser_calls(browser_log), "the fake agent-browser was never run"


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        pytest.param([], list(posters.PATCHED), id="default-is-patched"),
        pytest.param(["28", "03"], ["28", "03"], id="positional-ids-replace"),
    ],
)
def test_positional_plate_ids_replace_the_patched_default(
    poster_build: Path,
    monkeypatch: pytest.MonkeyPatch,
    requested: list[str],
    expected: list[str],
) -> None:
    """Plate IDs on the command line are rendered instead of ``PATCHED``."""
    rendered: list[str] = []

    def render(_port: int, plate: str) -> bytes:
        """Record the plate and return a placeholder still."""
        rendered.append(plate)
        return WEBP_BYTES

    monkeypatch.setattr(posters, "_render", render)
    monkeypatch.setattr(posters, "_browser", lambda *_argv: "")
    monkeypatch.setattr(sys, "argv", ["render", "../wireframe-3js", *requested])
    posters.main()
    assert rendered == expected
    assert sorted(path.stem for path in poster_build.iterdir()) == sorted(expected)


def test_the_browser_session_is_closed_when_rendering_fails(
    poster_build: Path, browser_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused still still closes the agent-browser session it opened."""
    monkeypatch.setenv("FAKE_AGENT_BROWSER_EXPORT", PNG_STILL)
    monkeypatch.setattr(sys, "argv", ["render", "../wireframe-3js", "10", "11"])
    with pytest.raises(SystemExit, match="did not export a WebP still"):
        posters.main()
    calls = _browser_calls(browser_log)
    assert ["--session", posters.SESSION, "eval"] in [call[:3] for call in calls]
    assert calls[-1] == ["--session", posters.SESSION, "close"], (
        "the session was left open after a failed render"
    )
    assert not list(poster_build.glob("*.webp")), "a refused still was written"


def test_failed_browser_cleanup_preserves_the_setup_failure(
    poster_build: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed setup still closes the session and reports the original error."""
    calls: list[tuple[str, ...]] = []

    def failing_browser(*argv: str) -> str:
        """Fail both the media setup and the subsequent close."""
        calls.append(argv)
        if argv[0] == "close":
            message = "cleanup failed"
            raise posters.PosterRenderError(message)
        if argv[:2] == ("set", "media"):
            message = "media setup failed"
            raise posters.PosterRenderError(message)
        return ""

    monkeypatch.setattr(posters, "_browser", failing_browser)
    monkeypatch.setattr(sys, "argv", ["render", "../wireframe-3js", "10"])
    with pytest.raises(SystemExit, match="media setup failed"):
        posters.main()
    assert calls[-1] == ("close",), "the session was left open after failed setup"
    assert not list(poster_build.glob("*.webp")), "setup failure generated a poster"


@dc.dataclass(frozen=True)
class Hunk:
    """One hunk of a unified diff: its section header and prefixed lines."""

    header: str
    lines: list[str]

    def side(self, prefixes: str) -> list[str]:
        """Return the hunk's lines whose prefix is in ``prefixes``, unprefixed."""
        return [line[1:] for line in self.lines if line[:1] in prefixes]


HUNK_HEADER = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@ ?(.*)$")


def _hunks(patch: Path) -> dict[str, list[Hunk]]:
    """Return each file's hunks in a unified diff, keyed by the new path.

    Hunk bodies are consumed by the line counts in each ``@@`` header, so a
    removed line that happens to start with ``--`` is not mistaken for a file
    header.
    """
    files: dict[str, list[Hunk]] = {}
    lines = iter(patch.read_text(encoding="utf-8").splitlines())
    current = ""
    for line in lines:
        if line.startswith("+++ "):
            current = line[4:].removeprefix("b/")
            continue
        match = HUNK_HEADER.match(line)
        if match is None:
            continue
        old, new = (int(count or 1) for count in match.group(1, 2))
        body = _hunk_body(lines, old, new)
        files.setdefault(current, []).append(Hunk(match.group(3), body))
    return files


def _hunk_body(lines: cabc.Iterator[str], old: int, new: int) -> list[str]:
    """Consume one hunk: ``old`` removed or context lines, ``new`` added or context."""
    body: list[str] = []
    while old or new:
        text = next(lines)
        if not text.startswith("\\"):
            body.append(text)
            old -= text[:1] in " -"
            new -= text[:1] in " +"
    return body


#: The pinned source binds each exported scene builder to its plates in code
#: the patches do not carry, so the binding is restated here. A patch to a
#: builder missing from this table fails the test below until it is added.
SCENE_BUILDERS = {"corridor": {"09"}, "complexityDiagram": {"28"}}
#: Files whose changes alter the runtime or the catalogue's text, not any
#: scene's drawing, so they never make a poster wrong.
NON_SCENE_FILES = {"src/catalog.js", "src/renderer.js", "src/wireframe-plate.js"}
#: The instrument scenes, one ``NN() {`` method each in ``src/plates.js``.
SCENE_START = re.compile(r"^ {4}(\d+)\(\) \{$")
SCENE_END = "    },"
#: The original scene-table migration changes shared helpers outside scene
#: bodies. Only those reviewed changes are exempt from scene attribution.
STRUCTURAL_SCENE_EDITS = (
    "e24bfe2ff9a0bff0fd6bc5dd96b18069df0785cb685b86054e5e9e418054d1b4"
)


def _contains_run(haystack: list[str], needle: list[str]) -> bool:
    """Return whether ``needle`` occurs as a contiguous run in ``haystack``."""
    width = len(needle)
    return any(
        haystack[i : i + width] == needle for i in range(len(haystack) - width + 1)
    )


def _scene_bodies(lines: list[str]) -> cabc.Iterator[tuple[str, list[str], range]]:
    """Yield each complete scene's plate ID, body, and span in ``lines``."""
    for index, line in enumerate(lines):
        if match := SCENE_START.match(line):
            try:
                end = lines.index(SCENE_END, index)
            except ValueError as error:
                message = f"scene {match.group(1)} has no closing delimiter in its hunk"
                raise AssertionError(message) from error
            body = [text.strip() for text in lines[index + 1 : end]]
            yield f"{int(match.group(1)):02d}", body, range(index, end + 1)


def _changed_outside_scenes(hunk: Hunk, side: str, spans: list[range]) -> list[str]:
    """Return changed lines no complete scene in this hunk can explain."""
    position = 0
    outside = []
    for line in hunk.lines:
        if line[:1] in f" {side}":
            if line.startswith(side) and not any(position in span for span in spans):
                outside.append(line)
            position += 1
    return outside


def _scene_hunk_edits(hunk: Hunk) -> list[str]:
    """Require complete scenes and return changed lines outside their spans."""
    after = [span for _, _, span in _scene_bodies(hunk.side(" +"))]
    assert after, (
        "src/plates.js has a partial or unattributable scene hunk; "
        "inspect the full source and update the poster inventory"
    )
    before = [span for _, _, span in _scene_bodies(hunk.side(" -"))]
    return _changed_outside_scenes(hunk, "+", after) + _changed_outside_scenes(
        hunk, "-", before
    )


def _verify_scene_structure(hunks: list[Hunk], patch: Path | None) -> None:
    """Reject changes outside complete scenes unless they match the migration."""
    outside = [line for hunk in hunks for line in _scene_hunk_edits(hunk)]
    approved_structure = (
        patch is not None
        and patch.name == "diagram-plates.patch"
        and hashlib.sha256("\n".join(outside).encode()).hexdigest()
        == STRUCTURAL_SCENE_EDITS
    )
    assert not outside or approved_structure, (
        "src/plates.js edits fall outside complete scene bodies; "
        f"inspect the full source and update the poster inventory: {outside[:3]}"
    )


def _redrawn_instrument_scenes(
    hunks: list[Hunk], *, patch: Path | None = None
) -> set[str]:
    """Return the instrument scenes whose bodies are new rather than moved."""
    _verify_scene_structure(hunks, patch)
    before = [line.strip() for hunk in hunks for line in hunk.side(" -")]
    after = [line for hunk in hunks for line in hunk.side(" +")]
    return {
        plate
        for plate, body, _ in _scene_bodies(after)
        if not _contains_run(before, body)
    }


def test_partial_scene_hunks_require_explicit_inventory_review() -> None:
    """A colour-only hunk cannot silently pass without a scene attribution."""
    with pytest.raises(AssertionError, match="partial or unattributable"):
        _redrawn_instrument_scenes(
            [
                Hunk(
                    "",
                    ["     d.circle(0, 0, C.blue);", "+    d.circle(0, 0, C.green);"],
                )
            ]
        )
    with pytest.raises(AssertionError, match="no closing delimiter"):
        _redrawn_instrument_scenes([Hunk("", ["+    10() {", "+      title('x');"])])
    with pytest.raises(AssertionError, match="outside complete scene bodies"):
        _redrawn_instrument_scenes(
            [
                Hunk(
                    "",
                    [
                        "+    10() {",
                        "+      title('x');",
                        "+    },",
                        "+      d.circle(0, 0, C.green);",
                    ],
                )
            ]
        )


def _builders_named(hunks: list[Hunk]) -> set[str]:
    """Return the exported functions named in the hunks' section headers."""
    names = (re.match(r"export function (\w+)\(", hunk.header) for hunk in hunks)
    return {name.group(1) for name in names if name}


def test_patched_names_exactly_the_plates_the_patches_redraw_or_add() -> None:
    """``PATCHED`` is derived from what the patches under wireframe-plates/ draw.

    Two kinds of hunk change what a plate looks like. In ``src/plates.js`` the
    instrument plates are ``NN() {`` methods of one ``scenes`` table; a method
    is redrawn or new unless its whole body already appears, line for line, in
    the removed and context text — plate 06 is only moved into the table, so
    its source poster stays right. A hunk without a complete scene refuses
    classification until its poster inventory is reviewed. In other files a section
    header names the exported builder it falls in, mapped to plates by
    ``SCENE_BUILDERS``; a helper hunk (``chassis`` above ``label``) counts
    through the builder the same patch names. Catalogue, renderer, and element
    changes are runtime or text, not drawing, and any other file fails the
    test so that a new kind of patch is classified deliberately.
    """
    derived: set[str] = set()
    for patch in sorted(plates.PATCHES.glob("*.patch")):
        for path, hunks in _hunks(patch).items():
            if path in NON_SCENE_FILES:
                continue
            if path == "src/plates.js":
                derived |= _redrawn_instrument_scenes(hunks, patch=patch)
                continue
            builders = _builders_named(hunks)
            assert builders, f"{patch.name}: no exported builder named in {path}"
            unmapped = builders - SCENE_BUILDERS.keys()
            assert not unmapped, f"{patch.name}: map {sorted(unmapped)} to plates"
            for builder in builders:
                derived |= SCENE_BUILDERS[builder]
    assert len(set(posters.PATCHED)) == len(posters.PATCHED), "PATCHED repeats a plate"
    assert set(posters.PATCHED) == derived
    assert derived <= set(plates.POSTERS), "a patched plate is not published"
