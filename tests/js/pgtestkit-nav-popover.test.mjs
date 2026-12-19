/**
 * @file Tests for closing pgtestkit's navigation popover at desktop widths.
 *
 * The unit suite drives `wireNavPopover` and `closeIfOpen` with fake
 * media-query listeners and popover elements, checking that widening across
 * the `64rem` breakpoint hides an open menu and ignores a closed one.
 */
import { afterEach, describe, expect, test } from "bun:test";
import { createRequire } from "node:module";
import { join } from "node:path";

const require = createRequire(import.meta.url);
const SCRIPT = join("public", "pgtestkit", "assets", "js", "nav-popover.js");
const { DESKTOP_QUERY, closeIfOpen, wireNavPopover } = require(`../../${SCRIPT}`);

/* A fake matchMedia host whose query state can be toggled by tests. */
function fakeHost(initialMatches) {
  let listener = null;
  let observedQuery = null;
  const media = {
    matches: initialMatches,
    addEventListener(type, fn) {
      if (type === "change") {
        listener = fn;
      }
    },
  };
  return {
    get query() {
      return observedQuery;
    },
    host: {
      matchMedia(query) {
        observedQuery = query;
        return media;
      },
    },
    trigger(matches) {
      media.matches = matches;
      if (listener) {
        listener({ matches });
      }
    },
  };
}

/* Install a minimal `[data-pk-nav-popover]` element with stubbed popover methods. */
function mountNav(initiallyOpen) {
  document.body.innerHTML = '<ul id="pk-primary-nav" data-pk-nav-popover popover></ul>';
  const nav = document.querySelector("[data-pk-nav-popover]");
  let open = initiallyOpen;
  let hides = 0;
  nav.matches = (selector) => selector === ":popover-open" && open;
  nav.hidePopover = () => {
    hides += 1;
    open = false;
  };
  return {
    nav,
    isOpen: () => open,
    setOpen: (value) => {
      open = value;
    },
    hideCount: () => hides,
  };
}

describe("pgtestkit navigation popover", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  test("returns false when [data-pk-nav-popover] is absent", () => {
    document.body.innerHTML = '<ul id="pk-primary-nav" popover></ul>';
    const { host } = fakeHost(false);
    expect(wireNavPopover(document, host)).toBe(false);
  });

  test("closes an open popover when the viewport crosses to desktop width", () => {
    const state = mountNav(true);
    const media = fakeHost(false);
    expect(wireNavPopover(document, media.host)).toBe(true);
    expect(media.query).toBe(DESKTOP_QUERY);
    expect(state.hideCount()).toBe(0);

    media.trigger(true);
    expect(state.hideCount()).toBe(1);
    expect(state.isOpen()).toBe(false);
  });

  test("does not call hidePopover when the popover is already closed", () => {
    const state = mountNav(false);
    const media = fakeHost(false);
    wireNavPopover(document, media.host);

    media.trigger(true);
    expect(state.hideCount()).toBe(0);
  });

  test("closes an open popover immediately if already at desktop width", () => {
    const state = mountNav(true);
    const media = fakeHost(true);
    wireNavPopover(document, media.host);

    expect(state.hideCount()).toBe(1);
    expect(state.isOpen()).toBe(false);
  });

  test("closeIfOpen tolerates elements without popover support", () => {
    const el = document.createElement("ul");
    expect(() => closeIfOpen(el)).not.toThrow();
  });
});
