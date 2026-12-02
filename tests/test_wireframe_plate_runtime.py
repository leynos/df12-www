"""Browser checks for the scroll-response attributes of the vendored plates.

``scripts/wireframe-plates/scroll-response.patch`` gives the pinned
``<wireframe-plate>`` element three attributes a host page can tie to the
reader's scroll position: ``tempo`` scales the scene clock, and ``approach``
and ``warp`` move the camera and bend the glass. These tests drive the real
vendored runtime in the headless browser's software WebGL, on the home
page's hero plate, which the page itself does not drive, and read the
element's own ``clock`` and its renderer's ``approach`` and ``warp`` back.

The runtime advances its clock only on frames it draws, at most thirty a
second, so every measurement spans whole seconds rather than single frames.
"""

from __future__ import annotations

import json
import math
import time
import typing as typ

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from tests.support.weaver_browser import _evaluate

if typ.TYPE_CHECKING:
    import collections.abc as cabc

pytestmark = pytest.mark.playwright

DESKTOP = 1440
HEIGHT = 900
SCAN_SECONDS = 3.2

# The hero plate's live element, which the home page mounts on load.
HERO = "document.querySelector('[data-wf-plate=\"27\"] wireframe-plate')"

# Press the hero plate's playback button, as a visitor would.
HERO_PLAY = (
    "document.querySelector('[data-wf-plate=\"27\"] [data-wf-plate-play]').click()"
)

# A plate the renderer is drawing and animating.
PLAYING = ("scanning", "stable")

# How long each clock measurement runs, in milliseconds.
SPAN_MS = 1500

# The least a measurement span at tempo 1 must move the clock, in seconds:
# a third of the span, well clear of a held clock's zero.
MOVING = SPAN_MS / 1000 / 3
TICK_SECONDS = 0.125


def _open_home(drive: cabc.Callable[..., str], served: str) -> None:
    """Load the home page at desktop width, sizing the viewport first."""
    drive("set", "viewport", str(DESKTOP), str(HEIGHT))
    drive("open", f"{served}/wireframe/")


def _await_hero(drive: cabc.Callable[..., str]) -> str:
    """Wait up to 20 seconds for the hero to animate; return its last state."""
    deadline = time.monotonic() + 20
    while True:
        state = _evaluate(
            drive,
            f"JSON.stringify((({HERO}) || {{dataset: {{}}}}).dataset.state || null)",
        )
        if state in PLAYING or time.monotonic() > deadline:
            return state
        drive("wait", "250")


def _clock(drive: cabc.Callable[..., str]) -> float:
    """Return the hero element's scene clock, in seconds."""
    return float(_evaluate(drive, f"JSON.stringify({HERO}.clock)"))


def _advance(drive: cabc.Callable[..., str], tempo: str | None) -> float:
    """Set the hero's tempo, or remove it, and return how far its clock moves."""
    if tempo is None:
        drive("eval", f"{HERO}.removeAttribute('tempo')")
    else:
        drive("eval", f"{HERO}.setAttribute('tempo', '{tempo}')")
    drive("wait", "200")
    start = _clock(drive)
    drive("wait", str(SPAN_MS))
    return _clock(drive) - start


