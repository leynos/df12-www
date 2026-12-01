/**
 * @file Playback for wireframe's Three.js plates.
 *
 * Every plate is server-rendered as a complete poster with an HTML caption,
 * so the page is whole without this script, without WebGL, and in print. The
 * script adds the live scene, following section 10 of the Common Signal
 * identity (v0.4), with playback controls:
 *
 * - Under ordinary motion settings a plate plays without being asked, with
 *   a Pause control over the artwork. Off screen or in a hidden tab, the
 *   element stops drawing.
 * - When the browser asks for reduced motion, every plate is a poster with a
 *   "Play illustration" button, and no renderer or WebGL context exists until
 *   that button is pressed. Pressing it plays that one plate, through the
 *   vendored element's `allow-motion` attribute, and offers "Show still",
 *   which returns it to the poster.
 * - The header toggle selects Static or Animate for this tab. Static removes
 *   live scenes and stops the rail animation; Animate plays plates even if
 *   the browser prefers reduced motion. Without a choice, the browser's
 *   motion preference controls playback.
 * - If the runtime cannot load or a plate loses WebGL, the poster stays and
 *   says so; no control is offered that could not work. A withdrawn button
 *   that had focus hands it to the status line that explains why.
 * - Under `prefers-contrast: more` or forced colours, live plates draw with
 *   the element's `low-glow` attribute, and follow the preference if it
 *   changes.
 *
 * The scene itself is `<wireframe-plate>`, loaded on demand as an ES module
 * by dynamic `import()`; this file stays a classic script. The element owns
 * its canvas inside a shadow root and is hidden from assistive technology:
 * the original poster's `alt` and the caption are the plate's accessible
 * description, and the buttons stay in the light DOM beside them.
 *
 * `MAX_LIVE` is a soft cap on renderers. Eviction happens only on mounting:
 * it releases the least recently seen plate that is out of view, which
 * remounts when it returns, and never a plate in view, so the cap cannot
 * turn a visible plate into a poster. With more than `MAX_LIVE` plates in
 * view there are more renderers, and they stay until a later mount evicts
 * them, even after their plates leave view.
 *
 * A figure may also ask to be driven by the reader's scroll, through
 * `data-wf-drive`: `approach` dollies the camera in as the plate rises
 * through the viewport, `hold` slows the scene's traffic to a near stop while
 * the plate is centred (back-pressure, drawn), and `strain` bends the glass
 * at the same moment. These use the vendored element's `approach`, `tempo`,
 * and `warp` attributes, and run only under ordinary motion: scroll-linked
 * movement is still movement, so a reduced-motion opt-in plays the scene
 * as drawn and nothing more.
 *
 * `presentation` and `driven` are pure queries, exported with the controller
 * for the Bun tests; `init` supplies the browser's dependencies.
 */
