/**
 * @file Tests for wireframe's plate playback.
 *
 * The Common Signal identity (v0.4, section 10) fixes how a plate behaves in
 * each motion mode, including the header toggle and plate Pause control, and
 * these tests hold the script to that table. The `presentation` suite checks
 * the pure decision for every state. The controller suite mounts figures
 * shaped like the `plate` macro in `templates/wireframe/components.jinja` and
 * drives them through fake media queries, a fake intersection observer, and a
 * runtime loader the test resolves, rejects, or counts. The live
 * `<wireframe-plate>` element is the vendored runtime's business and is
 * checked in a browser; here it is an undefined element whose attributes and
 * presence are the observable result.
 *
 * Fast-check properties close the gaps between the examples. The soft
 * renderer cap holds over sequences in which no more than `MAX_LIVE` plates
 * are in view at any step; over unrestricted sequences, every plate in view
 * keeps its renderer. `driven` stays within its documented ranges for any
 * progress.
 */
import { afterEach, describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { runInNewContext } from "node:vm";
import fc from "fast-check";

const require = createRequire(import.meta.url);
const SCRIPT = join("public", "wireframe", "assets", "js", "plates.js");
const { presentation, driven, evictionCandidate, createPlateController, MAX_LIVE } = require(
  `../../${SCRIPT}`,
);

test("eviction selects the oldest idle renderer without changing plate state", () => {
  const plate = (seen, visible, mounted = true) => ({
    seen,
    state: { visible },
    element: mounted ? {} : null,
  });
  const oldest = plate(1, false);
  const visible = plate(0, true);
  const recent = plate(3, false);
  const incoming = plate(4, true, false);
  const plates = [visible, recent, oldest, incoming];
  expect(evictionCandidate(plates, incoming, 3)).toBe(oldest);
  expect(plates).toEqual([visible, recent, oldest, incoming]);
  expect(evictionCandidate(plates, incoming, 4)).toBeNull();
  expect(evictionCandidate([visible, incoming], incoming, 1)).toBeNull();
});

const RUNTIME = "/wireframe/assets/vendor/plates/wireframe-plate.js";

test.each([
  [false, null, "animate"],
  [true, null, "static"],
  [false, "static", "static"],
  [true, "animate", "animate"],
])(
  "the head script sets %s reduced / %s saved to %s before DOMContentLoaded",
  (reduced, saved, expected) => {
    const doc = {
      documentElement: { dataset: {} },
      readyState: "loading",
      addEventListener() {},
    };
    const browser = {
      matchMedia: () => ({ matches: reduced }),
      sessionStorage: { getItem: () => saved },
    };
    runInNewContext(readFileSync(SCRIPT, "utf8"), { document: doc, window: browser });
    expect(doc.documentElement.dataset.wfMotion).toBe(expected);
  },
);

/* One figure as the macro renders it, reduced to what the script reads. */
function figure(id, { eager = false, drive = "" } = {}) {
  return `
    <figure class="wf-plate" data-wf-plate="${id}" data-wf-plate-runtime="${RUNTIME}"${eager ? " data-wf-plate-eager" : ""}${drive ? ` data-wf-drive="${drive}"` : ""}>
      <div class="wf-plate__stage" data-wf-plate-stage>
        <img class="wf-plate__poster" data-wf-plate-poster src="/p/${id}.webp" alt="Plate ${id}" width="929" height="494">
      </div>
      <button type="button" data-wf-plate-pause hidden>Pause illustration</button>
      <div class="wf-plate__controls" data-wf-plate-controls hidden>
        <button type="button" data-wf-plate-play>Play illustration</button>
        <button type="button" data-wf-plate-still hidden>Show still</button>
        <span data-wf-plate-status></span>
      </div>
      <figcaption>Plate ${id}</figcaption>
    </figure>`;
}

/* A media query whose answer the test changes, firing `change` as a browser
   does. */
function mediaQuery(matches) {
  const listeners = [];
  return {
    matches,
    addEventListener(_type, listener) {
      listeners.push(listener);
    },
    set(value) {
      this.matches = value;
      for (const listener of listeners) listener();
    },
  };
}

/* Wait for the loader's promise chain to settle. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

/* Mount `ids` and wire them with fakes; returns the handles a test drives. */
function setup(
  ids,
  { reduced = false, contrast = false, webgl = true, load, drive = "", saved = null } = {},
) {
  document.body.innerHTML = `<button type="button" data-wf-motion-toggle hidden aria-pressed="false">Motion</button>${ids.map((id, i) => figure(id, { eager: i === 0, drive })).join("")}`;
  let notify = () => undefined;
  const loads = [];
  const stored = new Map(saved ? [["wireframe-motion", saved]] : []);
  const deps = {
    document,
    reducedMotion: mediaQuery(reduced),
    moreContrast: mediaQuery(contrast),
    observe(callback) {
      notify = callback;
      return { observe() {} };
    },
    loadRuntime(url) {
      loads.push(url);
      return load ? load() : Promise.resolve();
    },
    webgl,
    storage: {
      getItem: (key) => stored.get(key) ?? null,
      setItem: (key, value) => stored.set(key, value),
    },
  };
  const controller = createPlateController(deps);
  const fig = (id) => document.querySelector(`[data-wf-plate="${id}"]`);
  return {
    deps,
    loads,
    controller,
    fig,
    live: (id) => fig(id).querySelector("wireframe-plate"),
    controls: (id) => fig(id).querySelector("[data-wf-plate-controls]"),
    play: (id) => fig(id).querySelector("[data-wf-plate-play]"),
    still: (id) => fig(id).querySelector("[data-wf-plate-still]"),
    pause: (id) => fig(id).querySelector("[data-wf-plate-pause]"),
    toggle: document.querySelector("[data-wf-motion-toggle]"),
    stored,
    status: (id) => fig(id).querySelector("[data-wf-plate-status]").textContent,
    async see(id, inView = true) {
      notify([{ target: fig(id), isIntersecting: inView }]);
      await settle();
    },
  };
}

afterEach(() => {
  document.body.innerHTML = "";
  delete document.documentElement.dataset.wfMotion;
});

const base = { optIn: false, visible: true, failed: false, paused: false };

/* More plates than the cap, so the cap has to choose. */
const CAP_IDS = ["06", "09", "15", "21", "26", "27", "29"];

/* A sequence of plates entering (`true`) or leaving (`false`) the viewport. */
const viewEventsArb = fc.array(fc.tuple(fc.constantFrom(...CAP_IDS), fc.boolean()), {
  maxLength: 16,
});

/* How many `<wireframe-plate>` renderers the page holds. */
function mountedCount() {
  return document.querySelectorAll("wireframe-plate").length;
}

/* Scroll progress, in and far out of the viewport. `driven` clamps, so the
   infinities are in range of its contract; NaN is not, as no box yields it. */
const progressArb = fc.double({ noNaN: true });

/* A drive spec of known words and one the script does not know. */
const specArb = fc
  .array(fc.constantFrom("approach", "hold", "strain", "sparkle"), { minLength: 1, maxLength: 4 })
  .map((words) => words.join(" "));

/* Each attribute `driven` sets, the word that asks for it, and its range:
   approach eases from 0 to 1, hold slows the tempo to no less than 0.06, and
   strain bends the glass by no more than 0.7. */
const DRIVEN_RANGES = {
  approach: { word: "approach", min: 0, max: 1 },
  tempo: { word: "hold", min: 0.06, max: 1 },
  warp: { word: "strain", min: 0, max: 0.7 },
};

describe("presentation", () => {
  test("ordinary motion plays with a Pause overlay", () => {
    const shown = presentation("normal", base);
    expect(shown.live).toBe(true);
    expect(shown.allowMotion).toBe(false);
    expect(shown.showControls).toBe(false);
    expect(shown.showPause).toBe(true);
  });

  test("reduced motion is a still with a Play button until the visitor opts in", () => {
    const shown = presentation("reduced", base);
    expect(shown.live).toBe(false);
    expect(shown.showControls).toBe(true);
    expect(shown.showPlay).toBe(true);
    expect(shown.showStill).toBe(false);
  });

  test("an opt-in under reduced motion plays that plate and offers Show still", () => {
    const shown = presentation("reduced", { ...base, optIn: true });
    expect(shown.live).toBe(true);
    expect(shown.allowMotion).toBe(true);
    expect(shown.showPlay).toBe(false);
    expect(shown.showStill).toBe(true);
  });

  test("a failed plate offers no control that could not work and says why", () => {
    for (const mode of ["normal", "reduced"]) {
      const shown = presentation(mode, { ...base, failed: true, optIn: true });
      expect(shown.live).toBe(false);
      expect(shown.showControls).toBe(true);
      expect(shown.showPlay).toBe(false);
      expect(shown.showStill).toBe(false);
      expect(shown.status).toContain("unavailable");
    }
  });

  test("static choice presents a poster without playback controls", () => {
    const shown = presentation("static", base);
    expect(shown.live).toBe(false);
    expect(shown.showPause).toBe(false);
    expect(shown.showControls).toBe(false);
  });
});

describe("ordinary motion", () => {
  test("a plate mounts once it is in view, with a Pause overlay", async () => {
    const page = setup(["27"]);
    expect(page.live("27")).toBeNull();
    await page.see("27");
    const live = page.live("27");
    expect(live).not.toBeNull();
    expect(live.getAttribute("plate")).toBe("27");
    expect(live.getAttribute("aria-hidden")).toBe("true");
    expect(live.hasAttribute("paused")).toBe(false);
    expect(live.hasAttribute("allow-motion")).toBe(false);
    expect(page.controls("27").hidden).toBe(true);
    expect(page.pause("27").hidden).toBe(false);
  });

  test("Pause freezes the plate and its scroll drive until Resume", async () => {
    const page = setup(["27"], { drive: "approach hold strain" });
    await page.see("27");
    page.fig("27").getBoundingClientRect = () => ({ top: 900, height: 500 });
    page.controller.drive(900);
    const live = page.live("27");
    const approach = live.getAttribute("approach");
    page.pause("27").click();
    expect(live.hasAttribute("paused")).toBe(true);
    expect(page.fig("27").hasAttribute("data-wf-plate-paused")).toBe(true);
    expect(page.pause("27").textContent).toBe("Resume illustration");
    page.fig("27").getBoundingClientRect = () => ({ top: -500, height: 500 });
    page.controller.drive(900);
    expect(live.getAttribute("approach")).toBe(approach);
    page.pause("27").click();
    expect(live.hasAttribute("paused")).toBe(false);
    page.controller.drive(900);
    expect(live.getAttribute("approach")).not.toBe(approach);
  });

  test("a paused plate stays on its poster after global Static until Resume", async () => {
    const page = setup(["27"]);
    await page.see("27");
    page.pause("27").click();
    page.toggle.click();
    expect(page.live("27")).toBeNull();
    page.toggle.click();
    await settle();
    expect(page.live("27")).toBeNull();
    expect(page.pause("27").hidden).toBe(false);
    expect(page.pause("27").textContent).toBe("Resume illustration");
    page.pause("27").click();
    await settle();
    expect(page.live("27")).not.toBeNull();
    expect(page.live("27").hasAttribute("paused")).toBe(false);
  });

  test("eviction leaves a paused plate on its poster until Resume", async () => {
    const ids = ["06", "15", "21", "26", "27"];
    const page = setup(ids);
    for (const id of ids.slice(0, 4)) await page.see(id);
    page.pause("06").click();
    await page.see("06", false);
    await page.see("27");
    await page.see("06");
    expect(page.live("06")).toBeNull();
    expect(page.pause("06").textContent).toBe("Resume illustration");
    page.pause("06").click();
    await settle();
    expect(page.live("06")).not.toBeNull();
  });

  test("the hero loads the runtime at once; other plates wait for their turn", () => {
    const page = setup(["27", "29"]);
    expect(page.loads).toEqual([RUNTIME]);
  });

  test("the live element starts without a slotted poster", async () => {
    const page = setup(["27"]);
    await page.see("27");
    expect(page.live("27").querySelector("img")).toBeNull();
    expect(page.fig("27").querySelector("[data-wf-plate-poster]").alt).toBe("Plate 27");
  });

  test("leaving and re-entering the viewport keeps the same scene", async () => {
    const page = setup(["27"]);
    await page.see("27");
    const first = page.live("27");
    await page.see("27", false);
    await page.see("27");
    expect(page.live("27")).toBe(first);
  });

  test("the status reports what the element says it is doing", async () => {
    const page = setup(["27"]);
    await page.see("27");
    expect(page.status("27")).toBe("Loading");
    const live = page.live("27");
    live.dataset.state = "scanning";
    live.dispatchEvent(new CustomEvent("plate-state", { detail: "scanning" }));
    expect(page.status("27")).toBe("Playing");
  });

  test("a contrast preference starts live plates with low glow", async () => {
    const page = setup(["27"], { contrast: true });
    await page.see("27");
    expect(page.live("27").hasAttribute("low-glow")).toBe(true);
  });

  test("a change of contrast preference re-sets the glow on live plates", async () => {
    const page = setup(["27", "29"]);
    await page.see("27");
    await page.see("29");
    expect(page.live("27").hasAttribute("low-glow")).toBe(false);
    page.deps.moreContrast.set(true);
    for (const id of ["27", "29"]) expect(page.live(id).hasAttribute("low-glow")).toBe(true);
    page.deps.moreContrast.set(false);
    for (const id of ["27", "29"]) expect(page.live(id).hasAttribute("low-glow")).toBe(false);
  });
});

describe("reduced motion", () => {
  test("no renderer and no runtime until the visitor presses Play", async () => {
    const page = setup(["27"], { reduced: true });
    await page.see("27");
    expect(page.live("27")).toBeNull();
    expect(page.loads).toEqual([]);
    expect(page.controls("27").hidden).toBe(false);
    expect(page.play("27").hidden).toBe(false);
    expect(page.still("27").hidden).toBe(true);
  });

  test("Play opts that one plate in; Show still returns it to the poster", async () => {
    const page = setup(["27", "28"], { reduced: true });
    await page.see("27");
    await page.see("28");
    page.play("27").click();
    await settle();
    expect(page.live("27").hasAttribute("allow-motion")).toBe(true);
    expect(page.live("28")).toBeNull();
    expect(page.play("27").hidden).toBe(true);
    expect(page.still("27").hidden).toBe(false);
    expect(document.activeElement).toBe(page.still("27"));
    page.still("27").click();
    await settle();
    expect(page.live("27")).toBeNull();
    expect(page.still("27").hidden).toBe(true);
    expect(page.play("27").hidden).toBe(false);
    expect(document.activeElement).toBe(page.play("27"));
  });
});

describe("header motion toggle", () => {
  test("Static stops playback and the rail, then Animate restores both", async () => {
    const page = setup(["27"]);
    await page.see("27");
    expect(page.toggle.hidden).toBe(false);
    expect(page.toggle.getAttribute("aria-pressed")).toBe("true");
    expect(document.documentElement.dataset.wfMotion).toBe("animate");
    page.toggle.click();
    expect(page.live("27")).toBeNull();
    expect(page.pause("27").hidden).toBe(true);
    expect(document.documentElement.dataset.wfMotion).toBe("static");
    expect(page.stored.get("wireframe-motion")).toBe("static");
    page.toggle.click();
    await settle();
    expect(page.live("27")).not.toBeNull();
    expect(document.documentElement.dataset.wfMotion).toBe("animate");
  });

  test("a saved Static choice prevents even the hero from loading", async () => {
    const page = setup(["27"], { saved: "static" });
    await page.see("27");
    expect(page.loads).toEqual([]);
    expect(page.live("27")).toBeNull();
    expect(page.toggle.getAttribute("aria-pressed")).toBe("false");
  });

  test("explicit Animate overrides reduced motion and ignores later system changes", async () => {
    const page = setup(["27"], { reduced: true });
    await page.see("27");
    page.toggle.click();
    await settle();
    expect(page.live("27").hasAttribute("allow-motion")).toBe(true);
    expect(page.pause("27").hidden).toBe(false);
    page.deps.reducedMotion.set(false);
    page.deps.reducedMotion.set(true);
    expect(page.live("27")).not.toBeNull();
    expect(document.documentElement.dataset.wfMotion).toBe("animate");
  });

  test("the header still controls the rail when there are no plates or WebGL", () => {
    const page = setup([], { webgl: false });
    expect(page.toggle.hidden).toBe(false);
    page.toggle.click();
    expect(document.documentElement.dataset.wfMotion).toBe("static");
  });
});

describe("a change of motion preference", () => {
  test("a focused reduced-motion control hands focus to Pause when animation becomes automatic", async () => {
    const page = setup(["27"], { reduced: true });
    await page.see("27");
    page.play("27").focus();
    page.deps.reducedMotion.set(false);
    await settle();
    expect(page.pause("27").hidden).toBe(false);
    expect(document.activeElement).toBe(page.pause("27"));

    page.deps.reducedMotion.set(true);
    page.play("27").click();
    await settle();
    page.still("27").focus();
    page.deps.reducedMotion.set(false);
    expect(page.still("27").hidden).toBe(true);
    expect(document.activeElement).toBe(page.pause("27"));
  });

  test("Play after a change to reduced motion clears a local pause", async () => {
    const page = setup(["27"]);
    await page.see("27");
    page.pause("27").click();
    page.deps.reducedMotion.set(true);
    expect(page.live("27")).toBeNull();
    page.play("27").click();
    await settle();
    expect(page.live("27")).not.toBeNull();
    expect(page.live("27").hasAttribute("paused")).toBe(false);
    expect(page.live("27").hasAttribute("allow-motion")).toBe(true);
  });
  test("to reduce stops every plate and forgets every opt-in", async () => {
    const page = setup(["27", "29"], { reduced: true });
    await page.see("27");
    page.play("27").click();
    await settle();
    page.deps.reducedMotion.set(false);
    await page.see("29");
    expect(page.live("29")).not.toBeNull();
    page.deps.reducedMotion.set(true);
    await settle();
    expect(page.live("27")).toBeNull();
    expect(page.live("29")).toBeNull();
    expect(page.play("27").hidden).toBe(false);
    await page.see("27");
    expect(page.live("27")).toBeNull();
  });

  test("back to ordinary motion plays plates in view and hides the controls", async () => {
    const page = setup(["27", "29"], { reduced: true });
    await page.see("27");
    page.deps.reducedMotion.set(false);
    await settle();
    expect(page.live("27")).not.toBeNull();
    expect(page.controls("27").hidden).toBe(true);
    expect(page.live("29")).toBeNull();
  });
});

describe("fallback", () => {
  test("a runtime that cannot load leaves the poster and withdraws Play", async () => {
    const page = setup(["27"], { reduced: true, load: () => Promise.reject(new Error("offline")) });
    await page.see("27");
    page.play("27").click();
    await settle();
    await settle();
    expect(page.live("27")).toBeNull();
    expect(page.play("27").hidden).toBe(true);
    expect(page.status("27")).toContain("unavailable");
    expect(page.fig("27").dataset.wfPlateState).toBe("fallback");
  });

  test("a failure that withdraws the focused Show still moves focus to the reason", async () => {
    const page = setup(["27"], { reduced: true, load: () => Promise.reject(new Error("offline")) });
    await page.see("27");
    page.play("27").click();
    expect(document.activeElement).toBe(page.still("27"));
    const status = page.fig("27").querySelector("[data-wf-plate-status]");
    // Record what the status says at the moment it receives focus.
    let saidOnFocus = null;
    status.addEventListener("focus", () => {
      saidOnFocus = status.textContent;
    });
    await settle();
    await settle();
    expect(page.still("27").hidden).toBe(true);
    expect(document.activeElement).toBe(status);
    expect(status.getAttribute("tabindex")).toBe("-1");
    expect(saidOnFocus).toContain("unavailable");
  });

  test("a failure leaves focus alone when it is not on a withdrawn control", async () => {
    const outside = document.createElement("button");
    const page = setup(["27"], { reduced: true, load: () => Promise.reject(new Error("offline")) });
    document.body.append(outside);
    await page.see("27");
    page.play("27").click();
    outside.focus();
    await settle();
    await settle();
    expect(page.still("27").hidden).toBe(true);
    expect(document.activeElement).toBe(outside);
  });

  test("a runtime that cannot load marks every plate on the page", async () => {
    const page = setup(["27", "29"], { load: () => Promise.reject(new Error("offline")) });
    await settle();
    for (const id of ["27", "29"]) {
      expect(page.controls(id).hidden).toBe(false);
      expect(page.status(id)).toContain("unavailable");
    }
  });

  test("without WebGL 2 the plate is a still from the start", async () => {
    const page = setup(["27"], { webgl: false });
    await page.see("27");
    expect(page.live("27")).toBeNull();
    expect(page.play("27").hidden).toBe(true);
    expect(page.status("27")).toContain("unavailable");
  });

  test("an initial renderer failure returns the plate to its poster", async () => {
    const page = setup(["27"]);
    await page.see("27");
    page.live("27").dispatchEvent(new CustomEvent("plate-state", { detail: "fallback" }));
    await settle();
    expect(page.live("27")).toBeNull();
    expect(page.status("27")).toContain("unavailable");
  });

  test("a lost context retains its element and poster until playback recovers", async () => {
    const page = setup(["27"]);
    await page.see("27");
    const live = page.live("27");
    page.pause("27").focus();
    live.dataset.state = "context-lost";
    live.dispatchEvent(new CustomEvent("plate-state", { detail: "context-lost" }));
    const status = page.fig("27").querySelector("[data-wf-plate-status]");
    expect(page.live("27")).toBe(live);
    expect(page.fig("27").dataset.wfPlateState).toBe("fallback");
    expect(page.pause("27").hidden).toBe(true);
    expect(document.activeElement).toBe(status);
    expect(page.status("27")).toContain("waiting");
    live.dataset.state = "scanning";
    live.dispatchEvent(new CustomEvent("plate-state", { detail: "scanning" }));
    expect(page.live("27")).toBe(live);
    expect(page.fig("27").dataset.wfPlateState).toBe("playing");
    expect(page.pause("27").hidden).toBe(false);
    expect(document.activeElement).toBe(page.pause("27"));
  });

  test("recovery returns status focus to Show still under reduced motion", async () => {
    const page = setup(["27"], { reduced: true });
    await page.see("27");
    page.play("27").click();
    await settle();
    const live = page.live("27");
    page.still("27").focus();
    live.dataset.state = "context-lost";
    live.dispatchEvent(new CustomEvent("plate-state", { detail: "context-lost" }));
    const status = page.fig("27").querySelector("[data-wf-plate-status]");
    expect(document.activeElement).toBe(status);
    live.dataset.state = "scanning";
    live.dispatchEvent(new CustomEvent("plate-state", { detail: "scanning" }));
    expect(document.activeElement).toBe(page.still("27"));
    expect(page.live("27")).toBe(live);
  });
});

describe("the renderer cap", () => {
  test(`keeps at most ${MAX_LIVE} renderers, releasing one out of view first`, async () => {
    const ids = ["06", "15", "21", "26", "27"];
    const page = setup(ids);
    for (const id of ids.slice(0, 4)) await page.see(id);
    await page.see("06", false);
    await page.see("27");
    expect(page.live("06")).toBeNull();
    for (const id of ids.slice(1)) expect(page.live(id)).not.toBeNull();
  });

  test("never releases a plate that is in view", async () => {
    const ids = ["06", "15", "21", "26", "27"];
    const page = setup(ids);
    for (const id of ids) await page.see(id);
    for (const id of ids) expect(page.live(id)).not.toBeNull();
  });

  test(`holds at most ${MAX_LIVE} renderers while no more than ${MAX_LIVE} plates are in view`, async () => {
    await fc.assert(
      fc.asyncProperty(viewEventsArb, async (events) => {
        const page = setup(CAP_IDS);
        const inView = new Set();
        for (const [id, visible] of events) {
          // Skip a step that would put more plates in view than the cap.
          if (visible && !inView.has(id) && inView.size === MAX_LIVE) continue;
          await page.see(id, visible);
          if (visible) inView.add(id);
          else inView.delete(id);
          expect(mountedCount()).toBeLessThanOrEqual(MAX_LIVE);
          for (const shown of inView) expect(page.live(shown)).not.toBeNull();
        }
      }),
      { numRuns: 40 },
    );
  }, 30_000);

  test("keeps every plate in view live, however many there are", async () => {
    await fc.assert(
      fc.asyncProperty(viewEventsArb, async (events) => {
        const page = setup(CAP_IDS);
        const inView = new Set();
        for (const [id, visible] of events) {
          await page.see(id, visible);
          if (visible) inView.add(id);
          else inView.delete(id);
          for (const shown of inView) expect(page.live(shown)).not.toBeNull();
        }
      }),
      { numRuns: 40 },
    );
  }, 30_000);
});

describe("driven", () => {
  test("approach rises from nothing below the fold to full above it", () => {
    expect(Number(driven("approach", 0).approach)).toBe(0);
    expect(Number(driven("approach", 0.45).approach)).toBeCloseTo(0.5, 5);
    expect(Number(driven("approach", 1).approach)).toBe(1);
  });

  test("hold slows the traffic to a near stop only while the plate is centred", () => {
    expect(Number(driven("hold", 0.1).tempo)).toBe(1);
    expect(Number(driven("hold", 0.5).tempo)).toBeCloseTo(0.06, 5);
    expect(Number(driven("hold", 0.9).tempo)).toBe(1);
  });

  test("strain bends the glass at the same moment, and only then", () => {
    expect(Number(driven("strain", 0.5).warp)).toBeCloseTo(0.7, 5);
    expect(Number(driven("strain", 0.2).warp)).toBe(0);
  });

  test("a spec may combine words, and unknown words ask for nothing", () => {
    expect(Object.keys(driven("hold strain", 0.5)).sort()).toEqual(["tempo", "warp"]);
    expect(driven("sparkle", 0.5)).toEqual({});
  });

  test("progress outside the viewport is clamped", () => {
    expect(driven("approach hold", -3)).toEqual(driven("approach hold", 0));
    expect(driven("approach hold", 7)).toEqual(driven("approach hold", 1));
  });

  test("every output stays within its range for any progress", () => {
    fc.assert(
      fc.property(specArb, progressArb, (spec, progress) => {
        const out = driven(spec, progress);
        const words = spec.split(" ");
        expect(Object.keys(out).sort()).toEqual(
          Object.entries(DRIVEN_RANGES)
            .filter(([, { word }]) => words.includes(word))
            .map(([name]) => name)
            .sort(),
        );
        for (const [name, value] of Object.entries(out)) {
          const { min, max } = DRIVEN_RANGES[name];
          expect(Number(value)).toBeGreaterThanOrEqual(min);
          expect(Number(value)).toBeLessThanOrEqual(max);
        }
      }),
    );
  });

  test("approach never falls as the plate rises", () => {
    fc.assert(
      fc.property(progressArb, progressArb, (a, b) => {
        const [low, high] = a <= b ? [a, b] : [b, a];
        expect(Number(driven("approach", low).approach)).toBeLessThanOrEqual(
          Number(driven("approach", high).approach),
        );
      }),
    );
  });

  test("any progress reads as its clamp into the viewport", () => {
    fc.assert(
      fc.property(specArb, progressArb, (spec, progress) => {
        expect(driven(spec, progress)).toEqual(driven(spec, Math.min(1, Math.max(0, progress))));
      }),
    );
  });
});

describe("the scroll drive", () => {
  test("sets the driven attributes on a mounted plate under ordinary motion", async () => {
    const page = setup(["09"], { drive: "hold strain" });
    await page.see("09");
    page.fig("09").getBoundingClientRect = () => ({ top: 250, height: 500 });
    page.controller.drive(1000);
    expect(page.live("09").getAttribute("tempo")).toBe(driven("hold strain", 0.5).tempo);
    expect(page.live("09").getAttribute("warp")).toBe(driven("hold strain", 0.5).warp);
  });

  test("clears them, and sets none, under reduced motion", async () => {
    const page = setup(["09"], { reduced: true, drive: "hold strain" });
    await page.see("09");
    page.play("09").click();
    await settle();
    page.live("09").setAttribute("tempo", "0.2");
    page.controller.drive(1000);
    expect(page.live("09").hasAttribute("tempo")).toBe(false);
    expect(page.live("09").hasAttribute("warp")).toBe(false);
  });

  test("leaves undriven and unmounted plates alone", () => {
    const page = setup(["27"]);
    expect(() => page.controller.drive(1000)).not.toThrow();
    expect(page.live("27")).toBeNull();
  });
});
