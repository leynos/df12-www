/**
 * @file Closes the pgtestkit primary-navigation popover at desktop widths.
 *
 * Below `64rem`, the navigation list marked with `data-pk-nav-popover` opens
 * as a native popover in the browser's top layer. If the visitor widens the
 * viewport past `64rem` while it is open, CSS alone cannot pull it out of the
 * top layer: a top-layer element computes `position: static` to `absolute`,
 * leaving the list detached from the masthead's flex row. Listening on the
 * `(width >= 64rem)` media query and calling `hidePopover()` returns the list
 * to the bar.
 */
(() => {
  "use strict";

  var DESKTOP_QUERY = "(width >= 64rem)";
  var NAV_SELECTOR = "[data-pk-nav-popover]";

  /* Minimal media-query surface the listener reads; supplied by `window` in
     the browser and by a small fake in the Bun tests. */
  interface MediaQueryLike {
    matches: boolean;
    addEventListener(type: "change", listener: (event: { matches: boolean }) => void): void;
  }

  /* Host window contract for `wireNavPopover`. */
  interface PopoverHost {
    matchMedia(query: string): MediaQueryLike;
  }

  /* Hide `nav` when it is currently open as a popover. */
  function closeIfOpen(nav: HTMLElement): void {
    if (typeof nav.hidePopover !== "function") {
      return;
    }
    try {
      if (nav.matches(":popover-open")) {
        nav.hidePopover();
      }
    } catch {
      // Older engines without `:popover-open` or popover support; ignore.
    }
  }

  /* Wire the `[data-pk-nav-popover]` element in `doc` to close whenever `host`
     reaches desktop width. Returns whether the listener was attached. */
  function wireNavPopover(doc: Document, host: PopoverHost): boolean {
    const nav = doc.querySelector<HTMLElement>(NAV_SELECTOR);
    if (!nav || typeof host.matchMedia !== "function") {
      return false;
    }
    const media = host.matchMedia(DESKTOP_QUERY);
    const onChange = (event: { matches: boolean }): void => {
      if (event.matches) {
        closeIfOpen(nav);
      }
    };
    media.addEventListener("change", onChange);
    if (media.matches) {
      closeIfOpen(nav);
    }
    return true;
  }

  function init(): void {
    wireNavPopover(document, window);
  }

  if (typeof document !== "undefined" && typeof window !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      DESKTOP_QUERY: DESKTOP_QUERY,
      closeIfOpen: closeIfOpen,
      wireNavPopover: wireNavPopover,
    };
  }
})();
