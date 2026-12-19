/**
 * @file Tests for the links that choose a pgtestkit example.
 *
 * The markup is shaped like the home page's: a radio group, and a link
 * elsewhere that names one of its values. The script has to check the named
 * radio button without cancelling the link's own jump to the section.
 */
import { afterEach, describe, expect, test } from "bun:test";
import { createRequire } from "node:module";
import { join } from "node:path";

const require = createRequire(import.meta.url);
const { chooseExample, wireLinks } = require(
  `../../${join("public", "pgtestkit", "assets", "js", "choose-example.js")}`,
);

/* Mount a two-example radio group and a link that names `choice`. */
function mount(choice) {
  document.body.innerHTML = `
    <a href="#examples" data-pk-choose="${choice}">See one with Diesel</a>
    <input type="radio" name="example" value="templates" checked>
    <input type="radio" name="example" value="diesel">`;
  wireLinks(document);
  return document.querySelector("a");
}

/* The value of the example that is checked. */
function chosen() {
  return document.querySelector('input[name="example"]:checked').value;
}

/* Click `link`, returning whether its own jump was left to go ahead. */
function click(link) {
  return link.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("a link that names an example", () => {
  test("checks it and still follows the link", () => {
    const link = mount("diesel");
    expect(click(link)).toBe(true);
    expect(chosen()).toBe("diesel");
  });

  test("leaves the choice alone when no example has that name", () => {
    const link = mount("sqlx");
    expect(click(link)).toBe(true);
    expect(chosen()).toBe("templates");
  });
});

test("chooseExample reports whether the example exists", () => {
  mount("diesel");
  expect(chooseExample(document, "diesel")).toBe(true);
  expect(chooseExample(document, "sqlx")).toBe(false);
});
