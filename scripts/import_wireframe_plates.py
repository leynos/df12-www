"""Vendor the wireframe plate runtime and posters from a pinned source.

The plates are Three.js scenes from ``leynos/wireframe-3js``. This script
exports the pinned commit from a local checkout into a scratch directory,
applies the site's local patches from ``scripts/wireframe-plates/``, builds
the self-contained ES module with the source's own ``make build`` (``npm ci``
against its committed lockfile, then esbuild), and copies the module, the
posters the site uses, and the Three.js licence into
``src/static/wireframe/assets/vendor/plates/``. Where a patch redraws or adds
a scene, the source's poster no longer shows it, so the still rendered by
``scripts/render_wireframe_posters.py`` into ``scripts/wireframe-plates/
posters/`` replaces it.

It also writes ``PROVENANCE.txt`` beside them: the pin, each patch's SHA-256,
and each vendored file's SHA-256. A build test reads that record, so a file
changed by hand, or a poster the catalogue names but nobody imported, fails
the suite.

Run it from the repository root::

    make wireframe-plates WIREFRAME_3JS_SOURCE=../wireframe-3js

``--check`` rebuilds into the scratch directory and compares the result with
the vendored files instead of writing them.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import typing as typ
from pathlib import Path

if typ.TYPE_CHECKING:
    import collections.abc as cabc

PIN = "57be19c6183be36f5d4b811d31ea29bae3fdf251"
REPOSITORY = "https://github.com/leynos/wireframe-3js"
# The plates the sub-site shows. Their captions and roles live in
# templates/wireframe/data/plates.jinja; a test holds the two together.
POSTERS = (
    "03", "04", "06", "07", "08", "09", "10", "11", "12",
    "13", "15", "16", "17", "18", "21", "22", "25", "26",
    "27", "28", "29", "30", "31", "32", "33",
)  # fmt: skip
PATCHES = Path("scripts/wireframe-plates")
OVERRIDES = PATCHES / "posters"
DESTINATION = Path("src/static/wireframe/assets/vendor/plates")


class PlateBuildError(RuntimeError):
    """A required tool or source build failed before vendoring could finish."""

    def __init__(self, message: str, stdout: str = "", stderr: str = "") -> None:
        """Keep subprocess output for the command-line error report."""
        super().__init__(message)
        self.stdout = stdout
        self.stderr = stderr


def _sha256(path: Path) -> str:
    """Return the hex SHA-256 of a file's bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(argv: list[str], cwd: Path, stdin: bytes | None = None) -> bytes:
    """Run a fixed command, failing loudly with its output if it fails."""
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv built in this module
            argv, cwd=cwd, input=stdin, capture_output=True, check=False
        )
    except OSError as error:
        message = f"{' '.join(argv)} could not run: {error}"
        raise PlateBuildError(message) from error
    if completed.returncode != 0:
        message = f"{' '.join(argv)} exited {completed.returncode}"
        raise PlateBuildError(
            message,
            completed.stdout.decode(errors="replace"),
            completed.stderr.decode(errors="replace"),
        )
    return completed.stdout


def _tool(name: str) -> str:
    """Return the absolute path of a required executable."""
    found = shutil.which(name)
    if found is None:
        message = f"{name} is not on PATH"
        raise PlateBuildError(message)
    return found


def build_sources(
    source: Path,
    scratch: Path,
    *,
    runner: cabc.Callable[[list[str], Path, bytes | None], bytes] = _run,
    tool_lookup: cabc.Callable[[str], str] = _tool,
) -> Path:
    """Export, patch, and build the pinned source in ``scratch``.

    Parameters
    ----------
    source : Path
        Local checkout containing the pinned commit.
    scratch : Path
        Disposable directory for the exported source and build output.
    runner : Callable
        Command runner; defaults to the subprocess-backed runner.
    tool_lookup : Callable
        Resolver for ``git``, ``tar``, and ``make`` executables.

    Returns
    -------
    Path
        Built ES module in ``scratch/dist``.

    Raises
    ------
    PlateBuildError
        A required tool or patch is absent, or an export, patch, or build
        command fails.
    """
    patch_directory = PATCHES.resolve()
    patches = sorted(path for path in patch_directory.glob("*.patch") if path.is_file())
    if not patches:
        message = f"no plate patches found in {patch_directory}"
        raise PlateBuildError(message)
    git, tar, make = (tool_lookup(name) for name in ("git", "tar", "make"))
    archive = runner([git, "-C", str(source.resolve()), "archive", PIN], scratch, None)
    runner([tar, "-x"], scratch, archive)
    for patch in patches:
        runner([git, "apply", "--verbose", str(patch)], scratch, None)
    runner([make, "build"], scratch, None)
    return scratch / "dist" / "wireframe-plate.js"


