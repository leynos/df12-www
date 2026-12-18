/**
 * @file Tests for the pgtestkit copy-control enhancement.
 *
 * The DOM suite mounts a command panel and a sample panel shaped like the
 * `command` and `sample` macros in `templates/pgtestkit/_code.jinja`, evaluates the compiled script against
 * the global happy-dom document, and checks each button lands in its slot,
 * names what it copies, and copies the right text. The controller suite
 * drives `createCopyController` through a manually advanced clock and fake
 * clipboards, so every outcome and the reset are observed when they fall due.
 * The document suite replaces `navigator.clipboard`, and every test restores
 * it afterwards, so no later suite inherits a recording fake.
 */
import { afterEach, describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import fc from "fast-check";

const require = createRequire(import.meta.url);
const SCRIPT = join("public", "pgtestkit", "assets", "js", "copy-code.js");
const { stripPrompts, copyLabel, panelText, createCopyController, RESET_MS, ANNOUNCE_DELAY_MS } =
  require(`../../${SCRIPT}`);

/* The panels the macros render, reduced to the attributes the script reads.
   The command panel carries its typed prompt and a line of expected output. */
const FIXTURE = `
  <div class="pk-code" data-pk-copy="console" data-pk-copy-label="Run the tests">
    <div class="pk-code__bar"><span>Run the tests</span><span data-pk-copy-slot></span></div>
    <div class="pk-code__scroll"><div class="pk-syntax"><pre><code>$ cargo test
</code></pre></div></div>
    <div class="pk-code__output"><samp>test connects_to_postgres ... ok</samp></div>
  </div>
  <div class="pk-code" data-pk-copy="text" data-pk-copy-label="tests/database.rs" data-pk-sample="first-test/tests/database.rs">
    <div class="pk-code__bar"><span>tests/database.rs</span><span data-pk-copy-slot></span></div>
    <div class="pk-code__scroll"><div class="pk-syntax"><pre><code>let cluster = TestCluster::new()?;
</code></pre></div></div>
  </div>
`;

/* The navigator's own `clipboard` property before a test replaced it:
   `undefined` while untouched, `{ descriptor }` once replaced, where the
   descriptor is itself `undefined` if the property was inherited. */
let savedClipboard;

/* Replace `navigator.clipboard` with `value`, remembering the original once. */
function installClipboard(value) {
  if (!savedClipboard) {
    savedClipboard = { descriptor: Object.getOwnPropertyDescriptor(navigator, "clipboard") };
  }
  Object.defineProperty(navigator, "clipboard", { configurable: true, value });
}

/* Put back the clipboard `installClipboard` replaced, or remove the own
   property it added so the inherited one shows through again. */
function restoreClipboard() {
  if (!savedClipboard) return;
  const { descriptor } = savedClipboard;
  savedClipboard = undefined;
  if (descriptor) {
    Object.defineProperty(navigator, "clipboard", descriptor);
  } else {
    delete navigator.clipboard;
  }
}

afterEach(restoreClipboard);

/* Mount the fixture, install a recording clipboard, and run the script. */
function mountWithClipboard() {
  document.body.innerHTML = FIXTURE;
  const written = [];
  installClipboard({
    writeText: (text) => {
      written.push(text);
      return Promise.resolve();
    },
  });
  // The compiled script is a classic IIFE; evaluating it runs `init`
  // immediately because the document has finished loading.
  new Function("module", readFileSync(SCRIPT, "utf8"))(undefined);
  return written;
}

/* Let the clipboard promise settle and the button report. */
function settle() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

/* A controllable stand-in for setTimeout and clearTimeout. */
function fakeClock() {
  let now = 0;
  let nextId = 1;
  const timers = new Map();
  return {
    setTimeout(fn, ms) {
      const id = nextId++;
      timers.set(id, { at: now + ms, fn });
      return id;
    },
    clearTimeout(id) {
      timers.delete(id);
    },
    advance(ms) {
      now += ms;
      const due = [...timers.entries()]
        .filter(([, timer]) => timer.at <= now)
        .sort((a, b) => a[1].at - b[1].at);
      for (const [id, timer] of due) {
        if (timers.delete(id)) {
          timer.fn();
        }
      }
    },
  };
}

/* A clipboard whose writes resolve or reject, recording what they were given. */
function fakeClipboard(outcome) {
  const written = [];
  return {
    written,
    writeText(text) {
      written.push(text);
      return outcome === "resolve" ? Promise.resolve() : Promise.reject(new Error("denied"));
    },
  };
}

/* Build the controller over the fixture, a fake clock, and `clipboard`,
   which may be undefined to model an insecure context. */
function harness(clipboard) {
  document.body.innerHTML = FIXTURE;
  const clock = fakeClock();
  const controller = createCopyController({ document, clock, getClipboard: () => clipboard });
  return { clock, controller };
}

/* A reference for one line: drop a single leading `$ ` prompt, if any. */
function stripOnePrompt(line) {
  return /^\$ /.test(line) ? line.slice(2) : line;
}

/* A line of text without a newline, biased toward prompt-like prefixes so
   the property exercises `$ `, `$$ `, ` $ `, and a bare `$`. */
const lineArb = fc
  .tuple(fc.constantFrom("", "$ ", "$", "$$ ", " $ ", "$ $ "), fc.string())
  .map(([prefix, body]) => `${prefix}${body}`.replaceAll("\n", ""));

describe("the pure helpers", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  test("stripPrompts removes a typed prompt from each command line only", () => {
    expect(stripPrompts("$ cargo test\noutput\n$ cargo run")).toBe("cargo test\noutput\ncargo run");
    expect(stripPrompts("echo $ HOME")).toBe("echo $ HOME");
  });

  test("stripPrompts treats every line independently of its neighbours", () => {
    fc.assert(
      fc.property(fc.array(lineArb, { minLength: 1, maxLength: 12 }), (lines) => {
        expect(stripPrompts(lines.join("\n"))).toBe(lines.map(stripOnePrompt).join("\n"));
      }),
    );
  });

  test("copyLabel names every outcome in words", () => {
    expect(copyLabel("idle")).toBe("Copy");
    expect(copyLabel("copied")).toBe("Copied");
    expect(copyLabel("failed")).toBe("Copy failed");
    expect(copyLabel("unavailable")).toBe("Copy unavailable");
  });

  test("panelText drops trailing newlines and reads nothing from an empty panel", () => {
    document.body.innerHTML = `
      <div id="text" data-pk-copy="code"><pre>let x = 1;\n\n</pre></div>
      <div id="empty" data-pk-copy="code"><span data-pk-copy-slot></span></div>`;
    expect(panelText(document.getElementById("text"))).toBe("let x = 1;");
    expect(panelText(document.getElementById("empty"))).toBe("");
  });
});

