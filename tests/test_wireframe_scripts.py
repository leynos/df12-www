"""Unit tests for the wireframe sub-site's asset scripts.

``scripts/build_wireframe_logo_assets.py`` keys the supplied logotype and
scales it to the published sizes, and ``scripts/import_wireframe_plates.py``
vendors the plate runtime and, under ``--check``, reports drift. Neither the
real logotype nor a ``wireframe-3js`` checkout is needed here: the logo test
draws a small synthetic master, and the plate test replaces the build step
with files written to a temporary directory.
"""

from __future__ import annotations

import sys
import typing as typ

import numpy as np
import pytest
from PIL import Image

from scripts import build_wireframe_logo_assets as logo
from scripts import import_wireframe_plates as plates

if typ.TYPE_CHECKING:
    from pathlib import Path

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


@pytest.fixture
def master(tmp_path: Path) -> Path:
    """Draw a synthetic logotype: a symbol, then a wordmark, on the ground."""
    pixels = np.zeros((300, 1000, 3), dtype=np.uint8)
    pixels[...] = GROUND
    pixels[100:200, 150:250] = BEAM  # the symbol, left of WORDMARK_FROM
    pixels[120:180, 650:900] = BEAM  # the wordmark, right of it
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
    """``--check`` exits non-zero and names the changed and missing files."""
    assert "posters/03.webp" in vendored
    (plates.DESTINATION / "posters" / "03.webp").write_text("edited\n", "utf-8")
    (plates.DESTINATION / "three-LICENSE.txt").unlink()
    with pytest.raises(SystemExit) as excinfo:
        plates.main()
    message = excinfo.value.code
    assert isinstance(message, str), "a mismatch must exit non-zero"
    assert "posters/03.webp" in message
    assert "three-LICENSE.txt" in message
    assert "wireframe-plate.js" not in message, "an unchanged file was reported"