@pytest.mark.timeout(300)
def test_tempo_scales_the_scene_clock(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Tempo 0 holds the clock, and tempo 2 runs it faster than the default."""
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the hero never started"
    assert _advance(drive, "0") == 0, "tempo 0 still advanced the clock"
    normal = _advance(drive, None)
    double = _advance(drive, "2")
    assert normal > 0, "the default tempo did not advance the clock"
    assert double > 1.5 * normal, f"tempo 2 ran at {double:.2f}s against {normal:.2f}s"


@pytest.mark.timeout(300)
def test_scroll_updates_do_not_hold_the_clock_still(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Setting tempo on every animation frame, as scrolling does, keeps time."""
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the hero never started"
    # Alternate two spellings of one tempo so every frame is a real change.
    drive(
        "eval",
        f"""(() => {{
  const plate = {HERO};
  let flip = false;
  const update = () => {{
    flip = !flip;
    plate.setAttribute('tempo', flip ? '1' : '1.0');
    window.__wfScroll = requestAnimationFrame(update);
  }};
  update();
}})()""",
    )
    try:
        start = _clock(drive)
        drive("wait", str(SPAN_MS))
        moved = _clock(drive) - start
    finally:
        drive("eval", "cancelAnimationFrame(window.__wfScroll)")
    assert moved > MOVING, f"the clock moved {moved:.2f}s in {SPAN_MS}ms of updates"


@pytest.mark.timeout(300)
def test_resizing_preserves_playback_and_redraws_a_paused_plate(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """A run of resizes keeps time, and a paused plate redraws on resize."""
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the hero never started"
    drive(
        "eval",
        f"""(() => {{
  const plate = {HERO};
  let flip = false;
  const resize = () => {{
    flip = !flip;
    plate.style.width = flip ? '480px' : '481px';
    window.__wfResize = requestAnimationFrame(resize);
  }};
  resize();
}})()""",
    )
    try:
        start = _clock(drive)
        drive("wait", str(SPAN_MS))
        moved = _clock(drive) - start
    finally:
        drive("eval", "cancelAnimationFrame(window.__wfResize)")
    assert moved > MOVING, f"the clock moved {moved:.2f}s in {SPAN_MS}ms of resizes"

    drive("eval", f"{HERO}.setAttribute('paused', '')")
    drive("wait", "200")
    before = int(
        _evaluate(drive, f"JSON.stringify({HERO}.renderer.gpu.domElement.width)")
    )
    drive("eval", f"{HERO}.style.width = '400px'")
    drive("wait", "300")
    after = int(
        _evaluate(drive, f"JSON.stringify({HERO}.renderer.gpu.domElement.width)")
    )
    assert after != before, "the paused renderer did not resize its drawing buffer"


@pytest.mark.timeout(300)
def test_resize_waits_until_a_frame_can_draw(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """A throttled tick leaves the drawing buffer intact until it can redraw."""
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the hero never started"
    skipped, drawn = _evaluate(
        drive,
        f"""JSON.stringify((() => {{
  const plate = {HERO};
  cancelAnimationFrame(plate.frame);
  plate.frame = 0;
  const renderer = plate.renderer;
  const originalSize = renderer.size;
  const originalDraw = renderer.draw;
  let sizes = 0, draws = 0;
  renderer.size = (...args) => {{
    sizes++;
    return originalSize.apply(renderer, args);
  }};
  renderer.draw = (...args) => {{
    draws++;
    return originalDraw.apply(renderer, args);
  }};
  const now = performance.now();
  plate.last = now;
  plate.resized = true;
  plate.tick(now + 5);
  const skipped = [sizes, draws, plate.resized];
  cancelAnimationFrame(plate.frame);
  plate.frame = 0;
  plate.tick(now + 40);
  const drawn = [sizes, draws, plate.resized];
  renderer.size = originalSize;
  renderer.draw = originalDraw;
  plate.schedule();
  return [skipped, drawn];
}})())""",
    )
    assert skipped == [0, 0, True], f"throttled resize mutated the buffer: {skipped}"
    assert drawn == [1, 1, False], f"eligible resize did not redraw once: {drawn}"


@pytest.mark.timeout(300)
def test_recoverable_context_loss_keeps_the_plate_mounted(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """The poster covers a lost context, then the same element resumes."""
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the hero never started"
    lost = _evaluate(
        drive,
        f"""JSON.stringify((() => {{
  const plate = {HERO};
  window.__wfRecoveringElement = plate;
  const canvas = plate.shadowRoot.querySelector('canvas');
  canvas.dispatchEvent(new Event('webglcontextlost', {{ cancelable: true }}));
  return [plate.dataset.state, plate.isConnected,
    plate.closest('[data-wf-plate]').dataset.wfPlateState];
}})())""",
    )
    assert lost == ["context-lost", True, "fallback"], f"lost context state: {lost}"
    drive(
        "eval",
        f"{HERO}.shadowRoot.querySelector('canvas').dispatchEvent("
        "new Event('webglcontextrestored'))",
    )
    resumed = _await_hero(drive)
    assert resumed in PLAYING, f"the lost context did not resume: {resumed}"
    same_element = _evaluate(
        drive,
        f"JSON.stringify({HERO} === window.__wfRecoveringElement && "
        "window.__wfRecoveringElement.isConnected)",
    )
    assert same_element, "the recovering element was replaced"


def _attribute_levels(
    drive: cabc.Callable[..., str], values: list[float | None]
) -> list[list[float]]:
    """Read each attribute through a real renderer tick of a known duration."""
    attributes = json.dumps(
        [
            None if value is None else str(value).replace("inf", "Infinity")
            for value in values
        ]
    )
    return _evaluate(
        drive,
        f"""JSON.stringify({attributes}.map((value) => {{
  const plate = {HERO};
  for (const attr of ['tempo', 'approach', 'warp']) {{
    if (value === null) plate.removeAttribute(attr);
    else plate.setAttribute(attr, value);
  }}
  cancelAnimationFrame(plate.frame);
  plate.clock = 0;
  plate.last = performance.now();
  plate.tick(plate.last + {1000 * TICK_SECONDS});
  return [plate.clock / {TICK_SECONDS}, plate.renderer.approach, plate.renderer.warp];
}}))""",
    )


@pytest.mark.timeout(300)
@settings(max_examples=12, deadline=None)
@given(values=st.lists(st.none() | st.floats(), min_size=1, max_size=8))
@example(values=[None, math.inf, math.nan, -10.0, 0.75, 1.5, 100.0])
def test_driven_attributes_clamp_or_use_their_defaults(
    drive: cabc.Callable[..., str], served: str, values: list[float | None]
) -> None:
    """Numeric values clamp per attribute and unavailable values use defaults."""
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the runtime never loaded"
    levels = _attribute_levels(drive, values)
    for value, observed in zip(values, levels, strict=True):
        expected = [1.0, 0.0, 0.0]
        if value is not None and math.isfinite(value):
            expected = [min(limit, max(0.0, value)) for limit in (2, 1, 1)]
        assert observed == pytest.approx(expected), f"input {value} produced {observed}"


# A plate of the test's own, outside the page's controller, which would
# otherwise restore the opted-in hero's `allow-motion` on its next render.
UNMANAGED = "document.getElementById('wf-test-plate')"

# Add an unmanaged Plate 27 at the given tempo, for the runtime, once loaded,
# to draw.
ADD_UNMANAGED = """(() => {{
  const plate = document.createElement('wireframe-plate');
  plate.id = 'wf-test-plate';
  plate.setAttribute('plate', '27');
  plate.setAttribute('tempo', '{tempo}');{extra}
  plate.style.cssText = 'position:fixed;top:0;left:0;width:480px;z-index:99';
  document.body.append(plate);
}})()"""


def _await_unmanaged(drive: cabc.Callable[..., str], state: str) -> str:
    """Wait up to 20 seconds for the unmanaged plate to report ``state``."""
    deadline = time.monotonic() + 20
    while True:
        current = _evaluate(drive, f"JSON.stringify({UNMANAGED}.dataset.state || null)")
        if current == state or time.monotonic() > deadline:
            return current
        drive("wait", "100")


@pytest.mark.timeout(300)
def test_settled_time_starts_when_the_scan_ends(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """At a slow tempo the settled scene's clock starts with the scan's end.

    The scan runs in real time. Measuring settled time from a tempo-scaled
    clock would hold it at zero for as long again as the scan, at tempo 0.5.
    """
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the runtime never loaded"
    drive("eval", ADD_UNMANAGED.format(tempo="0.5", extra=""))
    assert _await_unmanaged(drive, "stable") == "stable", "the scan never ended"
    drive("wait", "1000")
    settled = float(_evaluate(drive, f"JSON.stringify({UNMANAGED}.settled)"))
    assert settled > MOVING / 2, (
        f"settled time was {settled:.2f}s a second after the scan"
    )


@pytest.mark.timeout(300)
def test_reduced_motion_ignores_the_driven_attributes(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """Without allow-motion, reduced motion keeps the camera and clock still."""
    drive("set", "media", "dark", "reduced-motion")
    try:
        _open_home(drive, served)
        # Play loads the runtime, which defines the element.
        drive("eval", HERO_PLAY)
        assert _await_hero(drive) in PLAYING, "Play did not load the runtime"
        drive(
            "eval",
            ADD_UNMANAGED.format(
                tempo="2",
                extra="\n  plate.setAttribute('approach', '1');"
                "\n  plate.setAttribute('warp', '1');",
            ),
        )
        state = _await_unmanaged(drive, "still")
        assert state == "still", f"the unmanaged plate never drew a still: {state}"
        start = _evaluate(drive, f"JSON.stringify({UNMANAGED}.clock)")
        drive("wait", str(SPAN_MS))
        camera = _evaluate(
            drive,
            f"JSON.stringify(['approach', 'warp'].map((k) => {UNMANAGED}.renderer[k]))",
        )
        assert camera == [0, 0], f"reduced motion moved the camera: {camera}"
        clock = _evaluate(drive, f"JSON.stringify({UNMANAGED}.clock)")
        assert clock == start, "reduced motion advanced the clock"
    finally:
        drive("set", "media", "dark")


@pytest.mark.timeout(300)
def test_reduced_motion_draw_keeps_the_scan_position(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """A still frame leaves an interrupted scan ready to resume."""
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the runtime never loaded"
    drive("eval", ADD_UNMANAGED.format(tempo="1", extra=""))
    state = _await_unmanaged(drive, "scanning")
    assert state == "scanning", f"expected scanning before pause, got {state}"
    drive("eval", f"{UNMANAGED}.setAttribute('paused', '')")
    state = _await_unmanaged(drive, "paused")
    assert state == "paused", f"expected paused before reduction, got {state}"
    progress = float(_evaluate(drive, f"JSON.stringify({UNMANAGED}.scanTime)"))
    assert 0 < progress < SCAN_SECONDS, f"the interrupted scan was at {progress:.2f}s"

    drive("set", "media", "dark", "reduced-motion")
    try:
        state = _await_unmanaged(drive, "still")
        assert state == "still", f"expected still under reduced motion, got {state}"
        still = float(_evaluate(drive, f"JSON.stringify({UNMANAGED}.scanTime)"))
        assert still == progress, "the reduced-motion draw advanced the stored scan"
    finally:
        drive("set", "media", "dark")

    state = _await_unmanaged(drive, "paused")
    assert state == "paused", f"expected paused after reduction, got {state}"
    drive("eval", f"{UNMANAGED}.removeAttribute('paused')")
    drive("wait", "700")
    resumed = float(_evaluate(drive, f"JSON.stringify({UNMANAGED}.scanTime)"))
    assert resumed > progress, "the interrupted scan did not resume"


@pytest.mark.timeout(300)
def test_state_listener_keeps_only_one_animation_frame(
    drive: cabc.Callable[..., str], served: str
) -> None:
    """A synchronous state listener cannot orphan a second RAF loop."""
    _open_home(drive, served)
    assert _await_hero(drive) in PLAYING, "the runtime never loaded"
    drive(
        "eval",
        """(() => {
  const plate = document.createElement('wireframe-plate');
  plate.id = 'wf-test-plate';
  plate.setAttribute('plate', '27');
  plate.style.cssText = 'position:fixed;top:0;left:0;width:480px;z-index:99';
  const originalRequest = window.requestAnimationFrame;
  const originalCancel = window.cancelAnimationFrame;
  const pending = new Set();
  const probe = { peak: 0, triggered: false };
  window.requestAnimationFrame = (callback) => {
    const tracked = callback === plate.tick;
    const id = originalRequest.call(window, (now) => {
      if (tracked) pending.delete(id);
      callback(now);
    });
    if (tracked) {
      pending.add(id);
      probe.peak = Math.max(probe.peak, pending.size);
    }
    return id;
  };
  window.cancelAnimationFrame = (id) => {
    pending.delete(id);
    originalCancel.call(window, id);
  };
  probe.restore = () => {
    window.requestAnimationFrame = originalRequest;
    window.cancelAnimationFrame = originalCancel;
    plate.remove();
  };
  plate.addEventListener('plate-state', (event) => {
    if (event.detail === 'scanning' && !probe.triggered) {
      probe.triggered = true;
      plate.setAttribute('low-glow', '');
    }
  });
  window.__wfRafProbe = probe;
  document.body.append(plate);
})()""",
    )
    try:
        state = _await_unmanaged(drive, "scanning")
        assert state == "scanning", f"expected scanning in RAF probe, got {state}"
        drive("wait", "500")
        result = _evaluate(
            drive,
            "JSON.stringify([window.__wfRafProbe.triggered, window.__wfRafProbe.peak, "
            "document.querySelector('#wf-test-plate').renderer.glass.uniforms.glow.value])",
        )
        assert result[0], "the state listener did not reschedule the frame"
        assert result[1] == 1, f"the probe saw {result[1]} peak pending tick frames"
        assert result[2] == 0, "low-glow did not disable the glow pass"
    finally:
        drive("eval", "window.__wfRafProbe.restore()")