describe("the copy controls in the document", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  test("each marked panel gets one labelled button in its slot", () => {
    mountWithClipboard();
    const buttons = document.querySelectorAll("[data-pk-copy-slot] > button.pk-copy");
    expect(buttons.length).toBe(2);
    expect(buttons[0].getAttribute("aria-label")).toBe("Copy Run the tests");
    expect(buttons[1].getAttribute("aria-label")).toBe("Copy tests/database.rs");
    expect(buttons[0].type).toBe("button");
  });

  test("a command panel copies the command without its prompt or output", async () => {
    const written = mountWithClipboard();
    document.querySelectorAll("button.pk-copy")[0].click();
    await settle();
    expect(written).toEqual(["cargo test"]);
    expect(document.querySelectorAll("button.pk-copy")[0].textContent).toBe("Copied");
  });

  test("a sample copies its code as shown", async () => {
    const written = mountWithClipboard();
    document.querySelectorAll("button.pk-copy")[1].click();
    await settle();
    expect(written).toEqual(["let cluster = TestCluster::new()?;"]);
  });
});

describe("the copy controller", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  test("a document without marked panels gets no live region", () => {
    document.body.innerHTML = "<pre>plain</pre>";
    const controller = createCopyController({
      document,
      clock: fakeClock(),
      getClipboard: () => undefined,
    });
    expect(controller).toBeNull();
    expect(document.querySelector("[role='status']")).toBeNull();
  });

  test("an absent clipboard says copying is unavailable, then resets", async () => {
    const { clock, controller } = harness(undefined);
    const [first] = controller.buttons;
    await first.copy();
    expect(first.button.textContent).toBe("Copy unavailable");
    expect(first.button.getAttribute("aria-label")).toBe("Copy unavailable Run the tests");
    clock.advance(ANNOUNCE_DELAY_MS);
    expect(controller.announcer.textContent).toBe("Copy unavailable");
    clock.advance(RESET_MS);
    expect(first.button.textContent).toBe("Copy");
    expect(first.button.getAttribute("aria-label")).toBe("Copy Run the tests");
  });

  test("a refused write says the copy failed", async () => {
    const clipboard = fakeClipboard("reject");
    const { controller } = harness(clipboard);
    const [, second] = controller.buttons;
    await second.copy();
    expect(clipboard.written).toHaveLength(1);
    expect(second.button.textContent).toBe("Copy failed");
    expect(second.button.getAttribute("aria-label")).toBe("Copy failed tests/database.rs");
  });

  test("a second copy restarts the reset pause", async () => {
    const { clock, controller } = harness(fakeClipboard("resolve"));
    const [first] = controller.buttons;
    await first.copy();
    clock.advance(RESET_MS - 1);
    await first.copy();
    clock.advance(RESET_MS - 1);
    expect(first.button.textContent).toBe("Copied");
    expect(first.button.getAttribute("aria-label")).toBe("Copied Run the tests");
    clock.advance(1);
    expect(first.button.textContent).toBe("Copy");
  });

  test("an older rejected copy does not overwrite a newer success", async () => {
    const pending = [];
    const clipboard = {
      writeText() {
        return new Promise((resolve, reject) => {
          pending.push({ resolve, reject });
        });
      },
    };
    const { clock, controller } = harness(clipboard);
    const [first] = controller.buttons;
    const firstAttempt = first.copy();
    const secondAttempt = first.copy();

    pending[1].resolve();
    await secondAttempt;
    expect(first.button.textContent).toBe("Copied");

    pending[0].reject(new Error("stale failure"));
    await firstAttempt;
    expect(first.button.textContent).toBe("Copied");
    expect(first.button.getAttribute("aria-label")).toBe("Copied Run the tests");
    clock.advance(ANNOUNCE_DELAY_MS);
    expect(controller.announcer.textContent).toBe("Copied");
  });
});