(() => {
  "use strict";

  /* A page rarely shows more than two plates at once; the cap bounds the
     contexts kept by plates that have scrolled away. */
  const MAX_LIVE = 4;

  /* The words for each state the element reports, so the status says what
     the scene is actually doing rather than what was asked of it. */
  const ELEMENT_STATUS: Record<string, string> = {
    scanning: "Playing",
    stable: "Playing",
    paused: "Paused",
    still: "Still",
  };

  const UNAVAILABLE = "Live illustration unavailable; showing the still.";

  type Mode = "normal" | "reduced" | "static";
  type MotionChoice = "static" | "animate" | null;
  const MOTION_KEY = "wireframe-motion";

  function readChoice(storage: Pick<Storage, "getItem"> | undefined): MotionChoice {
    try {
      const choice = storage?.getItem(MOTION_KEY);
      if (choice === "static" || choice === "animate") return choice;
    } catch {
      // Playback remains usable when storage is blocked.
    }
    return null;
  }

  function browserStorage(): Storage | undefined {
    try {
      return window.sessionStorage;
    } catch {
      return undefined;
    }
  }

  function selectedMode(choice: MotionChoice, reduced: boolean): Mode {
    if (choice === "static") return "static";
    if (choice === "animate") return "normal";
    return reduced ? "reduced" : "normal";
  }

  /* This script loads in the head. Set the CSS motion state before the body
     paints, while plate wiring still waits for the server-rendered markup. */
  function applyInitialMotion(): void {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const mode = selectedMode(readChoice(browserStorage()), reduced);
    document.documentElement.dataset.wfMotion = mode === "normal" ? "animate" : "static";
  }

  /* What the controller remembers about one plate between events. */
  interface PlateState {
    /** Under reduced motion, the visitor pressed Play for this plate. */
    optIn: boolean;
    /** The plate is in or near the viewport. */
    visible: boolean;
    /** The runtime or WebGL is unavailable for this plate. */
    failed: boolean;
    paused: boolean;
  }

  /* What a plate should look like for a state: whether a live scene may be
     mounted, how it is set, and which controls show. */
  interface Presentation {
    live: boolean;
    allowMotion: boolean;
    showControls: boolean;
    showPlay: boolean;
    showStill: boolean;
    showPause: boolean;
    status: string;
  }

  /* Media queries the controller reads and listens to. */
  interface MediaQuery {
    matches: boolean;
    addEventListener(type: "change", listener: () => void): void;
  }

  /* The observer the controller uses to learn when a plate is in view. */
  type ObserverFactory = (
    callback: (entries: Array<{ target: Element; isIntersecting: boolean }>) => void,
  ) => { observe(target: Element): void };

  /* What `createPlateController` needs from its host. */
  interface PlateDeps {
    document: Document;
    reducedMotion: MediaQuery;
    moreContrast: MediaQuery;
    observe: ObserverFactory;
    /** Resolves once `<wireframe-plate>` is defined; rejects if it cannot be. */
    loadRuntime(url: string): Promise<void>;
    /** Whether the browser can create the WebGL 2 context the runtime needs. */
    webgl: boolean;
    storage?: Pick<Storage, "getItem" | "setItem"> | undefined;
  }

  /* One wired figure and its live element, if mounted. */
  interface Plate {
    figure: HTMLElement;
    stage: HTMLElement;
    controls: HTMLElement;
    play: HTMLButtonElement;
    still: HTMLButtonElement;
    pause: HTMLButtonElement;
    status: HTMLElement;
    state: PlateState;
    element: HTMLElement | null;
    seen: number;
  }

  /* Decide how a plate presents. A failed plate is a poster with a note;
     under reduced motion only an explicit opt-in mounts a scene, and the
     controls offer Play or Show still; under ordinary motion a plate is
     live and has a Pause overlay. */
  function presentation(mode: Mode, state: PlateState): Presentation {
    if (state.failed) {
      return {
        live: false,
        allowMotion: false,
        showControls: true,
        showPlay: false,
        showStill: false,
        showPause: false,
        status: UNAVAILABLE,
      };
    }
    if (mode === "static") {
      return {
        live: false,
        allowMotion: false,
        showControls: false,
        showPlay: false,
        showStill: false,
        showPause: false,
        status: "Still",
      };
    }
    if (mode === "normal") {
      return {
        live: true,
        allowMotion: false,
        showControls: false,
        showPlay: false,
        showStill: false,
        showPause: true,
        status: state.paused ? "Paused" : "Playing",
      };
    }
    return {
      live: state.optIn,
      allowMotion: state.optIn,
      showControls: true,
      showPlay: !state.optIn,
      showStill: state.optIn,
      showPause: false,
      status: state.optIn ? "Playing" : "Still",
    };
  }

  /* The attributes a drive spec asks for at a scroll progress, where 0 is
     the plate's top edge entering the viewport from below and 1 is its
     bottom edge leaving at the top. */
  const DRIVEN_ATTRIBUTES = ["approach", "tempo", "warp"] as const;

  function driven(spec: string, progress: number): Record<string, string> {
    const p = Math.min(1, Math.max(0, progress));
    const ease = (x: number) => {
      const t = Math.min(1, Math.max(0, x));
      return t * t * (3 - 2 * t);
    };
    // Full at the centre of the viewport, gone a quarter of the way either side.
    const centred = ease(1 - Math.abs(p - 0.5) / 0.25);
    const out: Record<string, string> = {};
    for (const word of spec.split(/\s+/)) {
      if (word === "approach") out.approach = ease((p - 0.15) / 0.6).toFixed(3);
      if (word === "hold") out.tempo = (1 - 0.94 * centred).toFixed(3);
      if (word === "strain") out.warp = (0.7 * centred).toFixed(3);
    }
    return out;
  }

  /* Wire every `[data-wf-plate]` figure in the document. Returns the plates
     and a `sync` hook for tests. */
  function createPlateController(deps: PlateDeps) {
    const doc = deps.document;
    const figures = Array.from(doc.querySelectorAll<HTMLElement>("[data-wf-plate]"));
    const plates: Plate[] = [];
    let clock = 0;
    let runtime: Promise<void> | null = null;
    const toggle = doc.querySelector<HTMLButtonElement>("[data-wf-motion-toggle]");
    let choice = readChoice(deps.storage);
    const mode = (): Mode => selectedMode(choice, deps.reducedMotion.matches);

    function updateMotion(): void {
      const active = mode() === "normal";
      doc.documentElement.dataset.wfMotion = active ? "animate" : "static";
      if (toggle) {
        toggle.hidden = false;
        toggle.setAttribute("aria-pressed", active ? "true" : "false");
      }
    }

    /* Load the runtime once. If it cannot load, no plate on the page can
       play, so every plate says so at once rather than when it is reached. */
    function load(url: string): Promise<void> {
      if (!runtime) {
        runtime = deps.loadRuntime(url);
        runtime.catch(() => {
          for (const plate of plates) plate.state.failed = true;
          renderAll();
        });
      }
      return runtime;
    }

    function unmount(plate: Plate): void {
      if (!plate.element) return;
      plate.element.remove();
      plate.element = null;
      plate.figure.dataset.wfPlateLive = "false";
    }

    /* Make room for one more renderer by releasing the least recently seen
       plate that is out of view. */
    function evict(except: Plate): void {
      const mounted = plates.filter((p) => p.element);
      if (mounted.length < MAX_LIVE) return;
      const idle = mounted
        .filter((p) => p !== except && !p.state.visible)
        .sort((a, b) => a.seen - b.seen)[0];
      if (idle) unmount(idle);
    }

    function mount(plate: Plate): void {
      if (plate.element) return;
      evict(plate);
      const element = doc.createElement("wireframe-plate");
      element.setAttribute("plate", plate.figure.dataset.wfPlate ?? "");
      element.setAttribute("aria-hidden", "true");
      element.className = "wf-plate__live";
      // `plate-state` does not bubble, so it is heard on the element itself.
      element.addEventListener("plate-state", (event) => {
        const detail = (event as CustomEvent<string>).detail;
        if (detail === "fallback") plate.state.failed = true;
        render(plate);
      });
      plate.element = element;
      plate.stage.append(element);
      plate.figure.dataset.wfPlateLive = "true";
    }

    /* The words a plate's status line shows. An element's own report wins;
       a scene about to mount is loading; one waiting to scroll into view is
       neither playing nor still yet. */
    function statusWords(plate: Plate, shown: Presentation, wantMount: boolean): string {
      const reported = plate.element
        ? ELEMENT_STATUS[plate.element.dataset.state ?? ""]
        : undefined;
      if (reported) return reported;
      if (wantMount) return "Loading";
      return shown.live ? "" : shown.status;
    }

    /* Keep keyboard focus on an available control when one disappears. */
    function restoreFocus(plate: Plate): void {
      if (plate.state.failed) {
        plate.status.tabIndex = -1;
        plate.status.focus();
        return;
      }
      if (mode() === "static") {
        toggle?.focus();
      } else if (!plate.pause.hidden) {
        plate.pause.focus();
      } else if (!plate.play.hidden) {
        plate.play.focus();
      }
    }

    /* Show the controls that apply and preserve focus when one withdraws. */
    function showControls(plate: Plate, shown: Presentation): void {
      const focused = doc.activeElement;
      plate.controls.hidden = !shown.showControls;
      plate.play.hidden = !shown.showPlay;
      plate.still.hidden = !shown.showStill;
      plate.pause.hidden = !shown.showPause;
      plate.pause.textContent = plate.state.paused ? "Resume illustration" : "Pause illustration";
      plate.figure.toggleAttribute("data-wf-plate-paused", plate.state.paused && shown.showPause);
      const focusedButton = [plate.play, plate.still, plate.pause].find(
        (button) => button === focused,
      );
      if (focusedButton?.hidden) restoreFocus(plate);
    }

    /* A paused scene can keep its existing frame but never remount from its
       beginning until the visitor resumes it. */
    function canMount(plate: Plate, shown: Presentation): boolean {
      if (!shown.live) return false;
      if (plate.element) return true;
      return plate.state.visible && !plate.state.paused;
    }

    /* Once the runtime has loaded, mount the scene if it is still wanted
       and set the attributes the current preferences ask for. */
    function attach(plate: Plate): void {
      const now = presentation(mode(), plate.state);
      if (!canMount(plate, now)) return;
      mount(plate);
      const element = plate.element as HTMLElement | null;
      if (!element) return;
      element.toggleAttribute(
        "allow-motion",
        now.allowMotion || (choice === "animate" && deps.reducedMotion.matches),
      );
      element.toggleAttribute("paused", plate.state.paused);
      element.toggleAttribute("low-glow", deps.moreContrast.matches);
    }

    /* Apply a plate's presentation: mount or unmount the scene, set its
       attributes, and show the controls that apply. */
    function render(plate: Plate): void {
      const shown = presentation(mode(), plate.state);
      const wantMount = canMount(plate, shown);
      if (!wantMount) unmount(plate);
      // The words go in first: a failure may move focus to them next.
      const words =
        plate.state.paused && shown.live ? "Paused" : statusWords(plate, shown, wantMount);
      plate.status.textContent = words;
      showControls(plate, shown);
      plate.figure.dataset.wfPlateState = plate.state.failed
        ? "fallback"
        : (words || "waiting").toLowerCase();
      if (!wantMount) return;
      load(plate.figure.dataset.wfPlateRuntime ?? "").then(
        () => attach(plate),
        () => {
          plate.state.failed = true;
          render(plate);
        },
      );
    }

    function renderAll(): void {
      updateMotion();
      for (const plate of plates) render(plate);
    }

    /* Tie one mounted, driven plate to the scroll position. Under reduced
       motion every driven attribute is cleared instead. */
    function drivePlate(
      plate: Plate,
      element: HTMLElement,
      spec: string,
      viewHeight: number,
    ): void {
      if (mode() !== "normal") {
        for (const name of DRIVEN_ATTRIBUTES) element.removeAttribute(name);
        return;
      }
      if (plate.state.paused) return;
      const box = plate.figure.getBoundingClientRect();
      const progress = (viewHeight - box.top) / (viewHeight + box.height || 1);
      for (const [name, value] of Object.entries(driven(spec, progress))) {
        element.setAttribute(name, value);
      }
    }

    function drive(viewHeight: number): void {
      for (const plate of plates) {
        const spec = plate.figure.dataset.wfDrive;
        if (spec && plate.element) drivePlate(plate, plate.element, spec, viewHeight);
      }
    }

    /* Play under reduced motion: opt this one plate in, and keep focus on a
       control that is still there. */
    function onPlay(plate: Plate): void {
      plate.state.optIn = true;
      plate.state.paused = false;
      plate.state.visible = true;
      render(plate);
      plate.still.focus();
    }

    function onStill(plate: Plate): void {
      plate.state.optIn = false;
      unmount(plate);
      render(plate);
      plate.play.focus();
    }

    function onPause(plate: Plate): void {
      plate.state.paused = !plate.state.paused;
      plate.element?.toggleAttribute("paused", plate.state.paused);
      render(plate);
    }

    for (const figure of figures) {
      const stage = figure.querySelector<HTMLElement>("[data-wf-plate-stage]");
      const poster = figure.querySelector<HTMLImageElement>("[data-wf-plate-poster]");
      const controls = figure.querySelector<HTMLElement>("[data-wf-plate-controls]");
      const play = figure.querySelector<HTMLButtonElement>("[data-wf-plate-play]");
      const still = figure.querySelector<HTMLButtonElement>("[data-wf-plate-still]");
      const pause = figure.querySelector<HTMLButtonElement>("[data-wf-plate-pause]");
      const status = figure.querySelector<HTMLElement>("[data-wf-plate-status]");
      if (!stage || !poster || !controls || !play || !still || !pause || !status) continue;
      const plate: Plate = {
        figure,
        stage,
        controls,
        play,
        still,
        pause,
        status,
        element: null,
        seen: 0,
        state: { optIn: false, visible: false, failed: !deps.webgl, paused: false },
      };
      plates.push(plate);
      play.addEventListener("click", () => onPlay(plate));
      still.addEventListener("click", () => onStill(plate));
      pause.addEventListener("click", () => onPause(plate));
    }

    toggle?.addEventListener("click", () => {
      choice = mode() === "normal" ? "static" : "animate";
      try {
        deps.storage?.setItem(MOTION_KEY, choice);
      } catch {
        // The current page still follows the visitor's choice.
      }
      renderAll();
    });

    const observer = deps.observe((entries) => {
      for (const entry of entries) {
        const plate = plates.find((p) => p.figure === entry.target);
        if (!plate) continue;
        plate.state.visible = entry.isIntersecting;
        if (entry.isIntersecting) plate.seen = ++clock;
        render(plate);
      }
    });
    for (const plate of plates) observer.observe(plate.figure);

    /* A change to reduce stops everything and forgets every opt-in; a change
       back lets plates in view play again. */
    deps.reducedMotion.addEventListener("change", () => {
      if (mode() === "reduced") {
        for (const plate of plates) {
          plate.state.optIn = false;
          unmount(plate);
        }
      }
      renderAll();
    });

    /* A change of contrast preference re-sets the glow on every live plate;
       a plate mounted later reads the current answer in `attach`. */
    deps.moreContrast.addEventListener("change", () => {
      for (const plate of plates) {
        plate.element?.toggleAttribute("low-glow", deps.moreContrast.matches);
      }
    });

    /* The hero starts loading the runtime at once rather than at first
       intersection, so its scene is ready as soon as it can be drawn. */
    const eager = plates.find((p) => p.figure.hasAttribute("data-wf-plate-eager"));
    if (eager && mode() === "normal" && !eager.state.failed) {
      load(eager.figure.dataset.wfPlateRuntime ?? "").catch(() => undefined);
    }

    renderAll();
    return { plates, sync: renderAll, drive };
  }

  /* Wire the page's plates with the browser's own dependencies. */
  function init(): void {
    const storage = browserStorage();
    const observerAvailable = typeof window.IntersectionObserver === "function";
    const controller = createPlateController({
      document,
      reducedMotion: window.matchMedia("(prefers-reduced-motion: reduce)"),
      moreContrast: window.matchMedia("(prefers-contrast: more), (forced-colors: active)"),
      observe: (callback) =>
        observerAvailable
          ? new IntersectionObserver(callback, { rootMargin: "200px 0px" })
          : { observe() {} },
      loadRuntime: (url) =>
        import(url).then(() => customElements.whenDefined("wireframe-plate")).then(() => undefined),
      webgl: observerAvailable && typeof window.WebGL2RenderingContext === "function",
      storage,
    });
    if (!document.querySelector("[data-wf-drive]")) return;
    let queued = false;
    const update = () => {
      queued = false;
      controller.drive(window.innerHeight);
    };
    const request = () => {
      if (queued) return;
      queued = true;
      window.requestAnimationFrame(update);
    };
    window.addEventListener("scroll", request, { passive: true });
    window.addEventListener("resize", request, { passive: true });
    // A plate mounts after the runtime loads; drive it from its first frame.
    document.addEventListener("plate-state", request, true);
    request();
  }

  if (
    typeof document !== "undefined" &&
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    (typeof module === "undefined" || !module.exports)
  ) {
    applyInitialMotion();
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      presentation,
      driven,
      createPlateController,
      MAX_LIVE,
    };
  }
})();
