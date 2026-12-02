"""Offline tests for Wireframe plate import and poster rendering commands."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from scripts import import_wireframe_plates as plates
from scripts import render_wireframe_posters as posters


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


@pytest.mark.usefixtures("vendored")
def test_the_plate_check_passes_when_the_vendored_copy_matches(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``--check`` accepts a vendored copy identical to the build."""
    plates.main()
    assert "vendored plates match" in capsys.readouterr().out, (
        "matching vendored files were not accepted"
    )


def test_the_plate_check_names_each_differing_file(vendored: dict[str, Path]) -> None:
    """``--check`` names changed, missing and unexpected files."""
    assert "posters/03.webp" in vendored, "fixture lacks the poster to corrupt"
    (plates.DESTINATION / "posters" / "03.webp").write_text("edited\n", "utf-8")
    (plates.DESTINATION / "three-LICENSE.txt").unlink()
    (plates.DESTINATION / "posters" / "stale.webp").touch()
    with pytest.raises(SystemExit) as excinfo:
        plates.main()
    message = excinfo.value.code
    assert isinstance(message, str), "a mismatch must exit non-zero"
    assert "posters/03.webp" in message, "changed poster was not reported"
    assert "three-LICENSE.txt" in message, "missing licence was not reported"
    assert "posters/stale.webp" in message, "unexpected poster was not reported"
    assert "wireframe-plate.js" not in message, "an unchanged file was reported"


def test_precomputed_plate_comparison_never_runs_a_build(
    vendored: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The byte comparison consumes built files without invoking tools."""

    def refuse_build(*_args: object) -> None:
        """Fail if comparison tries to rebuild the source."""
        pytest.fail("precomputed comparison invoked the build")

    monkeypatch.setattr(plates, "_build", refuse_build)
    assert plates._differences(vendored, plates._provenance(vendored)) == [], (
        "precomputed matching files were reported as drift"
    )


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
    assert built == tmp_path / "dist" / "wireframe-plate.js", (
        "the injected build returned the wrong module path"
    )
    assert [args[0][0] for args in calls] == [
        "/fake/git",
        "/fake/tar",
        "/fake/git",
        "/fake/make",
    ], "the injected build ran an unexpected command sequence"
    assert calls[1][1] == b"archive", "the archive was not piped to tar"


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
    assert "posters/03.webp" in str(excinfo.value), "missing poster was not reported"
    assert "three-LICENSE.txt" in str(excinfo.value), "missing licence was not reported"
    assert "wireframe-plate.js" in str(excinfo.value), "missing module was not reported"
    assert existing.read_bytes() == b"previous build", "the old vendor copy was changed"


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
    assert excinfo.value.stdout == "out", "stdout was lost from the typed error"
    assert excinfo.value.stderr == "bad", "stderr was lost from the typed error"


@pytest.mark.usefixtures("vendored")
def test_plate_cli_reports_a_typed_build_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The CLI prints subprocess details and exits nonzero on build failure."""

    def fail_build(_source: Path, _scratch: Path) -> dict[str, Path]:
        """Simulate a failed process behind the build helper."""
        message = "make build exited 2"
        raise plates.PlateBuildError(message, "build output\n", "failed\n")

    monkeypatch.setattr(plates, "_build", fail_build)
    with pytest.raises(SystemExit, match="make build exited 2"):
        plates.main()
    assert capsys.readouterr().err == "build output\nfailed\n", (
        "the CLI did not print the captured process output"
    )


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
    assert posters._render(8080, "10") == WEBP_BYTES, "the exported WebP bytes changed"
    calls = _browser_calls(browser_log)
    assert [call[:3] for call in calls] == [
        ["--session", posters.SESSION, "open"],
        ["--session", posters.SESSION, "eval"],
    ], "the browser did not open and evaluate the plate"
    assert calls[0][3] == "http://127.0.0.1:8080/poster-stage.html?plate=10", (
        "the browser opened the wrong plate URL"
    )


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
    ), "the injected browser response was not returned"
    assert calls == [["/fake/browser", "--session", posters.SESSION, "close"]], (
        "the injected browser ran an unexpected command"
    )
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
    assert rendered == expected, "the renderer ignored the requested plate IDs"
    assert sorted(path.stem for path in poster_build.iterdir()) == sorted(expected), (
        "the generated poster names differ from the requested plate IDs"
    )


def test_the_browser_session_is_closed_when_rendering_fails(
    poster_build: Path, browser_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused still still closes the agent-browser session it opened."""
    monkeypatch.setenv("FAKE_AGENT_BROWSER_EXPORT", PNG_STILL)
    monkeypatch.setattr(sys, "argv", ["render", "../wireframe-3js", "10", "11"])
    with pytest.raises(SystemExit, match="did not export a WebP still"):
        posters.main()
    calls = _browser_calls(browser_log)
    assert ["--session", posters.SESSION, "eval"] in [call[:3] for call in calls], (
        "the browser never attempted to export the plate"
    )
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