def _poster(scratch: Path, plate: str) -> Path:
    """Return the site's rendered still for a plate, or else the source's."""
    rendered = OVERRIDES / f"{plate}.webp"
    return (
        rendered
        if rendered.is_file()
        else scratch / "dist" / "posters" / f"{plate}.webp"
    )


def _module_header() -> bytes:
    """Describe the generated runtime without changing its compiled body."""
    return (
        "/**\n"
        " * @file Vendored Three.js <wireframe-plate> custom element and scenes.\n"
        " *\n"
        f" * Generated from {REPOSITORY} at {PIN}, after\n"
        " * scripts/wireframe-plates/*.patch. Do not edit this bundle.\n"
        " * src/static/wireframe/assets/js/plates.ts loads it on demand and\n"
        " * mounts the element beside the page's HTML poster and caption.\n"
        " * Inputs: plate (scene ID), paused, low-glow, allow-motion (explicit\n"
        " * reduced-motion opt-in), tempo (0-2), approach and warp (0-1).\n"
        " * Outputs: data-state (scanning, stable, paused, still, fallback,\n"
        " * context-lost) and a plate-state event for each state change.\n"
        " */\n"
    ).encode()


def _build(source: Path, scratch: Path) -> dict[str, Path]:
    """Build the pin; map each vendored name to its file."""
    files = {"wireframe-plate.js": build_sources(source, scratch)}
    files["three-LICENSE.txt"] = scratch / "node_modules" / "three" / "LICENSE"
    for plate in POSTERS:
        files[f"posters/{plate}.webp"] = _poster(scratch, plate)
    missing = sorted(name for name, path in files.items() if not path.is_file())
    if missing:
        message = f"missing built plate files: {', '.join(missing)}"
        raise PlateBuildError(message)
    module = files["wireframe-plate.js"]
    module.write_bytes(_module_header() + module.read_bytes())
    return files


def _provenance(files: dict[str, Path]) -> str:
    """Render the provenance record for the built files."""
    lines = [
        "# Generated by scripts/import_wireframe_plates.py. Do not edit.",
        f"source {REPOSITORY}",
        f"commit {PIN}",
    ]
    lines += [
        f"patch {_sha256(patch)} {patch.as_posix()}"
        for patch in sorted(PATCHES.glob("*.patch"))
    ]
    lines += [
        f"poster {_sha256(still)} {still.as_posix()}"
        for still in sorted(OVERRIDES.glob("*.webp"))
    ]
    lines += [f"file {_sha256(path)} {name}" for name, path in sorted(files.items())]
    return "\n".join(lines) + "\n"


def _differences(files: dict[str, Path], record: str) -> list[str]:
    """List changed, missing or unexpected files in the vendored copy."""
    drift = [
        name
        for name, built in sorted(files.items())
        if not (DESTINATION / name).is_file()
        or _sha256(DESTINATION / name) != _sha256(built)
    ]
    recorded = DESTINATION / "PROVENANCE.txt"
    if not recorded.is_file() or recorded.read_text(encoding="utf-8") != record:
        drift.append("PROVENANCE.txt")
    expected = files.keys() | {"PROVENANCE.txt"}
    actual = {
        path.relative_to(DESTINATION).as_posix()
        for path in DESTINATION.rglob("*")
        if not path.is_dir()
    }
    drift.extend(sorted(actual - expected))
    return drift


def _write(files: dict[str, Path], record: str) -> None:
    """Replace the vendored directory with the freshly built files."""
    if DESTINATION.exists():
        shutil.rmtree(DESTINATION)
    for name, built in files.items():
        target = DESTINATION / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(built, target)
    (DESTINATION / "PROVENANCE.txt").write_text(record, encoding="utf-8")


def main() -> None:
    """Build the pinned plates and vendor them, or check the vendored copy."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="a wireframe-3js checkout")
    parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "export and apply patches in scratch, run npm ci and build "
            "(may use network), then compare vendored bytes"
        ),
    )
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="wireframe-plates-") as name:
            scratch = Path(name)
            files = _build(args.source, scratch)
            record = _provenance(files)
            if args.check:
                drift = _differences(files, record)
                if drift:
                    message = f"vendored plates differ from {PIN[:7]}: {drift}"
                    raise SystemExit(message)
                print(f"vendored plates match {PIN[:7]}")
                return
            _write(files, record)
    except PlateBuildError as error:
        sys.stderr.write(error.stdout)
        sys.stderr.write(error.stderr)
        raise SystemExit(str(error)) from error
    print(f"vendored {len(files)} files from {PIN[:7]} into {DESTINATION}")


if __name__ == "__main__":
    main()
