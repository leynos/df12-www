/**
 * @file Lets a link elsewhere on the page choose a pgtestkit example.
 *
 * The examples are radio buttons and CSS, and switch without this script. A
 * link cannot check a radio button, though, so a link that names an example
 * (`data-pk-choose="diesel"`) would otherwise reach the section and show
 * whichever example was already chosen. This checks the named one first and
 * lets the link's own jump go ahead.
 */
(() => {
  "use strict";

  /* Check the radio button for `key` in `doc`. Returns whether there is one. */
  function chooseExample(doc: Document, key: string): boolean {
    for (const input of doc.querySelectorAll<HTMLInputElement>('input[name="example"]')) {
      if (input.value === key) {
        input.checked = true;
        return true;
      }
    }
    return false;
  }

  /* Wire every link in `doc` that names an example. */
  function wireLinks(doc: Document): void {
    for (const link of doc.querySelectorAll<HTMLAnchorElement>("a[data-pk-choose]")) {
      link.addEventListener("click", () => {
        chooseExample(doc, link.dataset.pkChoose ?? "");
      });
    }
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => wireLinks(document));
    } else {
      wireLinks(document);
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { chooseExample: chooseExample, wireLinks: wireLinks };
  }
})();
