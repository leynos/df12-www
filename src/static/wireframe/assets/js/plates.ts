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
 * `presentation`, `driven`, and `evictionCandidate` are pure queries, exported with the controller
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
    /** A mounted scene is waiting for its WebGL context to return. */
    recovering: boolean;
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
    if (state.recovering) {
      return {
        live: true,
        allowMotion: state.optIn,
        showControls: true,
        showPlay: false,
        showStill: false,
        showPause: false,
        status: "Graphics interrupted; waiting for the illustration to resume.",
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

  /* The header owns the visitor's explicit choice; callers only ask for the
     effective mode. Keeping the write here also covers blocked storage. */
  function motionPreference(deps: PlateDeps, toggle: HTMLButtonElement | null) {
    let choice = readChoice(deps.storage);
    const mode = (): Mode => selectedMode(choice, deps.reducedMotion.matches);
    const explicitlyAnimating = () => choice === "animate";
    function show(): void {
      const active = mode() === "normal";
      deps.document.documentElement.dataset.wfMotion = active ? "animate" : "static";
      if (toggle) {
        toggle.hidden = false;
        toggle.setAttribute("aria-pressed", active ? "true" : "false");
      }
    }
    function choose(): void {
      choice = mode() === "normal" ? "static" : "animate";
      try {
        deps.storage?.setItem(MOTION_KEY, choice);
      } catch {
        // The current page still follows the visitor's choice.
      }
    }
    return { mode, explicitlyAnimating, show, choose };
  }

  /* One runtime load is shared by every plate; rejection is reported once to
     the composition root, which owns the figures and their fallback state. */
  function runtimeLoader(loadRuntime: PlateDeps["loadRuntime"], onFailure: () => void) {
    let runtime: Promise<void> | null = null;
    return (url: string): Promise<void> => {
      if (!runtime) {
        runtime = loadRuntime(url);
        runtime.catch(onFailure);
      }
      return runtime;
    };
  }

  /* Pick an out-of-view renderer without changing any plate. A visible plate
     is never evicted, even when the soft cap has been reached. */
  function evictionCandidate<
    T extends { element: HTMLElement | null; state: { visible: boolean }; seen: number },
  >(plates: readonly T[], except: T, limit = MAX_LIVE): T | null {
    const mounted = plates.filter((plate) => plate.element);
    if (mounted.length < limit) return null;
    return mounted.reduce<T | null>((oldest, plate) => {
      if (plate === except || plate.state.visible) return oldest;
      return !oldest || plate.seen < oldest.seen ? plate : oldest;
    }, null);
  }

  function canMount(plate: Plate, shown: Presentation): boolean {
    if (!shown.live) return false;
    if (plate.element) return true;
    return plate.state.visible && !plate.state.paused;
  }

  function statusWords(plate: Plate, shown: Presentation, wantMount: boolean): string {
    if (plate.state.recovering) return shown.status;
    if (plate.state.paused && shown.live) return "Paused";
    const reported = plate.element ? ELEMENT_STATUS[plate.element.dataset.state ?? ""] : undefined;
    if (reported) return reported;
    if (wantMount) return "Loading";
    return shown.live ? "" : shown.status;
  }

  function focusTarget(
    plate: Plate,
    mode: Mode,
    toggle: HTMLButtonElement | null,
  ): HTMLButtonElement | null {
    if (mode === "static") return toggle;
    return [plate.pause, plate.still, plate.play].find((button) => !button.hidden) ?? null;
  }

  function restoreFocus(
    plate: Plate,
    focused: Element | null,
    mode: Mode,
    toggle: HTMLButtonElement | null,
  ): void {
    const waiting = plate.state.failed || plate.state.recovering;
    const returning = focused === plate.status && !waiting;
    const focusedButton = [plate.play, plate.still, plate.pause].find(
      (button) => button === focused,
    );
    if (!returning && !focusedButton?.hidden) return;
    if (waiting) {
      plate.status.tabIndex = -1;
      plate.status.focus();
      return;
    }
    focusTarget(plate, mode, toggle)?.focus();
  }

  /* Map a presentation to the light-DOM status and controls. Status is set
     first because it becomes the focus target when a failed button vanishes. */
  function showPresentation(
    plate: Plate,
    shown: Presentation,
    wantMount: boolean,
    context: { focused: Element | null; mode: Mode; toggle: HTMLButtonElement | null },
  ): void {
    const words = statusWords(plate, shown, wantMount);
    plate.status.textContent = words;
    plate.controls.hidden = !shown.showControls;
    plate.play.hidden = !shown.showPlay;
    plate.still.hidden = !shown.showStill;
    plate.pause.hidden = !shown.showPause;
    plate.pause.textContent = plate.state.paused ? "Resume illustration" : "Pause illustration";
    plate.figure.toggleAttribute("data-wf-plate-paused", plate.state.paused && shown.showPause);
    plate.figure.dataset.wfPlateState =
      plate.state.failed || plate.state.recovering
        ? "fallback"
        : (words || "waiting").toLowerCase();
    restoreFocus(plate, context.focused, context.mode, context.toggle);
  }

  function drivePlate(
    plate: Plate,
    element: HTMLElement,
    spec: string,
    context: { viewHeight: number; mode: Mode },
  ): void {
    if (context.mode !== "normal") {
      for (const name of DRIVEN_ATTRIBUTES) element.removeAttribute(name);
      return;
    }
    if (plate.state.paused) return;
    const box = plate.figure.getBoundingClientRect();
    const progress = (context.viewHeight - box.top) / (context.viewHeight + box.height || 1);
    for (const [name, value] of Object.entries(driven(spec, progress))) {
      element.setAttribute(name, value);
    }
  }

  /* Wire every `[data-wf-plate]` figure in the document. Mounting, rendering,
     and callbacks share this scope because an observer, button, or async load
     can change whether the same plate may still mount before its turn runs.
     Returns the plates and a `sync` hook for tests. */
  function createPlateController(deps: PlateDeps) {
    const doc = deps.document;
    const figures = Array.from(doc.querySelectorAll<HTMLElement>("[data-wf-plate]"));
    const plates: Plate[] = [];
    let clock = 0;
    const toggle = doc.querySelector<HTMLButtonElement>("[data-wf-motion-toggle]");
    const motion = motionPreference(deps, toggle);
    const mode = motion.mode;
    const load = runtimeLoader(deps.loadRuntime, () => {
      for (const plate of plates) plate.state.failed = true;
      renderAll();
    });

    function unmount(plate: Plate): void {
      if (!plate.element) return;
      plate.element.remove();
      plate.element = null;
      plate.state.recovering = false;
      plate.figure.dataset.wfPlateLive = "false";
    }

    function mount(plate: Plate): void {
      if (plate.element) return;
      const idle = evictionCandidate(plates, plate);
      if (idle) unmount(idle);
      const element = doc.createElement("wireframe-plate");
      element.setAttribute("plate", plate.figure.dataset.wfPlate ?? "");
      element.setAttribute("aria-hidden", "true");
      element.className = "wf-plate__live";
      // `plate-state` does not bubble, so it is heard on the element itself.
      element.addEventListener("plate-state", (event) => {
        const detail = (event as CustomEvent<string>).detail;
        if (detail === "fallback") plate.state.failed = true;
        if (detail === "context-lost") plate.state.recovering = true;
        else if (detail !== "fallback") plate.state.recovering = false;
        render(plate);
      });
      plate.element = element;
      plate.stage.append(element);
      plate.figure.dataset.wfPlateLive = "true";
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
        now.allowMotion || (motion.explicitlyAnimating() && deps.reducedMotion.matches),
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
      showPresentation(plate, shown, wantMount, {
        focused: doc.activeElement,
        mode: mode(),
        toggle,
      });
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
      motion.show();
      for (const plate of plates) render(plate);
    }

    function drive(viewHeight: number): void {
      for (const plate of plates) {
        const spec = plate.figure.dataset.wfDrive;
        if (spec && plate.element) {
          drivePlate(plate, plate.element, spec, { viewHeight, mode: mode() });
        }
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
        state: {
          optIn: false,
          visible: false,
          failed: !deps.webgl,
          recovering: false,
          paused: false,
        },
      };
      plates.push(plate);
      play.addEventListener("click", () => onPlay(plate));
      still.addEventListener("click", () => onStill(plate));
      pause.addEventListener("click", () => onPause(plate));
    }

    toggle?.addEventListener("click", () => {
      motion.choose();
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
      evictionCandidate,
      createPlateController,
      MAX_LIVE,
    };
  }
})();
