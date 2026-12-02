"""Synthetic logotype tests for the Wireframe asset builder."""

from __future__ import annotations

import typing as typ

import numpy as np
import pytest
from PIL import Image

from scripts import build_wireframe_logo_assets as logo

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
