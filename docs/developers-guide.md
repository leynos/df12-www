# Developer's guide

This guide is for maintainers and contributors working on the df12 Productions
website generator, its sub-site templates, stylesheets, and browser-side
scripts. It covers how to build and serve the site locally, how generated and
hand-crafted files are separated, how the Pygments syntax highlighting for the
Episodic, Netsuke, Stilyagi, Cuprum, and rstest-bdd sub-sites are generated,
the shared Jinja macros and the component classes they pair with, the
convention used for browser-side components, the cascade quirks introduced by
the Netsuke sub-site's use of the Tailwind Play content delivery network (CDN),
how accessibility is checked, and the code behind the deploy commands and their
credential pre-flight. It does not restate the deployment procedure or the
OpenTofu guidance, which live in the [deployment guide](deploy.md) and
[`AGENTS.md`](../AGENTS.md).

For the shape of the repository, see [Repository layout](repository-layout.md).
For the generator's architecture and extension points, see
[df12 Pages App Design](df12-pages-app-design.md). For Tailwind and daisyUI
conventions used by the main site, the mxd sub-site, and the Episodic sub-site,
see the [Tailwind v4 guide](tailwind-v4-guide.md) and the
[daisyUI v5 guide](daisyui-v5-guide.md). For the design of the browser-side
scripts' compile and typecheck pipeline, see the
[Browser Script Build Pipeline](browser-script-build-pipeline.md).
Documentation formatting itself follows the
[documentation style guide](documentation-style-guide.md).

## 1. Scope and audience

This document is the operating manual for people changing the generator, a
sub-site's templates or stylesheets, or a browser-side script — not the place
to relitigate why the system is shaped the way it is. Design rationale for the
generator lives in [df12 Pages App Design](df12-pages-app-design.md); design
rationale for a specific change lives in its execution plan under
`docs/execplans/`.

## 2. Build and serve

Run `uv python install` and `uv sync --locked` from the checkout. The project
pins free-threaded CPython 3.15.2 and the CLI requires the GIL to be disabled.
A fresh Linux x86-64 development environment needs a C compiler for the locked
`msgspec` test dependency.

`make build-release` builds the sdist and wheel through `scripts/uv_gate.py`,
running `pyproject-build` from the pinned `build==1.6.1`, on the interpreter
named by `.python-version`. The Makefile reads that file into `PROJECT_PYTHON`
once and passes it to both `build-release` and `interrogate`, so the packaging
and docstring gates use the same interpreter a checkout selects for the site.
`MarkupSafe` is pinned to `>=3.0,<4` in `pyproject.toml`. The template layer
calls it directly for HTML escaping, so the upper bound keeps an unlocked
install from picking up a future major release whose escaping behaviour has not
been reviewed.

`bun run build` runs the full pipeline in a fixed order, because each step
depends on the last:

```bash
bun run build              # build:static, build:js, build:css, build:images, build:pages, build:search, build:static
bun run build:static       # copy src/static/ verbatim, except .ts (scripts/copy-static.ts)
bun run build:js           # compile the browser scripts to public/ (scripts/compile-browser-scripts.ts)
bun run build:css          # compile every Tailwind entrypoint: main, mxd, Episodic, Weaver, Stilyagi, Netsuke,
                           # Cuprum, rstest-bdd, femtologging, wireframe, and pgtestkit
bun run build:css:mxd      # just the mxd entrypoint, for iterating on one sub-site
bun run build:css:episodic # just the Episodic entrypoint
bun run build:css:weaver   # just the Weaver entrypoint
bun run build:css:stilyagi # just the Stilyagi entrypoint
bun run build:css:netsuke  # just the Netsuke entrypoint
bun run build:css:cuprum   # just the Cuprum entrypoint
bun run build:css:rstest-bdd # just the rstest-bdd entrypoint
bun run build:css:wireframe # just the wireframe entrypoint
bun run build:css:pgtestkit # just the pgtestkit entrypoint
bun run build:images       # generate responsive image variants (scripts/generate-image-variants.ts)
bun run build:pages        # uv run pages generate --all-sites
bun run build:search       # build the Netsuke and Episodic search indices
bun run check:search       # fail when the committed Episodic index has drifted
```

`build:static` runs first because `build:images` reads the source images it
places. `build:js` compiles the TypeScript under `src/static/<site>/assets/js/`
into plain `.js` at the mirrored path under `public/`; see section 6 for what
the compiler preserves and section 2.4 for the typecheck that goes with it.
`build:pages` wraps the Python generator, which can also be driven directly:

```bash
uv run pages generate --all-sites     # main site plus every sub-site
uv run pages generate --site netsuke  # one sub-site
```

To render documentation bundles concurrently, pass `--doc-workers N` or set
`INPUT_DOC_WORKERS=N` for a Bun build. The default is eight workers. Set the
count to one for a serial build. Each worker fetches and renders a whole
upstream document. The generator writes the HTML and metadata in configuration
order before building the documentation index. Set `SOURCE_DATE_EPOCH` to a
Unix timestamp to fix the UTC date rendered by the page templates. The browser
tests use the reference capture date so the width of date-bearing headings
stays reproducible.

For the free-threaded runtime and worker-count measurements, see the
[MiniJinja benchmark](minijinja-benchmark.md#free-threaded-document-workers).

`scripts/build-episodic-search-index.mjs` then reads the rendered
`public/episodic/` routes and the upstream-document manifest, writing the
committed MiniSearch projection at
`src/static/episodic/assets/search/episodic-search.json`. `build:search`
regenerates it once; `check:search` runs its `--check` mode without rebuilding
the payload. The final `build:static` copy publishes that projection to
`public/episodic/assets/search/episodic-search.json`. Run `bun run build` or
`bun run build:pages && bun run build:search && bun run build:static` after
changing an Episodic page or its documentation manifest. Run
`bun run check:search` in continuous integration (CI) or before committing an
index update to verify that the committed projection has not drifted.

`scripts/build_episodic_roadmap_data.py` projects the authoritative upstream
Episodic `docs/roadmap.md` into `templates/episodic/data/roadmap.jinja`. It uses
`scripts/episodic_roadmap_parser.py` to turn the Markdown into phase, step,
and task records, and `make site-data` runs it with
`--episodic-root $(EPISODIC_SOURCE)` before rebuilding the committed template.

`bun run dev` (or `make dev`, which builds once first) watches `src/**/*`,
`df12_pages/**/*`, `config/**/*`, `scripts/**/*`, and `pyproject.toml` with
`chokidar`, reruns `bun run build` on any change, and serves `public/` on port
8080 with caching disabled. `DF12_PORT` overrides the port, which matters when
several worktrees are served at once.

Because the watcher reruns the whole build, **no build step may write into a
directory it watches** — the build would trigger the watcher, which would rerun
the build, for as long as it was left running. The Episodic search index is the
one generated file that lives under `src/`, and
`scripts/build-episodic-search-index.mjs` skips its write when the content is
unchanged for exactly this reason; the watcher also ignores that directory as a
second guard. `test_a_build_does_not_rewrite_anything_the_dev_watcher_watches`
rebuilds an already-built tree and fails if anything under a watched root
moved, so a new step that writes into one is caught rather than discovered by
leaving `make dev` running.

A plain `http-server public/` — invoked directly, or via `bun run serve`, which
builds once and then serves without watching — has **no watcher**. Editing a
template, config file, or stylesheet after starting it has no effect on the
served output until `bun run build` (or `uv run pages generate`) is rerun by
hand. This is the usual reason a change appears not to have taken effect.

Run the commit gates with `make all`, which composes
`build check-fmt lint stylelint test test-js typecheck docs-check spelling` and
runs them sequentially rather than in parallel, since the build cache rewards
sequential runs. For a narrower check while iterating on the generator,
templates, or stylesheets:

```bash
make check-fmt lint stylelint typecheck
make test          # Python suite
make test-js       # JavaScript suite
```

For Markdown changes, run `make markdownlint` and `make nixie`. Rebuild and
inspect the rendered result as well — the Python tests render real Netsuke
templates through `ContentPageGenerator` and `SubSiteHomePageBuilder`, but they
do not build and inspect the complete published site in a real browser, so a
template change that passes every gate can still produce a broken page.

Because the gates do not exercise the site in a browser, every change to a
template, stylesheet, or page config is validated in a browser before it is
committed; §7.5, "Validating rendered pages in a browser", covers the tools and
the procedure.

### 2.1. Bun is required

Bun is not optional tooling for this repository. It runs the build, the
JavaScript tests, and Biome, so `make lint`, `make fmt`, `make test-js`, and
`make dev` all fail without it. Install it from [bun.sh](https://bun.sh); the
Makefile checks for it by name and says so plainly when it is missing.

Those same targets depend on a `node_modules` stamp that runs
`bun install --frozen-lockfile`, so a fresh clone needs no separate install
step. The install is skipped unless `package.json` or `bun.lockb` has moved,
and the stamp is written only when bun exits cleanly, so a failed install is
retried rather than mistaken for a finished one.

### 2.2. Biome

Biome is the linter and formatter for everything that is not Python or
Markdown: JavaScript, TypeScript, JSON and JSONC, HTML, and the hand-crafted
CSS. It is pinned to an exact version in `devDependencies`, so every
contributor and every gate run agrees on what the rules are.

```bash
bun run lint:js       # biome check .  — formatter, linter, and import assists
bun run lint:js:fix   # biome check --write .  — apply what Biome can fix alone
```

`make lint` runs `ruff check` and then `bun run lint:js`. `make fmt` runs
`ruff format`, `ruff check --select I --fix`, `bun run lint:js:fix`,
`bun run lint:css:fix`, `mdtablefix --in-place`, and `markdownlint-cli2 --fix`.

The Markdown wiring follows the estate baseline that leynos/concordat audits
with its `markdown-formatting-baseline` rule. `make fmt` and `make check-fmt`
call `mdtablefix` directly over the Markdown files Git selects,
`.markdownlint-cli2.jsonc` carries the canonical `config` and `ignores`
verbatim with local ignores after them, and CI lints Markdown through the
`DavidAnson/markdownlint-cli2-action` pinned to a full commit. Change a shared
rule in concordat's canon rather than here.

Neither Ruff nor ty is taken from `PATH`. Ruff is a dev dependency, so
`uv.lock` fixes its version, and `check-fmt` and `lint` run the locked
`.venv/bin/ruff` that `make build` installs; they do not provision or sync the
environment themselves and stop with a pointer to `make build` when that Ruff
is missing. ty is run with `uv tool run ty==$(TY_VERSION)`, pinned in the
`Makefile`. A new release of either therefore cannot fail the gates on code
nobody has changed. Moving to one is a deliberate change:
`uv lock --upgrade-package ruff` or a new `TY_VERSION`, committed with whatever
fixes the new release demands; after `uv lock --upgrade-package ruff`,
`make build` installs the new Ruff.

`biome check` is formatter, linter, and assists in a single pass, which has one
consequence worth remembering: **a misformatted script fails `make lint`, not
`make check-fmt`.** The target names do not imply that, so `check-fmt` carries
a comment saying where Biome's formatting is actually checked.

Run `make fmt` to apply what Biome can fix on its own, then review the findings
it leaves behind: Biome declines to make those changes unattended because they
alter what the code says rather than how it is laid out.

Where a rule genuinely should not apply, suppress it at the line with a stated
reason — `// biome-ignore lint/<group>/<rule>: why` — rather than loosening the
rule in `biome.jsonc`, which turns one considered exception into a silent
blanket. Biome rejects a reasonless suppression, and reports a suppression that
matches nothing, so a stale one will not sit there unnoticed.

`style/useForOf` is raised to an error above the recommended preset. That is
deliberate policy for this repository, not an inherited default.

### 2.3. TypeDoc

TypeDoc is the canonical documentation validator for TypeScript and ES modules
across df12 repositories. Here it runs in validation mode only — `emit` is
`none`, so it produces no site — and fails when anything it is asked to cover
lacks documentation.

```bash
bun run docs:check   # typedoc --options typedoc.json
make docs-check      # the same, in the gate; also part of `make all`
```

Two settings in `typedoc.json` do the work together, and neither is any use
alone. `validation.notDocumented` finds undocumented API;
`treatValidationWarningsAsErrors` turns that finding into a non-zero exit.
Without the second, TypeDoc reports the problem and exits zero, so the gate
looks configured and enforces nothing. `tests/js/typedoc-gate.test.mjs` pins
that behaviour against temporary fixtures.

`commentStyle` is `jsdoc`, so only `/** … */` counts as documentation; a plain
`/* … */` block is a comment. A module comment additionally needs an `@module`
tag, or TypeDoc attaches it to whatever declaration follows it and reports the
module as undocumented.

The entry points are the build-time module tree: `scripts/` and
`src/styles/plugins/`, typechecked through `tsconfig.scripts.json`, which
`typedoc.json` names explicitly. The browser scripts under `src/static/` are
outside it deliberately. They are classic scripts — an IIFE assigning to a
guarded `module.exports` — so TypeDoc resolves the export object as an
anonymous type and asks for documentation on each synthetic member, down to
names like
`export=.__type.createCopyController.__type.__type.toast.__type.announcer`.
Satisfying that would mean writing comments addressed to the type checker
rather than to a reader. Those modules are commented in the house style and
reviewed; see section 6. They are typechecked, though, by the separate gate
described in section 2.4.

### 2.4. TypeScript and the typecheck gate

See the [Browser Script Build Pipeline](browser-script-build-pipeline.md) for
the rationale behind this split and the compiler choices it makes.

Two kinds of TypeScript live in the repository, and they run in different
worlds. The build scripts under `scripts/` and the Tailwind plugin under
`src/styles/plugins/` are ES modules that Bun executes with Node and Bun at
hand. The browser scripts under `src/static/<site>/assets/js/` are classic
scripts that see the DOM and nothing else. So they are typechecked as two
projects that share one strict base:

| File                    | Covers                                                                                         |
| ----------------------- | ---------------------------------------------------------------------------------------------- |
| `tsconfig.base.json`    | The options both projects share: `strict`, `noEmit`, ES2022, `isolatedModules`                 |
| `tsconfig.browser.json` | `src/static/**/*.ts` with the DOM libraries and `types: []`, so no Node or Bun global leaks in |
| `tsconfig.scripts.json` | `scripts/**` and `src/styles/plugins/**` with the Bun types; also what TypeDoc reads           |
| `tsconfig.json`         | A solution file with no sources of its own, pointing editors at both                           |

_Table 1: The TypeScript projects and what each one covers._

`src/static/browser-globals.d.ts` declares what a classic script can reach
beyond the DOM: the guarded `module` the Bun tests `require` through, the
vendored `MiniSearch` global (typed against the identical `minisearch` release
in `devDependencies`, so the stub cannot drift from the file that ships), and
the cross-script telemetry contracts the Weaver and Episodic scripts install on
`globalThis`. Vendored files under `**/vendor/**` are excluded from both
projects, as they are from Biome.

```bash
bun run typecheck:js   # tsc -p tsconfig.browser.json && tsc -p tsconfig.scripts.json
make typecheck-js      # the same, in the gate
make typecheck         # ty over the Python, then typecheck-js
```

The gate is separate from the build on purpose. `build:js` uses swc, which
strips types without checking them, so a wrongly typed module compiles and
ships; `make typecheck` is what fails it. Both run under `make all`.

#### Configuration boundaries

`biome.jsonc` carves several trees out of scope. Each exclusion is there
because the files are written by something other than a person, and every one
carries its reasoning in the file:

| Excluded                                                 | Why                                                                                                                                                                                                                                          |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `tests/cassettes/`                                       | Betamax writes these HTTP recordings. A format gate over them would fail the moment anyone re-recorded a cassette.                                                                                                                           |
| `reference/`                                             | Kept snapshots, neither built nor shipped. Their value is that they still read the way they did when they were written.                                                                                                                      |
| `src/static/**/vendor`, `public/netsuke/assets/vendor`   | Third-party code. Not ours to restyle, and reformatting it would bury the next upstream diff.                                                                                                                                                |
| `src/static/episodic/assets/styles/syntax.css`           | The Pygments blocks are generated one rule per line. Formatting them would put the formatter and the generator in a loop, each undoing the other — see section 4.4. Only the formatter is disabled; the rest of each file is still checked.  |
| `src/styles/netsuke/himotoshi.css`                       | The Pygments blocks are generated one rule per line. Formatting them would put the formatter and the generator in a loop, each undoing the other — see section 4.4. Only the formatter is disabled; the rest of each file is still checked.  |
| `src/static/stilyagi/assets/styles/syntax.css`           | The Pygments blocks are generated one rule per line. Formatting them would put the formatter and the generator in a loop, each undoing the other — see section 4.4. Only the formatter is disabled; the rest of each file is still checked.  |
| `src/static/cuprum/assets/styles/syntax.css`             | The Pygments blocks are generated one rule per line. Formatting them would put the formatter and the generator in a loop, each undoing the other — see section 4.4. Only the formatter is disabled; the rest of each file is still checked.  |
| `src/static/rstest-bdd/assets/styles/syntax.css`         | The Pygments blocks are generated one rule per line. Formatting them would put the formatter and the generator in a loop, each undoing the other — see section 4.4. Only the formatter is disabled; the rest of each file is still checked.  |
| `src/styles/wireframe/syntax.css`                        | The whole file is generated, one rule per line, from SignalStyle. Formatting it would put the formatter and the generator in a loop, each undoing the other — see section 4.4. The formatter is off for the whole file.                      |
| `src/styles/pgtestkit/syntax.css`                        | The whole file is generated, one rule per line, from DraftingStyle and BlueprintStyle. Formatting it would put the formatter and the generator in a loop, each undoing the other — see section 4.4. The formatter is off for the whole file. |
| `src/static/episodic/assets/search/episodic-search.json` | Episodic's MiniSearch builder owns the serialized index. Reformatting it would make the committed projection differ from its generator.                                                                                                      |
| `**/*.svg`                                               | The a11y rules that fire on standalone SVGs are written for inline JSX, where the `<svg>` is part of a document's accessibility tree.                                                                                                        |
| `**/*.css` (linter only)                                 | Formatting is enforced; the CSS lint rules belong to stylelint, see section 2.5.                                                                                                                                                             |

_Table 2: The trees `biome.jsonc` holds out of scope, and why each is written
by something other than a person._

Two parser settings matter as much as the exclusions.
`css.parser.tailwindDirectives` is enabled because the Tailwind v4 entrypoints
under `src/styles/` open with `@source`, `@plugin`, and `@theme`, which Biome's
CSS parser otherwise rejects as unknown at-rules — leaving both entrypoints
unparsed and silently skipped by the formatter. And `vcs.useIgnoreFile` is on,
so `.gitignore` is honoured; that is why `reference/` needs an explicit
exclusion despite being ignored, as the file kept inside it is negated back
into tracking.

### 2.5. Stylelint

Stylelint lints the CSS: the Tailwind entrypoints and their partials under
`src/styles/`, and the hand-crafted stylesheets under `src/static/`. It is a
lint-only pass, since Biome already formats the CSS, and it is pinned to an
exact version alongside `stylelint-config-standard`, the preset it extends.

```bash
bun run lint:css       # stylelint "src/**/*.css"
bun run lint:css:fix   # the same, applying what stylelint can fix alone
make stylelint         # the gate; also part of `make all`
```

`stylelint.config.js` records every departure from the preset beside the rule,
with its reason. The Tailwind at-rules (`@apply`, `@plugin`, `@source`,
`@theme`, and the rest) are allowed by name, since stylelint knows none of them
and the entrypoints are where the theme tokens live; `@apply` is also excused
from prelude validation because its prelude is a list of utility classes. The
class pattern accepts BEM (`block__element--modifier`), the custom-property
pattern accepts Tailwind's double-hyphen namespace join
(`--text-xs--line-height`), `@import` keeps the string form Tailwind documents,
and `no-descending-specificity` is off because the sub-site stylesheets are
grouped by component, which the rule would scatter.

Where a rule genuinely should not apply, disable it at the line with a stated
reason, `/* stylelint-disable-next-line <rule> -- why */`, rather than
loosening it in the config. The generated Pygments blocks are the one standing
exception: the Himotoshi, Stilyagi, Cuprum, and rstest-bdd generators each
fence their block with a `/* stylelint-disable */` and a matching
`/* stylelint-enable */` marker, while the Episodic generator writes the whole
file and so emits only a file-level `/* stylelint-disable */` in its header.
Either way, a finding inside a generated range is a change to the generator
rather than to the stylesheet. Section 4.4 has the detail.

`make fmt` runs `stylelint --fix` as well as Biome. That is safe over the
generated blocks because stylelint does not apply fixes inside a disabled
range, which is what keeps the formatter and the generators from undoing each
other; rerunning the generators after `make fmt` reports `unchanged`.

### 2.6. Spelling gate

`make spelling` enforces en-GB-oxendict spelling by running the
`typos-config-builder` gate, pinned by `TYPOS_CONFIG_BUILDER_VERSION` in the
`Makefile` (currently `v0.1.3`). The gate regenerates `typos.toml` from the
live shared dictionary and this repository's `typos.local.toml` overlay on
every run, runs Typos over tracked Markdown, and enforces the shared phrase
corrections that single-word checks cannot express. `typos.toml` is therefore a
generated file that continuous integration never drift checks; commit the
regenerated file when it changes, and keep repository-specific exceptions in
`typos.local.toml` as narrow patterns. The builder requires Python 3.14 or
newer, so the target passes `--python 3.14` and `uv` fetches that interpreter
when the host lacks one. Raise the pin together with the regenerated
`typos.toml`, never on its own. The gate is part of `make all` and of the
Markdown gate.

## 3. Generated versus hand-crafted files

Everything under `public/` is build output and is git-ignored in its entirety.
Files placed there by hand are invisible to review and are lost the moment
anyone rebuilds from a clean tree.

The minified Wireframe plate runtime is checked-in third-party build output.
`.codescene/code-health-rules.json` sets nine authored-code rule weights to
zero for `src/static/wireframe/assets/vendor/plates/wireframe-plate.js`.
`biome.jsonc` excludes the vendor directories, and `typos.local.toml` excludes
that bundle from spelling checks. Use `make check-wireframe-plates` to rebuild
the runtime from its pin and compare the checked-in files.

Every published file has a source elsewhere in the repository:

| Published under `public/`                 | Comes from                                                                    |
| ----------------------------------------- | ----------------------------------------------------------------------------- |
| `**/*.html`                               | `df12_pages` rendering `templates/` against `config/`                         |
| `assets/site.css`                         | Tailwind compiling `src/styles/`                                              |
| `mxd/assets/tailwind.css`                 | Tailwind compiling `src/styles/`                                              |
| `episodic/assets/styles/tailwind.css`     | Tailwind compiling `src/styles/`                                              |
| `weaver/assets/styles/weaver.css`         | Tailwind compiling `src/styles/`                                              |
| `stilyagi/assets/styles/stilyagi.css`     | Tailwind compiling `src/styles/`                                              |
| `netsuke/assets/css/himotoshi.css`        | Tailwind compiling `src/styles/`                                              |
| `cuprum/assets/styles/cuprum.css`         | Tailwind compiling `src/styles/`                                              |
| `rstest-bdd/assets/styles/rstest-bdd.css` | Tailwind compiling `src/styles/`                                              |
| `wireframe/assets/styles/wireframe.css`   | Tailwind compiling `src/styles/`                                              |
| `pgtestkit/assets/styles/pgtestkit.css`   | Tailwind compiling `src/styles/`                                              |
| `images/*.webp`, `images/*.avif`          | `scripts/generate-image-variants.ts`                                          |
| `*/assets/js/*.js`                        | `scripts/compile-browser-scripts.ts` compiling `src/static/**/assets/js/*.ts` |
| `netsuke/assets/search/*.json`            | `scripts/build-netsuke-search-index.mjs`                                      |
| `episodic/assets/search/*.json`           | `scripts/build-episodic-search-index.mjs`                                     |
| everything else                           | `src/static/`, copied by `scripts/copy-static.ts`                             |

_Table 3: Published paths under `public/` and the source that generates them._

In summary: hand-crafted assets — stylesheets, scripts, images, fonts, and
favicons — live under `src/static/`, whose layout mirrors the published tree
(`src/static/netsuke/assets/js/config-keys.ts` is compiled to
`/netsuke/assets/js/config-keys.js`; everything that is not TypeScript is
copied as it is). Templates live under `templates/<site>/` for each sub-site,
and under `df12_pages/templates/` for the main site. Tailwind entrypoints live
under `src/styles/` and are compiled, not copied. See
[The site is generated](../AGENTS.md#the-site-is-generated) in `AGENTS.md` for
the full picture, including where page copy comes from.

Editing a file under `public/` directly is always a mistake: the next build —
local or in CI — discards it silently.

## 4. The Pygments CSS generators

This is the source of truth for how build-time syntax highlighting is wired
together on the Episodic, Netsuke, Stilyagi, Cuprum, rstest-bdd, wireframe, and
pgtestkit sub-sites, referenced from the
[Netsuke update execution plan](execplans/netsuke-update.md).

### 4.1. Styles, lexers, and the highlight filter

Code blocks on the Episodic, Netsuke, Stilyagi, Cuprum, rstest-bdd, wireframe,
and pgtestkit sub-sites are highlighted at build time by the MiniJinja filter
block `{% filter highlight(lexer, css_class) %} ... {% endfilter %}`,
implemented in `df12_pages/jinja_highlight.py`. The filter is
`highlight_code()`; an unknown lexer alias raises `RuntimeError` naming the
alias rather than silently rendering unhighlighted text. The filter dedents its
body, runs it through `pygments.highlight` with the named lexer, and wraps the
result in a `<div class="hm-syntax">` (or the named class, when a second
argument is given) using `pygments.formatters.html.HtmlFormatter`. A wrapper
class that the stylesheet makes scrollable (`SCROLLING_CSS_CLASSES`) also
receives `tabindex="0"`. Source text containing Jinja syntax of its own — every
`Netsukefile` example with `{{ ins }}` placeholders — must be wrapped in
`{% raw %}` inside the filter block.

Eight Pygments styles supply the colours:

- `EpisodicStyle` in `df12_pages/episodic_highlighting.py`, for the Episodic
  sub-site.
- `HimotoshiStyle` in `df12_pages/highlighting.py`, for the Netsuke sub-site.
  The module also defines `NetsukeLexer` (YAML with embedded Jinja, for
  `Netsukefile` manifests) and `NetsukeConsoleLexer` (`$`-prompted shell
  sessions with backslash continuation), both thin subclasses of stock Pygments
  lexers.
- `StilyagiStyle` in `df12_pages/stilyagi_highlighting.py`, for the Stilyagi
  sub-site.
- `CuprumStyle` in `df12_pages/cuprum_highlighting.py`, for the Cuprum
  sub-site.
- `LanternStyle` in `df12_pages/rstest_bdd_highlighting.py`, for the
  rstest-bdd sub-site.
- `SignalStyle` in `df12_pages/wireframe_highlighting.py`, for the wireframe
  sub-site.
- `DraftingStyle` and `BlueprintStyle` in
  `df12_pages/pgtestkit_highlighting.py`, for the pgtestkit sub-site's white
  and blue grounds.

`EpisodicStyle`, `CuprumStyle`, `LanternStyle`, `SignalStyle`, and pgtestkit's
two styles are imported directly by their generators; nothing resolves them by
name, because the highlight filter emits token classes and the colours arrive
from the generated stylesheet. The Netsuke custom lexers and the
`HimotoshiStyle` and `StilyagiStyle` classes are registered with Pygments
through the `pygments.lexers` and `pygments.styles` entry points in
`pyproject.toml`, so `get_lexer_by_name("netsuke")` and
`get_style_by_name("stilyagi")` resolve anywhere in the pipeline without an
explicit import. `SignalStyle` has no entry point.

### 4.2. The shared helper and the division of responsibility

`scripts/pygments_css.py` provides
`token_rules(formatter, style, css_class, prefix, bold_weight)`, the single
translation from a Pygments `Style` to CSS rules, shared by
`scripts/generate_episodic_pygments_css.py`,
`scripts/generate_himotoshi_pygments_css.py`,
`scripts/generate_stilyagi_pygments_css.py`,
`scripts/generate_cuprum_pygments_css.py`,
`scripts/generate_rstest_bdd_pygments_css.py`,
`scripts/generate_wireframe_pygments_css.py`, and
`scripts/generate_pgtestkit_pygments_css.py`. The generated `:root` variables
and token rules are shared output. Site-specific chrome stays at each site's
established boundary: Himotoshi's remains in its generator, while the layout
rules for Stilyagi's `.code-scroll`, `.stilyagi-syntax`, and
`.stilyagi-syntax pre`, for Cuprum's `.code-scroll`, `.cuprum-syntax`, and
`.cuprum-syntax pre`, and for rstest-bdd's `.rb-code-scroll`,
`.lantern-syntax`, and `.lantern-syntax pre`, are handwritten above the `BEGIN`
marker in each `syntax.css`.

The module exports two functions. Everything else in it is private and may be
reshaped freely.

`token_rules(formatter, style, css_class, prefix, bold_weight)` returns a
`(variables, rules)` pair: the `:root` custom-property declarations and the
selector rules, both as lists of lines in the style's own declaration order.
That order is load-bearing rather than cosmetic — a subtype's rule must follow
its ancestor's to win at equal specificity, which holds as long as the style
declares parents before children. The `formatter` must already be bound to
`style` because it supplies the resolved token list and class prefix. The
shared helper resolves token classes without a private Pygments method: it
walks each token's parent chain and uses the public `STANDARD_TYPES` mapping,
preserving Pygments' class strings.

The Stilyagi, Cuprum, and rstest-bdd generators emit only the `:root` variables
and token rules. Their layout rules stay outside the marked block so padding,
scrolling, and chrome can be edited directly as CSS.

The wireframe generator writes the whole of `src/styles/wireframe/syntax.css`,
as the Episodic generator does, and adds a `.wf-syntax` background rule of its
own. Its semantic panel layout lives in `src/styles/wireframe/content.css`.

The pgtestkit generator also writes a whole file,
`src/styles/pgtestkit/syntax.css`. It emits one set of rules and two sets of
variables: `DraftingStyle` on `:root`, and `BlueprintStyle` on `.pk-examples`,
the blue ground. The rules serve both only if the styles colour the same
tokens, so the generator raises `ValueError` when they do not.

`variable_name(token, prefix)` derives one custom-property name from a Pygments
token type: `Literal.String.Escape` with the prefix `--netsuke-syntax-` gives
`--netsuke-syntax-literal-string-escape`. Underscores become hyphens, and the
bare `Token` type, having no dotted tail, becomes `text`. `token_rules` calls
it for every declared token, so a generator rarely needs it directly; it is
exported for the case where one has to name a variable outside the generated
block, and to keep the naming rule in one place rather than reimplemented at a
call site.

The three parameters that differ between the sub-sites are held as constants at
the top of each generator — `CSS_CLASS`, `VARIABLE_PREFIX`, and `BOLD_WEIGHT` —
and every selector the generator emits interpolates `CSS_CLASS` rather than
spelling the wrapper class out. The chrome rules did spell it out until
recently, which meant a renamed wrapper would have half-applied: the token
rules would follow the constant and the chrome would not.

### 4.3. Why tokens are grouped under their nearest declared ancestor

**Normative:** treat `token_rules` as the only correct way to turn a Pygments
`Style` into CSS. Do not hand-write a rule per declared token.

Pygments emits the _most specific_ class it holds for a token in the rendered
markup — `c1` for a single-line comment, `s2` for a double-quoted string, `mi`
for an integer — while a `Style` typically declares only broad categories
(`Comment`, `Literal.String`, `Number`) and lets the specific subtypes inherit
from them. A generator that emits one CSS rule per token the style declares
therefore leaves most of the classes that actually appear in the markup
unstyled. The failure is silent: an unstyled token does not error or go blank,
it renders in the block's default text colour, which reads as merely
uninteresting rather than obviously wrong. This exact defect shipped on
twenty-one Netsuke pages — comments, strings, numbers, and keyword constants
all rendering at body colour — before it was found; see the addendum to the
[Netsuke update execution plan](execplans/netsuke-update.md). `token_rules`
exists specifically to close this gap for every sub-site, and
`scripts/pygments_css.py`'s module docstring documents the same risk for
Stilyagi.

`token_rules` resolves this by walking every token Pygments' `HtmlFormatter`
knows about and finding the nearest ancestor the style actually declares a
colour for (`_nearest_declared`, walking the Pygments token's `parent` chain),
then emitting one CSS rule per declared token that covers every subtype class
that inherits from it. Declaration order in the style's `styles` mapping is
preserved in the output, which matters beyond tidiness: at equal specificity a
later rule wins, so a subtype's rule must follow its ancestor's — this holds as
long as the style declares parents before children.

### 4.4. Normative rules

- Never hand-edit CSS between a generator's `/* BEGIN generated ... */` and
  `/* END generated ... */` markers. The next generator run discards it. This
  has already happened once, to a small-mobile type-scale media query that was
  added inside the marked block by hand; it is why that rule is now emitted by
  `generate_himotoshi_pygments_css.py` itself, alongside the generated token
  rules.
- Rerun the relevant generator after any change to `EpisodicStyle`,
  `HimotoshiStyle`, `StilyagiStyle`, `CuprumStyle`, `LanternStyle`, or
  `SignalStyle`.
- The generators write to the tracked source —
  `src/static/episodic/assets/styles/syntax.css`,
  `src/styles/netsuke/himotoshi.css`,
  `src/static/stilyagi/assets/styles/syntax.css`,
  `src/static/cuprum/assets/styles/syntax.css`,
  `src/static/rstest-bdd/assets/styles/syntax.css`,
  `src/styles/wireframe/syntax.css`, and `src/styles/pgtestkit/syntax.css` —
  never to `public/`. Writing to `public/` would lose the change on the next
  clean build.
- A test asserts the committed marked block matches what the generator would
  produce (`test_committed_stylesheet_matches_the_generator` in each test
  module below). The wireframe file has no marked block, so its check is
  `test_the_syntax_partial_is_generated` in `tests/test_wireframe_build.py`,
  which compares the whole file, and pgtestkit's is
  `test_the_syntax_partial_is_what_the_generator_writes` in
  `tests/test_pgtestkit_highlight.py`. A stale stylesheet fails the commit
  gates.
- All seven generated stylesheets are excluded from the Biome formatter, in the
  `src/static/stilyagi/assets/styles/syntax.css`,
  `src/styles/netsuke/himotoshi.css`,
  `src/static/episodic/assets/styles/syntax.css`,
  `src/static/cuprum/assets/styles/syntax.css`,
  `src/static/rstest-bdd/assets/styles/syntax.css`,
  `src/styles/wireframe/syntax.css`, and `src/styles/pgtestkit/syntax.css`
  override in `biome.jsonc`. `token_rules` emits one rule per line, which the
  formatter would expand; the next generator run would collapse it again, and
  the tools would undo each other on alternate runs — with the test above
  failing on whichever ran last. Formatting is the generator's output shape, so
  if it needs to change, change `scripts/pygments_css.py` and regenerate. Do
  not remove the exclusion to tidy a diff.
- Stylelint is handled by the generators themselves rather than by the config.
  `generate_himotoshi_pygments_css.py`, `generate_stilyagi_pygments_css.py`,
  `generate_cuprum_pygments_css.py`, and `generate_rstest_bdd_pygments_css.py`
  emit a `/* stylelint-disable */` marker after `BEGIN` and a
  `/* stylelint-enable */` marker before `END`; the Episodic generator, which
  writes the whole file, emits a `/* stylelint-disable */` in its header. The
  wireframe and pgtestkit generators, which also write whole files, open with a
  `/* stylelint-disable -- ... */` on the second line and close it with
  `/* stylelint-enable */` at the end. The rest of each file is still linted.
  `stylelint --fix` leaves a disabled range alone, so `make fmt` and the
  generators do not fight; a lint finding inside the markers means the
  generator's output has changed shape and the generator, not the stylesheet,
  is what to change.

### 4.5. Regenerating and verifying

```bash
uv run python scripts/generate_episodic_pygments_css.py
uv run python scripts/generate_himotoshi_pygments_css.py
uv run python scripts/generate_stilyagi_pygments_css.py
uv run python scripts/generate_cuprum_pygments_css.py
uv run python scripts/generate_rstest_bdd_pygments_css.py
uv run python scripts/generate_wireframe_pygments_css.py
uv run python -m scripts.generate_pgtestkit_pygments_css
uv run pytest tests/test_episodic_highlight.py tests/test_netsuke_highlight.py \
  tests/test_stilyagi_highlight.py tests/test_cuprum_highlight.py \
  tests/test_rstest_bdd_highlight.py tests/test_wireframe_build.py \
  tests/test_pgtestkit_highlight.py
bunx biome check src/static/episodic/assets/styles src/styles/netsuke src/static/stilyagi/assets/styles \
  src/static/cuprum/assets/styles src/static/rstest-bdd/assets/styles \
  src/styles/wireframe src/styles/pgtestkit
```

Each script is idempotent: rerunning it without changing the corresponding
style leaves the stylesheet untouched, and it reports whether it wrote a
change. The wireframe and pgtestkit generators write unconditionally and report
nothing, so a rerun leaves the same bytes in place without saying so. The Biome
check confirms the handwritten stylesheets beside each generated one are still
formatted, and that the exclusion is holding: it should report the generated
files as unchanged rather than reformatting them.

Regenerating is also how to recover a generated stylesheet that has been
reformatted or otherwise edited by mistake — the script rewrites the marked
block outright, so a run restores it without needing the previous content.

### 4.6. Per-site mapping

| Site       | Style                             | Lexers                                             | Wrapper class     | Variable prefix      | Bold weight | Stylesheet                                       |
| ---------- | --------------------------------- | -------------------------------------------------- | ----------------- | -------------------- | ----------- | ------------------------------------------------ |
| Episodic   | `EpisodicStyle`                   | `bash`, `console`, `json`, `make`, `xml`           | `episodic-syntax` | `--episodic-syntax-` | `600`       | `src/static/episodic/assets/styles/syntax.css`   |
| Netsuke    | `HimotoshiStyle`                  | `netsuke`, `netsuke-console`, `toml`, `powershell` | `hm-syntax`       | `--netsuke-syntax-`  | `600`       | `src/styles/netsuke/himotoshi.css`               |
| Stilyagi   | `StilyagiStyle`                   | `python`                                           | `stilyagi-syntax` | `--stilyagi-syntax-` | `700`       | `src/static/stilyagi/assets/styles/syntax.css`   |
| Cuprum     | `CuprumStyle`                     | `python`, `console`                                | `cuprum-syntax`   | `--cuprum-syntax-`   | `600`       | `src/static/cuprum/assets/styles/syntax.css`     |
| rstest-bdd | `LanternStyle`                    | `rust`, `gherkin`, `toml`, `console`               | `lantern-syntax`  | `--lantern-syntax-`  | `600`       | `src/static/rstest-bdd/assets/styles/syntax.css` |
| wireframe  | `SignalStyle`                     | `rust`, `toml`                                     | `wf-syntax`       | `--wf-syntax-`       | `600`       | `src/styles/wireframe/syntax.css`                |
| pgtestkit  | `DraftingStyle`, `BlueprintStyle` | `rust`, `toml`, `console`                          | `pk-syntax`       | `--pk-syntax-`       | `600`       | `src/styles/pgtestkit/syntax.css`                |

_Table 4: Pygments styles, the lexers each sub-site's templates actually name
in a `highlight` filter, and the generator parameters that produce each
stylesheet._

The lexer list reflects what the templates currently use, not the full set
Pygments supports; `bash`, `console`, `gherkin`, `json`, `make`, `rust`, `toml`,
`powershell`, and `xml` are stock Pygments lexers used unmodified. The bold
weight differs because the sub-sites' monospace faces read differently at the
same weight: Episodic, Netsuke, Cuprum, rstest-bdd, and wireframe stop at
semibold — Cuprum ships IBM Plex Mono only up to 600, rstest-bdd JetBrains Mono
at 400 and 600, and wireframe Monaspace Krypton at 400 and 600 — while
Stilyagi's lighter face goes to full bold.

### 4.7. The Weaver icon generator

`scripts/generate_weaver_icons.py` is unrelated to syntax highlighting, but
follows the same "generated, never handwritten" convention as the Pygments
generators above. It reads the checked-in mapping at
`config/weaver-icons.yaml`, which pairs each Font Awesome icon name the Weaver
sub-site used to reference with a Carbon icon identifier, pulls that icon's
path data out of the `@iconify-json/carbon` package, and writes
`templates/weaver/_icons.jinja`: a Jinja macro that inlines the SVG directly
into the page, so a published Weaver page fetches no icon assets over the
network.

```bash
uv run python scripts/generate_weaver_icons.py
```

It reports `_icons.jinja updated` or `_icons.jinja unchanged`, the same
idempotence contract as the Pygments generators. A drift test in the suite
fails if the committed macro does not match what the generator would produce
from the current mapping, so `templates/weaver/_icons.jinja` must never be
hand-edited — change `config/weaver-icons.yaml` and rerun the generator instead.

#### The shared atomic writer

`scripts/atomic_write.py` has one public function,
`atomic_write(output: Path, payload: str | bytes)`, and it is how each
single-file generator above publishes its result. Text is encoded as UTF-8;
bytes are written as given. Missing parent directories are created. The payload
goes to a unique temporary file beside `output` and is moved into place with a
same-filesystem rename, which is atomic: until the rename, `output` holds the
old contents untouched, and after it, the new contents in full — never a
partial write. The temporary file is removed on every path that does not end in
a successful rename. Failure raises `OSError`; a caller wanting a friendlier
message wraps it, as the icon generator above does, converting it to a
`SystemExit` naming the file.

`scripts/generate_weaver_icons.py` and `scripts/build_episodic_roadmap_data.py`
both publish through it. The Weaver snapshot harness's directory-level
publication (`_output`, section 7.1) is a different problem — staging and
swapping a whole tree rather than replacing one file — and is deliberately not
built on this helper.

### 4.8. Weaver's chrome macros

`templates/weaver/_chrome.jinja` holds two macros shared across every Weaver
page, imported as `chrome`:

```jinja
{% import '_chrome.jinja' as chrome %}
```

`chrome.current_href(nav_links)` returns the `href` of whichever entry in
`nav_links` the page generator has flagged `current`, or `''` when none is —
which simply means no sidebar link is highlighted, the case for a page that
sits outside the nav.

`chrome.nav_link(href, index, label, current_href, variant='')` renders one
sidebar `<a>`. Every link carries the base classes
`weaver-nav-link block px-4 py-2 text-sm`. When `href` matches `current_href`,
the macro also sets `aria-current="page"`; a link that is not current gets no
`aria-current` attribute at all. It then appends one further class string,
verbatim from `_chrome.jinja`, depending on state and `variant`:

```text
current:  weaver-nav-link--current font-semibold bg-primary text-base-100 rounded-xs border border-base-content shadow-block
default:  font-medium text-base-content hover:bg-primary/5 transition-colors border border-transparent
install:  font-medium text-neutral hover:bg-accent/5 transition-colors border border-transparent font-mono
```

| Parameter      | Purpose                                                                               |
| -------------- | ------------------------------------------------------------------------------------- |
| `href`         | The link target, compared against `current_href` to decide state.                     |
| `index`        | The two-digit section number before the label, or `''` for unnumbered resource links. |
| `label`        | The link text.                                                                        |
| `current_href` | The href of the page being rendered, typically `chrome.current_href(nav_links)`.      |
| `variant`      | `'install'` selects the monospaced install-link style instead of the default.         |

_Table 5: the `nav_link` macro's parameters._

`index` also switches how the label is prefixed: a truthy `index` renders it in
a small monospaced span before the label (dimmed to 75% opacity unless the link
is current); an empty `index` on the `'install'` variant instead prefixes a bare
`>` and a space when the link is not current; any other combination prefixes
nothing. The dimming stops at 75%, not 60%: on the sidebar's cream ground,
`opacity-60` composites the ink to `#708499`, 3.33:1 against the 4.5:1 that
12px text needs, while `opacity-75` measures 4.88:1.

A typical call site, from `templates/weaver/_layout.jinja`:

```jinja
{%- set here = chrome.current_href(nav_links) -%}
{{ chrome.nav_link('/weaver/', '00', 'Home', here) }}
{{ chrome.nav_link('/weaver/why-weaver/', '01', 'Philosophy', here) }}
{{ chrome.nav_link('/weaver/install/', '', 'Install', here, variant='install') }}
```

### 4.9. Weaver's shared page layout

`templates/weaver/_layout.jinja` is the base layout for every Weaver page.
`templates/weaver/home_page.jinja` and
`templates/weaver/shared_content_page.jinja` extend it directly:

```jinja
{% extends "_layout.jinja" %}
```

`templates/weaver/doc_page.jinja` extends it too and adds nothing. It stays
because `PageContentGenerator` hard-codes that filename and the templates under
`pages/` extend it, so it is the seam where documentation-only chrome would go
if Weaver ever grew any — the role Netsuke's `doc_page.jinja` already plays.

`_layout.jinja` defines twelve blocks. A page that extends it inherits each
block's default content unless it overrides that block.

| Block                   | Default content                |
| ----------------------- | ------------------------------ |
| `page_title`            | empty                          |
| `extra_head`            | empty                          |
| `texture_overlay`       | texture overlay `div`          |
| `nav_subitems_how`      | empty                          |
| `nav_subitems_commands` | empty                          |
| `nav_subitems_sempai`   | empty                          |
| `nav_subitems_jacquard` | empty                          |
| `sidebar_footer`        | back-link, status dot, version |
| `main_class`            | default classes                |
| `main_extra_class`      | empty                          |
| `content`               | empty                          |
| `page_footer`           | full site footer               |

_Table 5a: every block `_layout.jinja` defines, and what it renders by default._

`home_page.jinja` overrides only `page_title` and `content`, and inherits every
other block — the sidebar, footer, and texture overlay on the Weaver home page
are all the base layout's defaults.

`shared_content_page.jinja` — which renders the three legal pages (privacy
policy, terms of use, code of conduct) — overrides more: `page_title` and
`content`, as above, plus `texture_overlay`, `main_class`, `sidebar_footer`, and
`page_footer`. It blanks `texture_overlay`:

```jinja
{% block texture_overlay %}{% endblock %}
```

It replaces `main_class` outright rather than extending it:

```jinja
{% block main_class %}flex-1 lg:ml-64 min-h-screen relative{% endblock %}
```

This drops `grid-bg` — the legal pages want plain ground, not ruled paper —
and, because the replacement supplies no nested block, it also drops
`main_extra_class`. A legal page that needed `main_extra_class` would have to
reinstate that nested block itself.

It shortens `sidebar_footer` to just the optional parent link:

```jinja
{% block sidebar_footer %}
            {% if parent_link %}
            <div class="p-6 border-t border-base-content/10 hidden lg:block">
                <a
                    href="{{ parent_link.href }}"
                    class="font-mono text-xs text-base-content/82
                           hover:text-accent-ink transition-colors"
                >{{ parent_link.label }}</a>
            </div>
            {% endif %}
{% endblock %}
```

And it replaces `page_footer` with a short legal-page footer carrying the brand
line and links to the three legal pages themselves, rather than the base
layout's full site footer.

`main_class` is a sharp edge worth calling out on its own: the block is nested
inside the `<main class="...">` attribute value, not around the `<main>`
element itself —

```jinja
<main class="{% block main_class %}flex-1 lg:ml-64 grid-bg min-h-screen relative
{% block main_extra_class %}{% endblock %}{% endblock %}">
```

— so overriding `main_class` replaces the whole class list rather than adding
to it. A page that wants the default classes plus one more should use
`main_extra_class` instead, which appends inside the default; only a page that
wants a genuinely different class list, as `shared_content_page.jinja` does,
should override `main_class` itself.

Table 5b lists the four blocks a page is most likely to override, with their
defaults and what overriding each is for:

| Block             | Default                                                                 | Overriding it is for                                                                    |
| ----------------- | ----------------------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| `texture_overlay` | `<div class="texture-overlay"></div>`                                   | removing the paper texture, as `shared_content_page.jinja` does                         |
| `sidebar_footer`  | back-link, status dot, and version string                               | replacing the sidebar's closing content, such as with a plain parent link               |
| `main_class`      | `flex-1 lg:ml-64 grid-bg min-h-screen relative` plus `main_extra_class` | swapping the `<main>` element's class list wholesale, such as dropping `grid-bg`        |
| `page_footer`     | the full site footer                                                    | swapping in a shorter or differently structured footer, such as the legal pages' footer |

_Table 5b: the blocks a page is most likely to override._

### 4.10. Which Weaver templates use the shared layout

Twelve of the thirteen page templates under `templates/weaver/pages/` extend
`doc_page.jinja`, and so reach `_layout.jinja` through it; `home_page.jinja` and
`shared_content_page.jinja` extend the layout directly. Adding a page means
extending one of the two — the sidebar, the mobile drawer, and the footer come
with it, and a page that builds its own gets none of the fixes made to those.

`pages/design-language.jinja` is the exception, and deliberately so. Its
sidebar is not the sub-site navigation but an in-page table of contents:
`#overview`, `#foundations`, `#typography`, `#motifs`, `#illustrations`,
`#components`. The shared layout has no block for replacing the sidebar's links
— only `sidebar_footer`, which is the panel beneath them — so a page wanting a
different set of links has to carry its own chrome. That is why the browser
suite's current-link check accepts a fragment as well as an href: on this page
the current link is `#overview`, which is correct.

The cost is real and worth stating: a change to the sidebar or the drawer has
to be made twice, once in `_layout.jinja` and once here. Anyone touching the
chrome should grep `design-language.jinja` for the same markup.

## 5. Template components

Repeated markup belongs in a Jinja macro, and the class list behind it belongs
in the sub-site's stylesheet. These are not alternatives: a macro whose body is
a long utility string has relocated the duplication rather than removed it, and
a component class with no macro still leaves every call site restating the
wrapper element. The "Reach for the cheapest layer that works" ladder in the
"Styling" section of [AGENTS.md](../AGENTS.md) sets out when each is warranted.

`templates/episodic/components.jinja` and `templates/netsuke/components.jinja`
hold the Episodic and Netsuke sub-sites' shared macros. Import the one for the
sub-site you're editing as `ui`:

```jinja
{% extends "doc_page.jinja" %}
{% import "components.jinja" as ui %}
```

Call it like any other macro:

```jinja
{{ ui.kicker('Reference') }}
```

Netsuke page bodies used to be wrapped in `{% raw %}` from top to bottom, which
forced every call to step out of the region and back in. They no longer are:
markup is live Jinja by default, and `{% raw %}` wraps only the literal
examples that must reach the reader unrendered — chiefly the `highlight` bodies
holding Netsukefile snippets, which are themselves full of Jinja.

Each sub-site centralizes its chrome in a `_layout.jinja` that every page
extends, directly or through the sub-site's `doc_page.jinja`.

### 5.1. `ui.kicker`

The pill-shaped eyebrow above a page or section heading.

```jinja
{{ ui.kicker(label, extra='', accent=false, icon='', icon_class='', dot='') }}
```

| Parameter    | Purpose                                                                 |
| ------------ | ----------------------------------------------------------------------- |
| `label`      | The pill's text. Markup must be passed through `\| safe` by the caller. |
| `extra`      | Additional utility classes, in practice a margin such as `mb-6`.        |
| `accent`     | Selects the docs hub's indigo-on-boxwood-light colouring.               |
| `icon`       | An Iconify icon name, such as `carbon:download`.                        |
| `icon_class` | Utility classes for that icon, typically a colour.                      |
| `dot`        | A background utility for a leading status dot, such as `bg-amber`.      |

_Table 6: the `kicker` macro's parameters._

Three call sites show the range:

```jinja
{{ ui.kicker('Reference') }}
{{ ui.kicker('Documentation', 'mb-4', accent=true) }}
{{ ui.kicker('Current version v' ~ netsuke_version, 'mb-6', dot='bg-amber') }}
```

The presentation lives in `.hm-kicker` and its modifiers in
`src/styles/netsuke/himotoshi.css`. The base carries only what every pill
shares — `inline-flex`, centred items, the stone border, the pill radius, size,
weight, gap, and uppercasing. The face, tracking, and inset sit on the
modifiers, because the two variants differ enough that neither is a sensible
default.

| Class                 | Role                                                   |
| --------------------- | ------------------------------------------------------ |
| `.hm-kicker`          | The shared shape. Never used alone.                    |
| `.hm-kicker--hero`    | JetBrains Mono, `0.12em` tracking, translucent ground. |
| `.hm-kicker--section` | Body face, `0.05em` tracking, boxwood ground.          |
| `.hm-kicker--accent`  | Pairs with `--section` for the docs hub's indigo.      |
| `.hm-kicker__dot`     | The roadmap's leading status dot.                      |

_Table 7: the kicker component class and its modifiers._

**Normative:** a new variant is a new modifier on `.hm-kicker`, not a fresh
class list at the call site and not a utility string passed through `extra`.
`extra` is for layout that belongs to the surrounding page — a margin — not for
the pill's own appearance.

One trap to know about. `.hm-kicker--hero` sets a border colour of its own, but
it appears earlier in the stylesheet than `.hm-kicker`, which sets the `border`
shorthand. At equal specificity the later rule wins, so that declaration has
never taken effect and the hero pill's border is stone. Moving the rule would
change how the hero looks, so it has been left as it stands; do not assume the
modifier order in that file is meaningful.

### 5.2. Netsuke's page furniture: `chrome.jinja`

`templates/netsuke/chrome.jinja` holds the Netsuke page furniture that
`_layout.jinja` does not draw: the windows a code sample sits in, the page
header, and the breadcrumb. Import it as `chrome`. Every Netsuke content page
reaches the layout through `doc_page.jinja`, which adds the docs-only scrollspy
and copy-button scripts and the flex column; the homepage extends
`_layout.jinja` directly and so never acquires them. The one standalone
document is `pages/icon-replacements.jinja`, which carries its own head and
scripts.

The windows are `{% call %}` blocks, and the call joins the fence the
`highlight` filter already needs:

```jinja
{% call chrome.faux_window('Netsukefile') %}{% filter highlight('netsuke') %}{% raw %}
netsuke_version: "1.0.0"
{% endraw %}{% endfilter %}{% endcall %}
```

They were opener/closer pairs until the raw regions narrowed, to keep a long
sample inside the page's raw region rather than leaving and re-entering it
around the macro call. That mattered while page bodies were raw from top to
bottom; now that raw wraps only the sample, a block holds both the `highlight`
filter and its fence. The block form is worth the change on its own: an
unclosed window is a template error rather than markup that renders wrong, and
no macro emits half an element.

`faux_window(label, variant='', outer_class='', frame=none, body_class=none)`
draws the dark frame and a titlebar with the traffic-light dots and a centred
`label`, and puts the block body inside. `variant` names a modifier on
`.hm-faux-window`, in practice `card-bleed`; `outer_class` carries layout that
belongs to the page, such as a margin. `frame` and `body_class` replace the
default frame and body utilities outright and exist for the two homepage
windows that sit on their own grounds; a docs page should not need them.
`example_terminal(label='Terminal')` is the same shape with the tighter
titlebar the example pages use.

`page_header(kicker, title, hero=false, id='', accent=false, icon='',
icon_class='', dot='')`
draws the kicker pill, the `h1`, and a lede paragraph whose text is the
caller's body. The kicker options pass straight through to `ui.kicker`.
`hero=true` selects the centred hub-page treatment with the larger heading; the
default is the ruled-off docs treatment.

```jinja
{% call chrome.page_header('Reference', 'CLI Commands') %}
    Build targets, inspect the plan, and control output.
{% endcall %}
```

`breadcrumb(trail)` takes an ordered list of mappings with a `label` and, for
every entry but the last, usually an `href`. It renders a labelled `nav` with an
`ol` and `aria-current="page"` on the final crumb. A middle entry without an
`href` renders as plain text; the example pages use one for the category.

```jinja
{{ chrome.breadcrumb([{'href': '/netsuke/docs/', 'label': 'Docs'}, {'label': 'CLI Commands'}]) }}
```

### 5.3. The docs sidebar: `docsnav.sidebar`

`templates/netsuke/docs_nav.jinja` holds `docs_pages`, the ordered list every
docs navigation renders from, alongside `mobile_docs_bar`, `footer_nav`, and
`docs_footer`. Each entry names the `group` heading it sits under, and
`docs_groups` fixes the heading order.
`sidebar(active=none, sub_links=[], sections=none, search=true)` draws the
desktop sidebar from that list: a docs page passes its slug and, where it has
section anchors, a `sub_links` list of `href` and `label` mappings that the
macro nests under the active entry.

```jinja
{{ docsnav.sidebar('cli', sub_links=[{'href': '#cli', 'label': 'Commands'}]) }}
```

The guides pass bespoke `sections` instead, each a mapping with a `title`, its
`links`, and `sub: true` where every link is an in-page anchor, and turn the
search widget off with `search=false`. A link may carry its own `sub` or
`active`, which the forthcoming preview pages use to nest a preview's anchors
under the current entry in a list that also links its siblings; `nav_label`
sets an `aria-label` on the `nav` where that list is not the documentation.
`sidebar_link(href, label, active=false, sub=false)` renders one entry and is
what both paths call.

Adding a docs page means adding one entry to `docs_pages`; the sidebar, the
mobile dropdown, and the footer links follow.
`tests/test_netsuke_navigation.py` pins all three to the list.

### 5.4. The example pages: `exdata.example_header`

`templates/netsuke/examples_data.jinja` holds the `examples` catalogue that the
hub grid, the filter buttons, and the detail pages' "Up Next" boxes render
from. Each entry also carries the detail page header: the `level`, the category
chip's `cat_chip` variant (a modifier on `.hm-chip`), the `lede`, and the two
header `actions`, each an `href`, an `icon`, and a `label`, the first drawn as
the primary button. `example_header(key)` renders it:

```jinja
{{ exdata.example_header('hello-world') }}
```

Catalogue `description` and `lede` strings in
`templates/netsuke/examples_data.jinja` render through
`exdata.render_inline_code(text)` rather than `| safe`:

```jinja
{% import "examples_data.jinja" as exdata %}
{{ exdata.render_inline_code(ex.description) }}
```

`render_inline_code(text)` splits `text` on backticks and wraps each paired
backtick span in `<code>...</code>`. An unmatched trailing backtick stays
literal text rather than opening a code tag. Because every prose and code
segment stays under MiniJinja auto-escaping, entities such as `&copy;`, bare
angle brackets, and raw HTML tags remain escaped text. Catalogue `description`
and `lede` fields must use this macro and never `| safe`;
`tests/test_netsuke_chrome.py`
(`test_examples_catalogue_escapes_html_and_only_wraps_inline_code`) enforces
that rule. Responsive breakpoint contracts for Netsuke's stylesheet are pinned
separately by `tests/test_netsuke_responsive.py`.

### 5.5. Cuprum's components and marks

`templates/cuprum/components.jinja` holds the Cuprum sub-site's macros; import
it as `ui`. Each macro pairs with a block in `src/styles/cuprum/`:

| Macro                            | Draws                                                             | Classes                       |
| -------------------------------- | ----------------------------------------------------------------- | ----------------------------- |
| `page_head`                      | Docket, title, statuses, thesis, meta, actions, and art or seal   | `.cu-page-head`, `.cu-docket` |
| `routemap` / `section`           | The sticky in-page route map and the numbered sections it targets | `.cu-routemap`, `.cu-section` |
| `code_panel` / `output`          | A highlighted code panel and its expected-output receipt          | `.cu-code`, `.cu-output`      |
| `flow`                           | A technical figure: stages, labelled edges, and failure branches  | `.cu-figure`, `.cu-flow`      |
| `status`, `card`, `callout`      | Status lozenges, docket cards, and caveat or preview call-outs    | `.cu-status`, `.cu-card`, …   |
| `install_slip`, `facts`, `pager` | An install command, a prerequisites list, previous and next links | `.cu-slip`, `.cu-facts`, …    |

_Table 7a: the Cuprum macros and the component classes they pair with._

Every class carries a `cu-` prefix, and the sub-site uses its own `.cu-btn` and
`.cu-tag` rather than daisyUI's `btn` and `badge`. daisyUI v5 emits its
components into the utilities layer, where they outrank anything in the
components layer regardless of specificity, so a printed button built on `btn`
would have to override its height, padding, type, and shadow at the call site.
`tests/test_cuprum_build.py` fails if a published page uses a daisyUI component
name.

Data drives the repeated structure. A page's `sections` list feeds both the
`routemap` and every `section` call, so the route map and the section numbers
cannot drift; `templates/cuprum/data/` holds the worked-example cabinet, the
Rust capability matrix, and the roadmap board.

Below 480px Cuprum's content panels run full bleed, as Netsuke's code windows
and Stilyagi's bands do: code panels, output receipts, figures, callouts, facts
lists, install slips, and illustration frames shed the page gutter and their
side rules, and the faux terminals drop to 0.7rem type. The rules live in
`src/styles/cuprum/bleed.css`, which imports last so no `!important` is needed.
Cards and board columns keep their frames, a panel nested in another stays
inside it, and nothing changes at 480px and above.

Comparison tables use the `matrix` and `matrix_cell` macros. Below 48rem, where
a table would scroll sideways, each row becomes a card titled by its row
header, with each cell labelled by its column; the macros state the table's
ARIA roles, which the block display would otherwise cost it. The desktop table
is unchanged.

The documentation section lives under `/cuprum/docs/`. Every page in it extends
`pages/_docs.jinja`, whose navigation renders from `data/docs.jinja` as a
sticky rail from 64rem and a `<details>` drop-down below it. The API reference
is generated from Cuprum's source: `scripts/cuprum_api_parser.py` resolves each
name in `cuprum.__all__` to the statement that defines it, with `ast` alone,
following re-exports through the package, and parses its signature and NumPy
docstring. A class entry lists the class's own public members first, then the
public members it inherits from bases defined inside the package, so a method a
class takes from a private mixin, as `SafeCmd` takes `start()`, is shown on the
class. Ancestors are visited in Python's method resolution order (C3 over the
in-package bases, with a depth-first fallback for a hierarchy C3 cannot order),
each name is listed once, from the first class that defines it, and a
subscripted base such as `_Registration["Hook"]` resolves by its name. A base
imported from outside the package, or that is not a class, contributes nothing;
a base module the package names but the checkout cannot read fails the build
rather than leaving members silently missing. Public submodules the package
does not re-export, such as `cuprum.sinks` and the adapters, are listed in the
builder's `EXTRA_MODULES` and documented as module entries.

A class's constructor signature comes from its own `__init__` where it defines
one. Otherwise, for a dataclass, `_class_signature` renders the field table that
`dataclasses` would build. The table starts from the fields of the in-package
dataclass ancestors, visited in reverse method resolution order. A field the
class redeclares keeps its ancestor's position and takes the class's annotation
and default. A `ClassVar` is not a constructor field, and a `ClassVar`
redeclaration hides an inherited field of the same name. A keyword-only field
stays in its table position and shows `kw_only=True` in its default, so the
signature follows `dataclasses.fields()` rather than the generated `__init__`,
which moves keyword-only fields last.
`tests/test_cuprum_api_dataclass_signatures.py` pins the rule. One example
covers a mixin and a redeclared field. A Hypothesis property imports generated
hierarchies and compares each rendered signature with `dataclasses.fields()`.
`scripts/build_cuprum_api_data.py` then sorts the names into the reference
pages in its `GROUPS`, renders the reStructuredText inline markup as escaped
HTML, and writes `templates/cuprum/data/api.jinja`. A reference in a docstring,
such as `` :class:`ExecEvent` `` or `` :mod:`cuprum.events` ``, links to the
page of the group that holds that name, so a cross-reference from one page to
another resolves rather than pointing at a fragment the current page lacks; a
name no group places renders as plain code. Run
`make cuprum-api-data CUPRUM_SOURCE=<checkout>` against a checkout of the
documented release, and `make check-cuprum-api-data` to confirm the committed
file still matches. A name exported but placed in no group, placed twice, or
placed but no longer exported stops the build, so the reference cannot fall
silently behind the package. Each reference page is a two-line template that
sets `api_slug` and extends `pages/_docs_api_group.jinja`.

The generator also refuses a checkout whose `pyproject.toml` version is not the
release `cuprum_pypi` in `config/pages.yaml` documents, normalizing both under
PEP 440 first, so `0.2.0-beta1` in the checkout matches `0.2.0b1` in the
config. A mismatch raises `ReleaseMismatchError` before anything is written;
`--pages-config` points the check at a different configuration file. The
checkout must also be clean under `cuprum/` and `pyproject.toml`: the generator
reads the working tree but records `HEAD` as the source commit, so uncommitted
or untracked files there raise `SourceIdentityError` rather than being credited
to a commit that does not contain them. Ignored files, such as a locally built
extension, do not count. An unreadable or malformed `config/pages.yaml` raises
`PagesConfigError`.

The site documents the published release, so where a docstring in that release
misdescribes it, the reference is corrected rather than left wrong until the
next release. `scripts/cuprum_api_corrections.py` holds each correction as an
exact passage of one docstring and its replacement, applied to the parsed
docstrings before rendering, so the committed `api.jinja` is still exactly what
the generator produces. A passage that is missing or occurs more than once
raises `CorrectionMismatchError`. The corrections are tied to one release by
`CORRECTED_RELEASE`. Against any other release the generator raises
`CorrectionExpiredError`, and `tests/test_cuprum_api_corrections.py` fails as
soon as `cuprum_pypi` moves, even without a checkout. When the release moves,
check the passages reported in `UPSTREAM_ISSUE` against it, delete each
correction it fixes, move `CORRECTED_RELEASE` for any it does not, and delete
the module, its call in `main()`, and its test once nothing is left to correct.
The 0.2.0-beta3 corrections are reported upstream as
[leynos/cuprum#834](https://github.com/leynos/cuprum/issues/834).

The guides under `/cuprum/docs/guides/` are written for the site, each a
template that sets `guide_slug` and extends `pages/_docs_guide.jinja`, with its
title and summary in `docs_guides` in `data/docs.jinja`. Their code is not
written for the site: every panel is one of the tested examples in Cuprum's
users' guide or 0.2.0 migration guide, copied byte for byte, and run again
against the documented release before the site's pin moves. Link a name to its
reference entry with `api.ref('SafeCmd.lines')`; a name the generated data does
not hold fails the build.

Each long page carries a sticky route map, rendered by the `routemap` macro
from the same `sections` list as its headings. From 80rem up it is a strip of
links; below that, where the strip would scroll sideways, the same links sit in
a `<details>` drop-down with a solid chevron. `routemap.ts` adds the
scroll-spy: it marks the section being read with `aria-current="location"` in
both lists, names it in the drop-down's summary, and closes the drop-down after
a choice, on Escape, or on a click outside. Without the script both forms still
work as plain fragment links. `pickActiveIndex(tops, offset, atBottom)` and
`collectTargets(doc, nav)` are its pure decision and query;
`createRouteMapController(nav, deps)` takes a `RouteMapDeps` of `document`, a
`viewport`, and an animation-frame `requestFrame`, with `init()` supplying the
real ones.

Code panels and install slips carry a Copy button, added by `copy-code.ts`
rather than baked into the macros: `data-cu-copy` marks a panel,
`[data-cu-copy-slot]` its titlebar slot, and `data-cu-copy="console"` strips
the leading `$` prompts, and the space after each, before copying, so what
lands on the clipboard can be pasted and run. `stripPrompts`, `copyLabel`, and
`panelText` are its pure queries; `createCopyController(deps)` takes a
`CopyDeps` of `document`, a `Clock` (`setTimeout`/`clearTimeout`), and a
clipboard getter, with `init()` supplying the real ones.

The fictional municipal marks live in `templates/cuprum/_marks.jinja`, in the
three registers the design language names:

- **Engraving.** The Philadelphia Command Plumbing seal in the colophon and the
  engraved skyline above it, and a plate of Germantown Town Hall beside the
  stated invariants on the Internals page, shown only at desktop width. The
  emblem, the skyline, and the town hall are alpha masks under
  `src/static/cuprum/assets/images/`, painted in `currentcolor`, so they follow
  the theme tokens; the seal's legend is live SVG text. The town hall was drawn
  from a photograph of the real building, so it is a likeness, not an invention
  like the seal. The documentation's plates of fittings and valves use the same
  technique through the `ui.plate` macro: `docs_plates` in
  `templates/cuprum/data/docs.jinja` names each mask, its size, and its
  caption, and the macro passes the mask to CSS in a `--cu-plate-mask`
  property, so adding a plate needs no new stylesheet rule.
- **Watermark.** The seal at low contrast in the blank paper beside a page head
  that has no illustration. It has a grid column of its own, so it never sits
  under text, and it is dropped below the desktop breakpoint.
- **Stamp.** `.cu-stamp`, a rotated label that repeats a status the page already
  states in words, such as "Technical preview" or "Field copy".

**Normative:** a mark is decorative and carries `aria-hidden`. It never sits
under code, tables, small type, figures, or a focus ring, and it never appears
on a legal notice: `shared_content_page.jinja` empties the colophon seal block,
and `tests/test_cuprum_build.py` checks that it stays empty.

The code on the sub-site is real. Every snippet was run against the release
named by `cuprum_version` in `config/pages.yaml`, and each code panel's footer
says so. `cuprum_pypi` is the same version as PyPI normalizes it, and the
install commands pin it exactly, because pip and uv skip a pre-release that is
not named; `cuprum_tag` is the git tag that source links point at. When the
release moves, rerun every snippet and guide example, update the expected
output, bump `cuprum_version`, `cuprum_pypi`, `cuprum_tag`, and
`cuprum_verified_on` together, and regenerate the API reference from a checkout
of the new tag; a test fails if an install command is unpinned.

### 5.6. The main homepage's Libraries group

The main site's homepage carries an optional Libraries group beneath its
systems grid: a short list of libraries, styled more plainly than the product
cards above them. It lives under `homepage.systems.libraries` in
`config/pages.yaml`:

```yaml
homepage:
  systems:
    libraries:
      heading: Libraries
      kicker: Smaller parts, built to be built with.
      links:
        - label: Cuprum
          description: Typed, async command execution for Python. Approved programs, exact argv, structured results.
          href: "cuprum/"
          meta_label: Learn more
          external: false
        - label: rstest-bdd
          description: Behaviour-driven testing macros layered on rstest. Narrative clarity without the ceremony.
          href: "rstest-bdd/"
          meta_label: Learn more
          external: false
```

`_build_libraries_config` in `df12_pages/config/homepage.py` builds
`LibrariesConfig` and `LibraryLinkConfig` (both in
`df12_pages/config/models.py`) from that mapping, and
`SystemsSectionConfig.libraries` holds the result — `None` when the mapping is
absent, since the group is optional. Every link's `label`, `description`,
`href`, and `meta_label` must be a non-empty string, and `external` must be a
bool; the group itself needs a `heading`, a `kicker`, and at least one link.
Any of these missing raises `SiteConfigError`. `external` defaults to `true`
when a link omits it.

The homepage template renders the group inside `#systems` as
`section.libraries`, labelled by its heading, with each link drawn as
`a.library-card`. A link with `external: true` opens in a new tab with
`rel="noopener noreferrer"`; one with `external: false` renders as a plain
same-site link. An absent group renders nothing.
`tests/test_homepage_libraries.py` pins the builder's validation and the
rendered markup.

### 5.7. Cuprum's Python test suites

Three suites hold the sub-site to its promises from the Python side.

`tests/test_cuprum_snapshots.py` takes syrupy semantic snapshots of one
representative of each component that carries the design language — the
masthead, a route map, a code panel, an output block, the home page's receipt,
a flow figure, the capability matrix, a docs plate, the docs navigation, one
API entry, and a job sheet's facts table. The serialization keeps structure
only: text content and the inside of `pre` and `svg` are dropped, and the
attributes that remain pass through a redaction pass that masks commit SHAs,
version numbers, ISO dates, asset paths, image sizes, and similar volatile
material. Regenerate the snapshots after an intended markup change with
`uv run pytest tests/test_cuprum_snapshots.py --snapshot-update`, then review
the `.ambr` diff — an unexpected cascade of changes means a redaction is
missing, not that the snapshot should be accepted wholesale.

`tests/test_cuprum_browser.py`, marked `playwright`, checks the responsive
contract at the breakpoints section 5.5 describes by reading computed styles
and boxes back from `agent-browser` against the built `public/` tree: the route
map trades its strip for a drop-down below 80rem, the documentation rail folds
into a drop-down below 64rem, the capability matrix turns its rows into cards
below 48rem, the content panels run full bleed below 480px, and the page does
not scroll horizontally at 320px.

`tests/test_cuprum_build.py`'s
`test_every_configured_route_is_published_with_its_markers` is the route-set
contract: every route `config/pages.yaml` declares for the Cuprum sub-site is
read from the config, not the built tree, so a page the build silently drops
fails by name, and each is checked for the markers its kind needs — a guide
carries a code panel and a plate, an API group carries an entry article, and an
example carries a facts list and a code panel.

### 5.8. The forthcoming-capability previews: `forthcoming_data.jinja`

`templates/netsuke/forthcoming_data.jinja` holds `previews`, the single ordered
catalogue behind every forthcoming-capability page: the hub's card grid, each
preview's sidebar, header chip, and previous/next footer, and the roadmap's
links into a preview's sections all render from this one list, so adding a
preview, renaming a section, or retargeting a release means editing one entry.
Each entry carries:

- `key` — the page's slug under `/netsuke/forthcoming/`.
- `title` — the page's `<h1>` and card heading.
- `short` — the sidebar and footer label.
- `icon` — the Carbon icon on the hub card.
- `tile` — the utility class that colours the card's icon tile.
- `target` — the release the preview is aimed at, or `none` when no release
  has been named upstream.
- `stage` — how far the work has got: a sketch, a proposed RFC, or a branch
  with code on it.
- `summary` — the hub card's copy; trusted template data, rendered with
  `| safe`, so it may carry `<code>` and other inline markup.
- `sections` — the page's in-page anchors, in order.
- `sources` — the upstream documents the page is written from.

The list is ordered by how near each capability is: named releases first,
earliest first, then proposals with no release.

The macros:

- `href(key, section=none)` — the URL of a preview, or of one of its
  sections. An unknown preview, or a section not listed in that preview's
  `sections`, calls an undefined function, which fails the build with a
  MiniJinja `TemplateError` rather than publishing a link to nowhere — the same
  device `api.ref` uses for Cuprum's API reference (section 5.5).
- `target_label(entry)` — the chip text naming how near a preview is.
- `chip(entry)` — the status chip built from `target_label`.
- `sidebar(key)` — the preview sidebar: every preview, with the current one's
  sections nested beneath it, then the current page's sources.
- `header(key)` — a `{% call %}` block whose body is the lede: it renders the
  breadcrumb, kicker, release and stage chips, and title, then the caller's
  content as the standfirst paragraph.
- `footer(key)` — the previous and next previews in list order; the ends
  loop back to the hub.
- `cards()` — the hub's card grid.
- `index_list()` — a compact index of every preview, for the docs and guides
  hubs.

Every preview page imports the module as `fc`: `pages/forthcoming.jinja` calls
`fc.cards()` for the hub, each `pages/forthcoming-<key>.jinja` calls
`fc.sidebar`, `fc.header`, and `fc.footer` for its own key and `fc.href` for
links to other previews, and `docs.jinja` and `guides.jinja` call
`fc.index_list()` on their hubs. The roadmap's `tracks` data names an optional
`preview` key per track, and links each item with `fc.href(key, item.section)`,
so a roadmap link and the anchor it targets cannot drift apart.

Adding a preview or renaming a section means:

1. Add or edit the entry in the `previews` catalogue.
2. Register the page in `config/pages.yaml`, under the Netsuke sub-site's
   `content_pages`, with `nav_href: /netsuke/roadmap/`.
3. Make the page's `<section id="…">` values match `sections` in the same
   order.
4. Add the slug and title to `PREVIEW_TITLES` in `tests/test_netsuke_site.py`
   and to `PREVIEW_KEYS` in `tests/test_netsuke_chrome.py`.
5. Rebuild and re-record the netsuke render baseline.

Every preview page shares the same closing run of sections: `shallow-end`
("From the shallow end"), `confidence` ("Confidence") where the stage warrants
it, and `access` ("Accessibility & localization").

| Modifier    | Effect                                                                                                                                                          |
| ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| _(none)_    | The default chip: a boxwood-pale pill with a stone border.                                                                                                      |
| `--inverse` | Translucent chip for a dark surface.                                                                                                                            |
| `--warning` | Amber-toned chip for a caution or stage marker.                                                                                                                 |
| `--muted`   | Flat boxwood chip for a de-emphasized status.                                                                                                                   |
| `--success` | Matcha-toned chip for a positive status.                                                                                                                        |
| `--inline`  | A chip set inside running text, kept shorter than the line box so a marked line keeps its neighbours' leading; used for the roadmap's "new in release" markers. |
| `--brand`   | Indigo-toned chip for a primary/brand status.                                                                                                                   |
| `--accent`  | Vermilion-toned chip for an accent status.                                                                                                                      |
| `--filter`  | An interactive filter chip, with its own hover state.                                                                                                           |
| `--active`  | The selected state of a `--filter` chip.                                                                                                                        |

_Table 7b: the `.hm-chip` component and its modifiers, in
`src/styles/netsuke/himotoshi.css`._

### 5.9. rstest-bdd's needlework, samples, and storybook

The rstest-bdd sub-site at `/rstest-bdd/` is the lantern picnic sewn by hand:
felt patches, running stitches, blanket-stitched hems, a patchwork strip, and
Marrow the crab with Clover the rabbit and Bobbin the felt robot, who stand for
the three amigos. `templates/rstest-bdd/components.jinja` holds its macros;
import it as `ui`.

| Macro                           | Draws                                                                   | Classes                       |
| ------------------------------- | ----------------------------------------------------------------------- | ----------------------------- |
| `button`, `bead`                | A felt button pressed onto the page; a round felt button with a numeral | `.rb-btn`, `.rb-bead`         |
| `page_head`, `figure`           | An inner page's first viewport; an illustration sewn into a wool patch  | `.rb-page-head`, `.rb-figure` |
| `section_head`                  | A numbered section head: bead, kicker, heading, lede                    | `.rb-section-head`            |
| `code_panel`, `sample`          | A night-blue code panel; the same, holding a whole file from `samples/` | `.rb-code`, `.rb-code-scroll` |
| `output`, `note`, `facts`       | A run's real output; a stitched note or caveat; a row of facts          | `.rb-output`, `.rb-note`, …   |
| `guide_card`, `matrix`, `pager` | A pattern-book card; a table that becomes patches below 48rem; a pager  | `.rb-card`, `.rb-matrix`, …   |

_Table 7c: the rstest-bdd macros and the component classes they pair with._

Every class carries an `rb-` prefix, and `tests/test_rstest_bdd_build.py` fails
if a page uses a daisyUI component name, for the reason section 5.5 gives. The
materials are in `src/styles/rstest-bdd/needlework.css`: `.rb-stitched` sews a
running stitch inside an element's edge, `.rb-seam` is a dashed divider,
`.rb-blanket-top` hems a band to whatever sits above it, `.rb-quilted` lays a
quilting lattice over a padded ground, `.rb-patchwork` is the strip above the
footer, and `.rb-patch--<colour>` sets a patch's fill. A stitch draws with
gradients rather than a dashed border, so its length is the same in every
browser, and takes its thread from `--rb-stitch`, which each patch colour and
dark band re-points; `--rb-blanket` overrides it for a blanket stitch whose
loops cross onto a cream ground. Pumpkin is Marrow's colour and a fill only:
thread on it measures 4.26:1, so it carries no type.

The code on the sub-site is the code of a real Cargo package,
`templates/rstest-bdd/samples/`, which depends on the crates.io release named by
`rstest_bdd_version` in `config/pages.yaml`. `ui.sample('tests/lantern.rs')`
includes a whole file with `{% include %}`, and an excerpt in a
`ui.code_panel(…, sample='tests/lantern.rs')` names the file it was cut from.
`test_every_sample_panel_is_a_run_of_its_sample` holds each panel to
consecutive lines of its file, and
`test_the_sample_crate_pins_the_documented_release` holds the package's
versions to the config. Because the templates include the samples, no sample
may contain a Jinja delimiter, which a test also checks. Run the samples with:

```bash
make rstest-bdd-samples
```

It needs a Rust toolchain and the network, so it is not one of the commit
gates. When the release moves, bump the package's dependencies and the
`template_vars` together, rerun the samples, and update every transcript shown
with `ui.output`, which are copied from real runs. The package's `target/`
directory is git-ignored.

The data lists under `templates/rstest-bdd/data/` drive the repeated structure:
`guides.jinja` the pattern book's cards, each guide's position, and its pager;
`story.jinja` the home page's eight chapters and their tabs; and
`roadmap.jinja` the released, pinned, and chalked-out patches. Every guide
extends `pages/_guide.jinja` and sets `guide_slug`, `thesis`, and `sections`;
the one `sections` list renders the sticky rail from 64rem and the `<details>`
drop-down below it, and a test holds both to the page's `<section>` ids.

The home page's storybook is rung 5 of the ladder in `AGENTS.md`. Without
script, all eight chapters sit in a horizontally scrolling, keyboard-reachable
strip, and the tabs are fragment links. `storybook.ts` marks the tab for the
chapter in view with `aria-current="true"`, scrolls the strip rather than the
page when a tab is chosen, moves focus to the chapter, and reveals the previous
and next buttons, which stay `hidden` in the markup because they do nothing
without it. `nearestIndex` and `counterText` are its pure queries;
`createStorybook(deps)` takes a document, an animation-frame `requestFrame`,
and a `prefersReducedMotion` query. `copy-code.ts` is Cuprum's copy button with
`data-rb-copy` attributes. Both scripts report their outcomes through the
optional `telemetry.ts` hook; see section 6.5 for the seam, its vocabularies,
and the `data-rb-*` contract in full.

The cast never appears on a legal notice: `shared_content_page.jinja` empties
the footer's `footer_art` block, which credits the illustrations, and
`test_legal_pages_carry_no_illustration` checks it.
`tests/test_rstest_bdd_browser.py`, marked `playwright`, runs axe over every
page at 390 and 1440 pixels, checks that no page scrolls sideways at 320
pixels, and drives the storybook.

### 5.10. wireframe's logotype, plates, samples, and copy controls

The wireframe sub-site at `/wireframe/` follows the Common Signal identity;
[wireframe sub-site](wireframe-site.md) records it, the release facts the copy
rests on, and the provenance of the art. Four mechanisms are specific to it.

- **Keyed logotype.** `scripts/build_wireframe_logo_assets.py` derives the
  lockup, wordmark, symbol, and favicons in
  `src/static/wireframe/assets/logos/` from the supplied raster master, keying
  its black ground to alpha. Pass it the master's path; numpy and Pillow are
  dev dependencies for it. `test_the_logo_is_the_supplied_artwork` holds every
  brand image to the keyed files, and `test_the_protected_logos_are_unchanged`
  holds the files to `tests/fixtures/wireframe-logos.sha256`.
- **Plates.** Every illustration is a Three.js scene from
  `leynos/wireframe-3js`.
  `make wireframe-plates WIREFRAME_3JS_SOURCE=../wireframe-3js` exports the pin
  in `scripts/import_wireframe_plates.py`, applies
  `scripts/wireframe-plates/*.patch`, builds it with the source's own
  `make build`, and vendors the self-contained module and the chosen posters
  under `src/static/wireframe/assets/vendor/plates/` with a `PROVENANCE.txt` of
  hashes. `make check-wireframe-plates` exports the pin and applies the patches
  in a scratch directory, then runs the upstream build there. The build uses
  `npm ci`, which can need network access. The check compares this fresh output
  with the vendored files and leaves them untouched.
  `templates/wireframe/data/plates.jinja` catalogues each plate's title, alt
  text, caption, and status, and the `plate` macro renders the poster, hidden
  controls, and caption. `plates.ts` sets the initial motion mode in the head
  so a poster never flashes before a live scene's paint-in. It imports the
  module on demand and mounts `<wireframe-plate>`: on load for the hero and on
  intersection for the rest when animation is enabled. The header toggle saves
  an explicit choice in session storage and sets `data-wf-motion` on the
  document root to coordinate CSS and the controller. Static removes the
  scenes, and each autoplaying plate's pause overlay stops its clock and scroll
  drive. When the browser requests reduced motion, a Play click opts in one
  plate through the local `allow-motion` patch. It is rung 6 because the scene
  is a vendored custom element with its own canvas lifecycle; the site's own
  code stays a rung-5 script. The `scene` macro sets a plate full-bleed behind
  a chapter's words with a diagram projected beside them, and `interlude`
  breaks a plate out of a guide's column; both live in
  `src/styles/wireframe/scenes.css`. `data-wf-drive` ties a plate's camera,
  clock, or glass to the scroll under ordinary motion. A patch that redraws a
  scene needs its still re-rendered with `make wireframe-posters`, which runs
  `scripts/render_wireframe_posters.py`. That target needs `agent-browser` on
  `PATH` and the local GPU stack. It writes the stills to
  `scripts/wireframe-plates/posters/`, which the importer copies over the
  source's posters. It is not a commit gate, and `make check-wireframe-plates`
  (`--check`) does not re-render the stills. A newly redrawn plate also needs
  its ID added to `PATCHED` in the script.
- **Anchored samples.** `_code.jinja`'s `code(file, anchor)` macro includes a
  file from the Cargo package under `templates/wireframe/samples/` and keeps
  the lines between `// ANCHOR: name` and `// ANCHOR_END: name`.
  `test_every_sample_panel_is_a_run_of_its_sample` and
  `test_every_anchor_a_panel_names_exists` hold panels and anchors to the
  files, and `make wireframe-samples` compiles and runs the package against the
  published wireframe crate that `wireframe_version` names. It needs a Rust
  toolchain and the network, so it is not one of the commit gates. When a
  release is published, relock with
  `cargo fetch --manifest-path templates/wireframe/samples/Cargo.toml` before
  running the target: `cargo update -p wireframe` cannot match a lock entry
  that has no registry source. `pages bump` reads GitHub's latest release,
  which skips pre-releases. The steps are in
  [Moving to a new release](wireframe-site.md#moving-to-a-new-release).
- **Copy controls.** `copy-code.ts` is rstest-bdd's copy button with
  `data-wf-copy` attributes and no telemetry hook. Command panels draw their
  `$` prompt in CSS, so it never reaches the clipboard.

The Bun tests load `presentation`, `driven`, `evictionCandidate`,
`createPlateController` and `MAX_LIVE` from `plates.ts`. `MAX_LIVE` is a soft
limit on renderers. The controller evicts only when mounting, and it keeps
every visible plate mounted. See
[the playback rules](wireframe-site.md#playback). The copy script exposes
`createCopyController`, `stripPrompts`, `copyLabel` and `panelText` to its
tests.

The plate controller composes the motion preference, cached runtime loader,
eviction query and DOM rendering helpers. It orders mount and focus updates
together so a runtime import that completes after a preference change uses the
plate's current state. The early head script selects the initial mode at the
browser boundary before the controller binds any controls.

`_code.jinja` is kept apart from `components.jinja` because the shared
legal-page renderer does not load the `highlight` extension, and the layout
imports `components.jinja` on every page, legal notices included. The text
checks that the wireframe build tests share live in
`tests/support/wireframe_checks.py`, so that each can be tested without a
build. The helpers are pure functions:

- `panel_is_run_of(panel, source)` holds a rendered code panel to consecutive
  lines of its sample, verbatim. Only anchor lines, the indentation common to
  the run, and the blank lines around it may differ. The check refuses to
  remove common indentation from a run that touches a multiline Rust string,
  since doing so can change its value.
- `unexpected_versions(text, allowed)` returns each release, or `v`-tag, that
  `text` names and `allowed` lacks. It recognizes any numeric major version and
  compares the full version, including its prerelease suffix.
- `unexpected_page_versions` checks prose one sentence at a time and allows
  earlier release references in migration and mxd discussion.

The wireframe suites are these. `docs/wireframe-site.md`'s Checks section lists
what the build suite asserts in full.

- `tests/test_wireframe_build.py` runs against the built `public/` tree, through
  the `built_site` fixture that runs `bun run build`. It covers routes, local
  links and fragments, sample parity, the generated syntax partial and keyed
  logotype, the protected logo bytes, the vendored plates, the home page's
  section order, and the legal pages.
- `tests/test_wireframe_browser.py`, marked `playwright`, runs axe over every
  page at 390 and 1440 pixels, checks that at 320 only a code or table region
  scrolls sideways, and drives the plate runtime in both motion modes.
- `tests/test_wireframe_plate_runtime.py`, also marked `playwright`, drives the
  vendored `<wireframe-plate>` runtime's `tempo`, `approach`, and `warp`
  attributes on the home page's hero plate, and reads back the element's clock
  and the renderer's `approach` and `warp`. A bounded Hypothesis test feeds
  generated attribute values through the live runtime to check clamping and
  defaults.
- `tests/test_wireframe_logo_assets.py` unit-tests the logo build.
- `tests/test_wireframe_plate_tools.py` covers plate import, drift checks, and
  poster rendering.
- `tests/test_wireframe_plate_inventory.py` holds the poster override inventory
  to the scenes changed by the patches.
- `tests/test_wireframe_checks.py` unit-tests `panel_is_run_of` and
  `unexpected_versions`, rendering the panel cases through the real highlight
  filter. Hypothesis varies source windows, literal changes and complete
  version strings.
- `tests/js/wireframe-plates.test.mjs` holds plate playback to the motion table
  in the identity specification, with fake media queries, observers, and
  runtime loaders. It also property-tests the live-plate cap and `driven`'s
  ranges with fast-check.
- `tests/js/wireframe-copy-code.test.mjs` covers the copy controls' DOM, their
  controller under a manual clock, and the clipboard behaviour, and holds
  `stripPrompts` to a line-wise oracle.

### 5.11. pgtestkit's drawings, samples, and examples

The pgtestkit sub-site at `/pgtestkit/` is one page and the shared legal pages.
[pgtestkit sub-site](pgtestkit-site.md)
records its identity, its photographs, and what to change when the release
moves.

- **Drawings.** `templates/pgtestkit/_drawings.jinja` builds each line drawing
  from small private macros for an entity, a relationship's ends, and a line.
  `draw(name)` picks one by name, for the lists in `data/`.
- **Code panels.** The `command` and `sample` macros in `_code.jinja` render a
  shell command and a file from the Cargo workspace under `samples/`. `sample`
  includes the file verbatim, and `make pgtestkit-samples` runs the workspace.
  The target needs a Rust toolchain, network access for the first run, and the
  `pg_worker` binary matching pgtestkit 0.9.1 on `PATH` (or
  `PG_EMBEDDED_WORKER` set to its path), so it is not a commit gate; see
  [pgtestkit sub-site](pgtestkit-site.md#code-samples) for the installation
  steps.
- **Guide links.** `data/guide.jinja` names every section of the users' guide
  the page links to. A build test follows each one to its heading.
- **Examples.** The examples are switched by radio buttons and `:has()`, so
  they need no script. `choose-example.ts` adds the one thing CSS cannot do: a
  link that names an example, `data-pk-choose="diesel"`, checks its button.
- **Browser-side APIs.** `src/static/pgtestkit/assets/js/copy-code.ts` exports
  `stripPrompts`, `copyLabel`, `panelText`, `createCopyController(deps)` (with
  its `CopyDeps` contract of `document`, `clock`, and `getClipboard()`),
  `RESET_MS`, and `ANNOUNCE_DELAY_MS`.
  `src/static/pgtestkit/assets/js/choose-example.ts` exports
  `chooseExample(doc, key)` and `wireLinks(doc)`.
  `src/static/pgtestkit/assets/js/nav-popover.ts`, loaded by `_layout.jinja` on
  every page including legal pages, exports `DESKTOP_QUERY`,
  `closeIfOpen(nav)`, and `wireNavPopover(doc, host)` to close an open
  `[data-pk-nav-popover]` popover when the viewport crosses `64rem`. The Bun
  tests in `tests/js/pgtestkit-*.test.mjs` drive all three modules.

`SKIP_PLAYWRIGHT=1` deselects the `playwright`-marked suites from `make test`.

## 6. Browser-side components

Browser-side scripts under `src/static/<site>/assets/js/` are TypeScript files
that follow one shared convention: a plain immediately invoked function
expression (IIFE) module, guarded by the same `module.exports` hook described
below. Loading and bootstrap otherwise differ by site. Twenty-two of the
twenty-six scripts (Netsuke, Stilyagi, Episodic, Cuprum, rstest-bdd's
`copy-code.ts` and `storybook.ts`, Wireframe's `copy-code.ts`, and pgtestkit's
`copy-code.ts`, `choose-example.ts`, and `nav-popover.ts`) are loaded with
`<script defer>` and guard their own initialization on `document.readyState`
(running immediately if the document has already finished loading, or waiting
for `DOMContentLoaded` otherwise). Weaver's `telemetry.ts` and `mobile-nav.ts`,
and rstest-bdd's `telemetry.ts` are each loaded with a plain `<script>` at the
end of `<body>` and run immediately and unconditionally, with no
`readyState`/`DOMContentLoaded` gate. Wireframe's `plates.ts` runs as a plain
script in the head so it can set motion mode before the browser paints a
poster. It waits for `DOMContentLoaded` when `document.readyState` says the
parser is still running. Where a component's behaviour has a pure decision
worth testing in isolation — no DOM, no timers — that function is exported via
`module.exports` at the end of the IIFE, guarded by
`typeof module !== "undefined"` so the same file still runs unmodified as a
plain browser script. `docs-scrollspy.ts` exports `pickActiveIndex` (which
heading is currently being read); `config-keys.ts` exports `nextTabIndex`
(which tab an arrow/Home/End keypress should move to). `mobile-nav.ts` has no
such function — its logic is DOM interaction throughout — and exports nothing.

The `.ts` file is the source of truth. `bun run build:js`
(`scripts/compile-browser-scripts.ts`) strips the types with swc and writes the
result as `.js` at the mirrored path under `public/`, which is what the
templates load and the tests `require`. The compiler is run with
`isModule: false` and no module transform, so the output keeps the IIFE, the
`"use strict"` directive, the comments, and the `module.exports` guard; the
only thing that changes is that the types are gone. `copy-static.ts` skips
`.ts` files, so nothing under `src/static` reaches `public/` in two forms.
`make typecheck` checks the scripts against `tsconfig.browser.json` in strict
mode (section 2.4); swc does not, so a type error fails the gate rather than
the build.

Types are the only thing a migrated module gains. Each `querySelector` result
is typed as the element its handler reads and narrowed with an early return;
the injected `deps` objects (`copy-buttons.ts`, `config-keys.ts`,
`site-search.ts`, Cuprum's `copy-code.ts` and `routemap.ts`) are named
interfaces so the browser wiring and the test fakes are held to the same shape;
the `data-*` vocabularies are typed where a module reads more than one. Where
the checker cannot narrow — a `var` or a hoisted `function` declaration reading
a root that an early return has already guarded — the lookup is cast at the
point of the guard, with a comment saying so, rather than the module being
restructured around the checker.

Where a module has no pure decision to extract, it is tested against a real DOM
instead. `tests/js/helpers/mobile-nav-harness.mjs` builds a happy-dom window,
injects the markup the templates render, and evaluates the shipped script into
it, so the tests drive genuine event dispatch and a genuine `activeElement`.
Both `mobile-nav.js` modules are covered this way. The choice is deliberate:
what those modules can get wrong is which element holds focus after a keypress,
and a fake DOM with handwritten focus bookkeeping would largely be testing
itself. Prefer the fake DOM used by `config-keys.test.mjs` when the behaviour
under test is a decision; reach for the harness when it is an interaction.

Underneath both approaches sits a global preload: `bunfig.toml`'s
`[test].preload` loads `tests/js/happydom.ts`, which calls
`GlobalRegistrator.register()` from the `@happy-dom/global-registrator`
development dependency. That gives every suite under `tests/js` a real global
`document`, `window`, and event machinery before a single test runs, so a suite
can assert against `document` directly without constructing one. Suites that
need an isolated window — the mobile-nav harnesses above — still build their own
`Window` rather than touching the global one; the two coexist without
interference.

The Stilyagi widgets are tested against that global document.
`tests/js/helpers/stilyagi.mjs` mounts template-faithful fixtures — one per
widget, mirroring the markup in `templates/stilyagi/pages/design.jinja`,
`docs.jinja`, and `roadmap.jinja` — into `document.body`, then evaluates the
matching compiled widget script from `public/stilyagi/assets/js/`, as the other
harnesses do, so `build:js` has to have run. Its fixtures must stay in step
with the templates they mirror. The widgets attach listeners only inside
`body`, which the harness relies on for isolation: its `reset` clears
`document.body` and restores any patched globals — including the controllable
`IntersectionObserver` stub it installs for the docs page's section rail —
between tests. The primitives both harnesses share — evaluating a script
against a window, dispatching a click, pressing a key — live in
`tests/js/helpers/dom.mjs`.

`mobile-nav-harness.mjs` also supplies the traces both drawer suites run over.
It exports `TRANSITIONS`, the six things that can happen to an open drawer —
`toggle`, `tab`, `shift-tab`, `escape`, `wide`, `narrow` — and
`exhaustiveTransitionSequences({ depth = 4 })`, which returns every trace over
that set up to `depth`, each one prefixed by the opening `toggle` because a
closed drawer ignores almost everything and such a trace proves nothing about
the focus trap. Traces run from two transitions long up to `depth`, and the
count is the sum of `TRANSITIONS.length ** k` for k from 1 to `depth - 1`: 258
at depth 4, 1554 at depth 5. Growth is exponential, so the depth is the budget
— each trace builds a fresh DOM.

It replaced `generatedTransitionSequences(seed, …)`, which sampled the space
randomly. For a state machine this small, the space is finite and enumerable,
and enumerating it turns the claim from "these traces held" into "no trace of
this length breaks the invariants", which is what the suites are for. It also
removes the seed, and with it the question of what the run happened not to draw.

`tests/js/mobile-nav-traces.test.mjs` tests the generator itself, because both
suites iterate whatever it returns. An empty return would leave them passing
having asserted nothing, and a loop over no items is not a failure.

The Weaver drawer suites share a harness of their own,
`tests/js/helpers/weaver-drawer.mjs`. Its `setUp` builds a happy-dom page with
the sidebar markup `templates/weaver/` renders, evaluates the shipped drawer
script into it (and `telemetry.js` too, when called with
`{ telemetry: true }`), and returns the parts a test drives — `sidebar`,
`toggle`, `backdrop`, `isOpen()`, and the recorded `events`. Because
`evaluateScript` runs shipped scripts against the process's own `globalThis`
rather than the happy-dom window's, `setUp` installs a telemetry sink there and
touches three process globals: `df12WeaverNavTelemetry`, `df12WeaverTelemetry`,
and `df12WeaverCopy`.

On a test's first `setUp` call — and only that one — the helper snapshots those
globals' prior values, so repeated `setUp` calls within one test do not
overwrite the snapshot with values the harness itself installed. The exported
`tearDown` restores them, and every file that imports `setUp` must register it
with `afterEach(tearDown)`; skip it and the sink leaks into whichever test file
the runner loads next. `tests/js/weaver-drawer-harness.test.mjs` pins this
contract with sentinel-identity tests.

Bun tests under `tests/js/` cover these pure functions, and they `require` the
**built** copy from `public/`, not the source under `src/static/`:

```javascript
const { nextTabIndex } = require("../../public/netsuke/assets/js/config-keys.js");
```

This means the compile step must have run before the suite sees a source
change, so `make test-js` runs `bun run build:static` and `bun run build:js`
before `bun run test:js`. Driving `bun test tests/js` directly skips that, and
will quietly test the previous form of anything edited since the last build.
(`make build` does not cover it: that target builds the Python virtual
environment, not the site.) The harnesses that evaluate a whole script through
`new Function` rely on the same thing: the compiled output is still a classic
script, so it runs there exactly as it does in a `<script>` tag.

Nothing here is bundled or module-loaded: the compiler removes types and
nothing else. There are no ES modules, no classes, and no custom elements
anywhere on the site at the time of writing. Encapsulation is the IIFE and
nothing else, with the DOM contract expressed through `data-*` attributes so
that restyling cannot break a selector, and an early return when the root
element is absent so one `defer` script can be loaded on pages that do not use
it — `doc-search.js` is included on thirteen pages this way.

`src/static/episodic/assets/js/site-search.ts` follows the same plain-script
shape. It exposes nine helpers when `module.exports` is available:
`createIndexCache` for shared in-flight index loads, `fetchEpisodicSearchIndex`
for fetching and deserializing the MiniSearch payload, `searchEpisodicIndex`
for query-time ranking, `initialiseEpisodicSearch` for one root,
`initialiseAllEpisodicSearch` for the document, `durationBucket` for the fixed
telemetry duration classes, `emitSearchTelemetry` for its bounded event schema,
`isIndexPayload` for checking that a fetched index file carries a serialized
index and the `fields` MiniSearch needs to read it back (a payload that fails
is rejected through the existing load-error path), and `isSearchHit` for
checking that a deserialized result carries the stored fields the listbox
renders and navigates to, each as a string, so a malformed record is dropped
rather than rendered. A dropped record is reported once per search root through
`console.warn`, with a count only and nothing quoted from the index. The
initializers accept injected loader, search, and navigation dependencies so
their DOM behaviour can be tested without a network request or navigation.
Their roots must provide the `data-search-root`, `data-search-index`,
`data-search-input`, `data-search-panel`, `data-search-results`, and
`data-search-meta` contract. The search helpers are written so the loading
boundary stays outside the query path: queries only consult an already-loaded
index, while initialization owns the fetch and failure handling. Failed cache
entries are evicted, allowing a later root initialization to retry.

`src/static/netsuke/assets/js/doc-search.ts` exposes four helpers when
`module.exports` is available: `createIndexCache` for shared in-flight index
loads, evicting a failed or empty load, so a later root can retry;
`isDocSearchHit` for the stored-field check before a result is rendered, with
`pageTitle` required because the index builder always stores it;
`isIndexPayload` for the fetched index file's shape check, where a payload that
fails is treated as no index and the search box reports the index as
unavailable; and `siteRootFromIndexPath` for the sub-site root recovered from
the index path. As with the Episodic module, a dropped record is reported once
per search root through `console.warn`.

`tests/js/cuprum-copy-code.test.mjs` and `tests/js/cuprum-routemap.test.mjs`
drive `createCopyController` and `createRouteMapController` through the same
kind of fakes: a manually advanced clock, a clipboard whose write resolves,
rejects, or is missing, and, for the route map, a viewport whose scroll and
resize listeners a test fires by hand and an animation-frame queue it runs on
demand, so a burst of events is shown to coalesce into one frame rather than
inferred. Both suites also carry fast-check properties: `stripPrompts` against
a line-wise reference that strips one leading `$` and its following space per
line, and `pickActiveIndex` against an oracle that states the same rule the
implementation does — the last section at the foot of the page, else the last
one whose top has passed the offset.

### 6.1. Episodic search telemetry

Search-index observability is optional and privacy-preserving. A production
host may set `window.df12EpisodicSearchTelemetry` to a function before the
deferred search script loads; without that function, telemetry is a no-op. The
sink receives only fixed labels: `operation` (`episodic-search-index`),
`outcome` (`requested`, `success`, `failure`, or `evicted`), `cache_state`
(`hit`, `miss`, or `evicted`), `attempt` (`initial` or `retry`), and, for load
outcomes, a bounded `duration_bucket`. It therefore records cache hits and
misses, load outcomes, failure eviction, retry outcomes, and coarse duration
without transmitting search queries, document text, paths, URLs, or persistent
identifiers. A telemetry sink must treat the event as operational metadata only
and must not enrich it with page or user data.

An element may still carry an id for the stylesheet or for an ARIA
relationship; what the convention rules out is _script_ depending on one. The
Netsuke navbar is the worked example: `#navbar` and `#navbar-mobile-menu` are
load-bearing for `himotoshi.css` and for the toggle's `aria-controls`, so they
stay, while `mobile-nav.js` addresses the same elements as `[data-mobile-nav]`,
`[data-mobile-nav-toggle]`, and `[data-mobile-nav-menu]`. The toggle and menu
are resolved within the root rather than from the document, so the root is the
only thing a page has to get right.

The convention's limits are worth naming because they decide when to leave it.
A module is a file plus a `data-` prefix, so nothing enforces one instance per
root, nothing provides a lifecycle beyond first run, and nothing tells CSS that
a script has upgraded the markup — `config-keys.js` has to add an `is-enhanced`
class by hand for that. When a behaviour outgrows those limits, the next step
is a custom element in the light DOM, which supplies all three: one instance
per root, `connectedCallback`, and `:defined`. See the ladder in the "Styling"
section of [AGENTS.md](../AGENTS.md); a custom element is its last rung, and
the site does not use a front-end framework at all.

### 6.2. The Weaver mobile drawer

`src/static/weaver/assets/js/mobile-nav.ts` turns the sidebar into a drawer
below the tablet breakpoint. It builds its own controls rather than expecting
them in the markup, so a page supplies three hooks and gets the rest.

**What a page must provide.** The script returns early — silently, leaving the
page exactly as it was — unless it finds all three:

| Hook                       | What it is                                  |
| -------------------------- | ------------------------------------------- |
| `#sidebar`                 | the element that becomes the drawer         |
| a `nav` inside it          | the links; given `id="sidebar-nav"` if bare |
| `[data-mobile-nav-header]` | where the toggle is placed                  |

The early return is why `shared_content_page.jinja` had to grow the header
hook: the legal pages had a sidebar and a nav but no header, so they shipped
without mobile navigation at all and nothing said so.

**What the script adds.** A `button#mobile-nav-toggle` inside the header and a
`div#mobile-nav-backdrop` after the sidebar. The button carries no markup of
its own: it wears `.weaver-brand-mark`, which supplies the indigo block, the
glyph, and the centring from `src/styles/weaver/chrome.css`. Its accessible
name is an `aria-label` that changes with its state, and `aria-controls` points
at the nav's id.

**The two classes that drive the CSS.** `has-mobile-nav` goes on `<html>` as
soon as the script runs, and is what lets the stylesheet hide the nav — without
it a reader with JavaScript disabled would be left with a navigation nothing
can open. `mobile-nav-open` goes on `#sidebar` while the drawer is open, and is
the selector for both the drawer itself (`#sidebar.mobile-nav-open nav`, which
is `display: block; position: fixed`) and the backdrop
(`#sidebar.mobile-nav-open ~ #mobile-nav-backdrop`).

**One breakpoint, written twice.** The stylesheet's drawer rules sit in
`@media (max-width: 1023px)`; the script watches
`matchMedia("(min-width: 1024px)")` and closes the drawer when that starts
matching, so the page is never left scroll-locked behind a drawer that the
layout has just hidden. The two are the same boundary and have to move together.

**Scroll locking is vertical only.** Opening the drawer saves
`document.body.style.overflowY` and sets it to `hidden`; closing restores what
was saved. It must be `overflowY` and not `overflow`: the body already carries
`overflow-x: hidden` from a class, and setting both inline replaces that
declaration for as long as the drawer is open, letting the page jump sideways.
Because the computed value is the same either way, only the inline declaration
distinguishes them — which is what `tests/test_weaver_browser_interaction.py`
asserts.

**Focus.** Opening saves `document.activeElement` and moves focus to the first
focusable element in the nav, or to the nav itself if it has none. A `keydown`
handler traps `Tab` inside the drawer while it is open. Closing restores the
saved element — unless it was `<body>`, is no longer connected, or cannot take
focus, in which case focus goes to the toggle. `<body>` is the common case:
someone who opened the drawer by tapping it had nothing focused, and returning
focus to `<body>` would strand it on a hidden nav link.

**Four ways to close**, each reported with its own telemetry reason: the
toggle, the backdrop, any link in the nav, and `Escape`. The breakpoint
crossing is a fifth, and is the one a reader does not initiate.

### 6.3. Weaver chrome telemetry

The Weaver drawer and its copy controls report through the same optional hook
model as Episodic search. A production host may set
`window.df12WeaverNavTelemetry` to a function before `telemetry.js` runs, which
happens immediately, at the end of `<body>`, with no `defer` and no
`DOMContentLoaded` gate; without it, `src/static/weaver/assets/js/telemetry.ts`
is a no-op and nothing is collected. A sink that throws is caught and ignored
because observability must not be able to break the drawer or the button it was
watching.

Every event has the same shape, and the whole of what may leave the page is
declared as three frozen vocabularies at the top of that file:

| Field       | Values                                                                                                                  |
| ----------- | ----------------------------------------------------------------------------------------------------------------------- |
| `component` | `weaver-mobile-nav`, `weaver-copy-button`                                                                               |
| `operation` | `drawer`, `clipboard`                                                                                                   |
| `outcome`   | `initialized`, `opened`, `closed`, `focus-restored`, `copied`, `failed`                                                 |
| `reason`    | `toggle`, `backdrop`, `nav-link`, `escape`, `breakpoint`, `saved-element`, `toggle-fallback`, `unavailable`, `rejected` |

_Table 8: every field a Weaver chrome telemetry event may carry._

`reason` is present only where an outcome has more than one cause worth
separating: which of the five things closed the drawer, whether focus went back
to where it came from or fell back to the toggle, and whether a clipboard write
found no API or was refused one. An `operation`, `outcome` or `reason` outside
those lists is dropped rather than emitted, so the table is the schema rather
than a description of it.

What it therefore records is that a drawer was built, opened, and closed for a
stated cause; where focus went afterwards; and whether a copy succeeded. What
it cannot record — because there is nowhere in the schema to put it — is a URL,
a page path, a navigation label, the copied text, or anything identifying a
person or persisting between visits. A sink must treat the event as operational
metadata and must not enrich it with page or user data.

**The inspection point for a maintainer is
`src/static/weaver/assets/js/telemetry.ts`.** It is about a hundred lines, the
vocabularies are the first thing in it, and `emit` is the only function that
calls the sink. Reading those two things is the whole of the privacy argument;
`tests/js/weaver-telemetry.test.mjs` is the enforcement, and it tries to get
page data, clipboard contents and identifiers into an event rather than only
checking the happy path.

The copy controls need a seam because they are inline `onclick` handlers in the
templates. They call `df12WeaverCopy('…')`, which writes to the clipboard and
reports the outcome; the text is passed to the clipboard and never to the sink.
`telemetry.js` is loaded before `mobile-nav.js` and defines the API
unconditionally, because `mobile-nav.js` returns early on a page without the
drawer's markup while the install page's copy buttons still need it.

### 6.4. The config-keys component

`config-keys.js` drives the "config keys" browser on the configuration docs page
(`templates/netsuke/pages/docs-configuration.jinja`), which pairs each key
group's label with an always-present code extract.

**DOM contract.** A container carries `data-config-keys`. Inside it:

- `[data-config-keys-labels]` wraps one `[data-config-keys-key]` per group,
  each holding a `[data-config-keys-label]` (the group's heading) and
  optionally a `[data-config-keys-note]` (a paragraph describing the group).
- `[data-config-keys-panels]` wraps one `[data-config-keys-panel]` per group,
  in the same order as the keys. The component requires a `panels` list, a
  `labels` list, and an equal, non-zero count of keys and panels; it does
  nothing otherwise (`initGroup` returns early).
- Every panel carries `tabindex="0"` in the template markup, independent of
  which mode is active, so it stays reachable by keyboard as a scroll container
  even before JavaScript runs — a scrollable region that cannot be focused
  cannot be scrolled by keyboard at all.

**No-script fallback.** Without JavaScript, every panel is visible, labelled by
its heading (`aria-labelledby`) and described by its note (`role="group"` on
each panel in the template markup). This is three labelled, described listings,
nothing hidden — the safe degraded state the script only ever narrows from.

**Normative:** any style that assumes the script has run must be gated on the
`is-enhanced` class, which `initGroup` adds to the `[data-config-keys]`
container only after `applyMode` has rearranged the DOM. The narrow tab strip
is the case in point. It lays the key groups out abreast, which is right only
once the script has moved each note out of its group and above the panel;
ungated, it applied on viewport width alone and squeezed three untouched groups
— heading plus a full sentence of prose each — into one strip, wrecking the
very fallback described above. A media query alone cannot know whether the DOM
it is styling has been enhanced; the class is what tells it.

**Two modes and the breakpoint.** `config-keys.js` watches
`window.matchMedia("(min-width: 768px)")` and switches behaviour on change:

- **Wide** (≥768px): every panel stays visible, matching the no-script
  layout. Labels are plain `<span>` elements — inert text, not controls —
  because there is nothing to reveal and nothing to operate: pointing at either
  half of a key/panel pair (`pointerenter`/`pointerleave`) marks both with a
  preview class, and that is the only interaction. `applyWide` restores
  `role="group"` on each panel and removes the `aria-describedby` the narrow
  mode adds.
- **Narrow** (<768px): there is no room for every listing, so only the
  selected panel is shown (`hidden` toggled on the rest) and each label becomes
  a `<button>` in a `role="tablist"`, with full APG tab semantics — arrow keys
  and Home/End move selection (`nextTabIndex`), `aria-selected` and roving
  `tabindex` track the active tab, and `applyNarrow` sets `role="tabpanel"` on
  the panel and moves the group's note above the panel, associating it via
  `aria-describedby`.

The labels really are `<span>`s in one mode and `<button>`s in the other, and
the ARIA genuinely differs between modes, rather than a fixed `role="tab"`
markup that is merely styled differently: a control that does nothing is worse
than no control, and a tab whose panel is always visible is a lie to a screen
reader, so neither is declared unless the layout has actually made it true.
`applyMode` runs on load and on every breakpoint crossing (`change` event on the
`MediaQueryList`, with the legacy `addListener` fallback `mobile-nav.js` also
uses), swapping the DOM node, role, and attributes each time.

**Building a second component the same way.** Follow the same shape: a
container with a stable `data-*` hook, sub-elements addressed by their own
`data-*` attributes rather than classes (so styling changes never break the
selector), a no-script markup state that is fully usable on its own, an
`is-enhanced`-style class gating any CSS that depends on the script having
rearranged that markup, a pure decision function factored out for anything with
branching logic worth testing directly, `module.exports` guarded for Bun, and a
`matchMedia` listener — with the pre-`addEventListener` fallback — for any
behaviour that genuinely differs by viewport width rather than merely being
restyled by it.

### 6.5. rstest-bdd telemetry and storybook contract

rstest-bdd's copy buttons and storybook report through the same optional hook
model as Episodic search and Weaver chrome. A production host may set
`window.df12RstestBddTelemetrySink` to a function before
`src/static/rstest-bdd/assets/js/telemetry.ts` runs, which happens immediately,
at the end of `<body>`, with no `defer` and no `DOMContentLoaded` gate, so the
deferred `copy-code.ts` and `storybook.ts` find the API already in place when
they run. Without a sink, `telemetry.ts` is a no-op and nothing is collected. A
sink that throws is caught and ignored, because observability must not be able
to break the copy button or the storybook it was watching.

The API it installs at `globalThis.df12RstestBddTelemetry` is
`emit(operation, outcome, reason?)` plus the four frozen vocabularies `emit`
checks its arguments against. Every event has the fixed shape
`{component, operation, outcome, reason?}`; `component` is derived from
`operation` rather than passed, so it cannot disagree with it. The whole of
what may leave the page is declared at the top of `telemetry.ts`:

| Field       | Values                                                         |
| ----------- | -------------------------------------------------------------- |
| `component` | `rstest-bdd-copy-button`, `rstest-bdd-storybook`               |
| `operation` | `clipboard`, `storybook`                                       |
| `outcome`   | `copied`, `failed`, `initialized`, `navigated`                 |
| `reason`    | `unavailable`, `rejected`, `tab`, `previous`, `next`, `scroll` |

_Table 9: every field an rstest-bdd telemetry event may carry._

An `operation`, `outcome`, or `reason` outside those lists is dropped rather
than emitted. `copy-code.ts` emits a `clipboard` `copied` on a successful
write, and a `clipboard` `failed` with `unavailable` when no clipboard API is
present or `rejected` when a write is refused — never the copied text.
`storybook.ts` emits a `storybook` `initialized` once, when it wires the page,
and a `storybook` `navigated` each time the chapter in view changes, with the
reason `tab`, `previous`, or `next` when the reader chose it and `scroll` when
a scroll frame changed it — only on an actual change, and never which chapter.
See section 5.9 for what each script does; this section covers only the
telemetry seam.

`templates/rstest-bdd/_layout.jinja` loads `telemetry.js` with a plain
`<script>` and no `defer`, before the deferred `copy-code.js`, so the API is
already installed when that script's click handlers run; `storybook.js` is
deferred on the home page in the same order.

**The `data-rb-*` contract.** `copy-code.ts` reads `data-rb-copy` (the value
`console` strips leading `$` prompts before the text is copied),
`data-rb-copy-slot` (where the button is appended), and `data-rb-copy-label`
(an optional accessible-name suffix). `storybook.ts` reads `data-rb-storybook`
(the scrolling strip), `data-rb-chapter` (one per chapter),
`data-rb-chapter-tab` (the fragment-link tabs), `data-rb-story-paging` (the
previous/next container, hidden in the markup until the script wires it),
`data-rb-story-prev`, `data-rb-story-next`, and `data-rb-story-count` (the
"Chapter NN of NN" counter).

`tests/js/rstest-bdd-telemetry.test.mjs` is the enforcement for the seam
itself: it tries to get page data, copied text, and identifiers into an event
rather than only checking the happy path.
`tests/js/rstest-bdd-copy-code.test.mjs` and
`tests/js/rstest-bdd-storybook.test.mjs` cover what each script does with it,
the latter including a model-based property test that runs every generated
trace over `tab`, `previous`, `next`, and `scroll` transitions and checks the
reported navigations against the model's own chapter-in-view state.

## 7. Styling and the cascade

Every sub-site now compiles Tailwind v4 ahead of time; see the
[Tailwind v4 guide](tailwind-v4-guide.md) for that path. Netsuke was the last
to move: until the migration recorded in
`docs/execplans/netsuke-daisy-migration.md` it loaded the
[Tailwind Play CDN](https://tailwindcss.com) script at runtime and extended the
default theme through a `tailwind-config.js`. It now has an entrypoint,
`src/styles/netsuke.css`, that declares the `netsuke` daisyUI theme and imports
the handwritten partial `src/styles/netsuke/himotoshi.css` into
`@layer components`, with element defaults in
`src/styles/netsuke/site-base.css` beside the preflight. Stilyagi's only
remaining hand-crafted stylesheet is the generated Pygments block at
`src/static/stilyagi/assets/styles/syntax.css`, and even that is `@import`ed
into `src/styles/stilyagi.css` rather than linked on its own; Netsuke's
generated block lives inside `himotoshi.css` itself.

Netsuke's `src/styles/netsuke/fonts.css` loads its fonts from
`src/static/netsuke/assets/fonts/`. The main layout and standalone icon
reference both use these faces so browser captures render with the same fonts
regardless of Google Fonts availability. Keep each font and its licence
together when updating the assets.

- Fraunces uses `fraunces-latin-full-normal.woff2` and `Fraunces-OFL.txt` from
  rstest-bdd.
- Source Sans 3 uses `source-sans-3-latin-wght-normal.woff2` and
  `SourceSans3-OFL.txt` from Cuprum.
- JetBrains Mono uses `JetBrainsMono-VariableFont_wght.woff2` and
  `JetBrainsMono-OFL.txt` from Stilyagi.

The layering is the point. The compiled build puts utilities in
`@layer utilities` and a sub-site's own rules in `@layer components`, where
they lose to a utility by construction rather than by source order. The
inversion is the trap: a handwritten stylesheet that is _left_ unlayered under
the compiled build stops losing those arguments and starts winning them,
silently. See `src/styles/weaver.css` for the arrangement and the two migration
ExecPlans for what the change turned up.

What the Play CDN did, for the record: it scanned the rendered document for
utility classes and injected the utilities it found into a `<style>` element
appended to `<head>`, after the handwritten stylesheet's `<link>`. That
injected block was unlayered, so a handwritten rule of _equal_ specificity lost
the tie on source order, and the idiom used to win instead was to double the
selector — `.hm-hero.hm-hero` — raising its specificity above a single utility
class. Under the compiled build the doubling does nothing, since a utility wins
whatever the specificity, and `tests/test_netsuke_conventions.py` refuses it.
The right move is the one the migration made wherever a component rule had been
beating a utility that way: take the utility out of the markup and state the
value in the component, so the component's own states can override it.

The one sanctioned exception is a full-bleed block below the tablet breakpoint,
where a code panel that carries a border, a padding, and a rounded corner in
the column has to run edge to edge on a phone. Layer order cannot express that,
so those declarations carry `!important`, with a comment saying so; Weaver's
`figures.css` and Netsuke's `himotoshi.css` each have one such block and the
convention test confines the flag to it.

### 7.1. Verifying a styling change against Weaver

`scripts/weaver_snapshot.py` is the command surface; the work sits in fourteen
siblings beside it, none over 400 lines, named for what they do: `_paths` (the
published tree, the page list, and each page's filename stem), `_locking`
(advisory locks and lock-file hygiene), `_output` (staging and failure-atomic
publication), `_ownership` (proving whose server answered), `_serving` (ports,
the server, and its lifecycle), `_tools` (driving agent-browser, and the walker
it evaluates in the settled page), `_colour` (one colour written one way),
`_normalize` (reducing a captured tree to what a reader could see), `_folds`
(the transition, radius, incidental-text and sibling-margin folds that make
v4's notation read as v3's), `_transform` (composing v4's individual transform
properties into v3's matrix), `_document` (reading a snapshot from disk and
rendering its normalized tree), `_types` (the JSON, style, and walker-node
shapes the modules pass between them), `_clock` (the passage of time, as
something a caller can supply), and `_process` (starting, polling, and stopping
the server child). They are plain modules rather than a package, so a script
run by path finds them on `sys.path` and the invocation below is unchanged.

Every outward dependency the harness has — the clock, the readiness probe, the
process launcher, the marker fetch, the file mover, the port allocator — is a
parameter with a production default, bound at the function that needs it. A
caller that does not care never sees the parameter; a test supplies a stand-in
and so exercises retry pacing, timeout escalation, and failure paths without a
real sleep, socket, or child process.

`_clock` names that pattern for time specifically: a `Clock` protocol with
`monotonic` and `sleep`, and `SYSTEM_CLOCK`, the real one, which is what
production always uses. The lock's timeout and the server's readiness poll are
both loops over a clock rather than over `time` directly, so a test can check
how many attempts are made and how long is waited between them without sitting
through it.

`_process` is the half of serving that is about the child rather than the port:
the `Probe` and `Launcher` types, with `_probe_url` and `_launch` as their
production defaults, a readiness poll (`_await_server`) that tries fifty times
at 0.2 seconds apart — roughly ten seconds — before giving up, and a shutdown
(`_stop`) that asks the process to terminate and, if it has not gone within a
ten-second wait, kills it and waits up to ten seconds more. Both loopback
requests it makes — the readiness probe and, via `_ownership`, the marker fetch
— go through an opener that refuses HTTP redirects (`_RefuseRedirects`, built
into `_NO_REDIRECTS`): every request here is to the server this run just
started, so a redirect is not a route to follow but proof that whatever
answered is not that server, and the run should fail rather than trust content
from wherever the redirect points.

The `Launcher` type returns a `ServerProcess`, and `_start_server` (in
`scripts/weaver_snapshot_serving.py`) hands one back to its caller. The
protocol names the union of what serving consumes from the child: `poll` (from
`_Pollable`) and `terminate`, `kill`, and `wait` (from `_Stoppable`).

The startup lock in `scripts/weaver_snapshot_serving.py`'s `_start_server`
covers exactly the probe, the spawn, and the wait for readiness; it is released
before the ownership check that confirms the server answering is this run's,
which stops the server and fails the run if that confirmation does not come
back.

`scripts/weaver_snapshot.py` exists because a cascade change on a compiled
Tailwind sheet is easy to get subtly wrong: nothing errors, a selector simply
stops matching what it used to, and the only symptom is an element that has
quietly moved, resized, or changed colour somewhere the change was not meant to
reach. The harness answers that by recording every Weaver page's computed
styles before and after a change and diffing the two, rather than relying on a
reviewer noticing a drift by eye.

Three things about how it runs are worth knowing before reading its output.

The server binds loopback only. `http-server` defaults its address to
`0.0.0.0`, which would offer the published tree to every host that can reach
the machine for as long as a capture runs; `_server_argv` passes `-a 127.0.0.1`
instead.

The port defaults to `0`, meaning the kernel picks a free one, so two runs in
two worktrees do not contend. Pass `--port` only to reach the served tree from
a browser by hand. Where a port is named explicitly, a lock keyed on it
serializes the probe-and-spawn window, and the run proves the server answering
is its own by fetching back a marker file it placed under `public/` — once when
the server comes up and again when the capture finishes.

Output is published rather than written in place. A capture goes to a private
staging directory and is moved into the destination only once every page has
succeeded, under a lock keyed on that destination; `diff` takes the same lock
while reading. So a run that fails partway leaves the previous results
untouched, two runs writing one directory do not interleave, and a diff never
observes a directory halfway through being replaced. Publication clears only
the extension being written, so a `capture` and a `shots` run can share a
directory.

An ordinary publication failure rolls the destination back to the previous
run's results, removes the staging directory, and exits naming the destination.
If the rollback itself fails or is interrupted — a second Ctrl-C landing
between two restores, say — the destination may be left holding neither run's
results in full; the run then raises the documented inconsistent-destination
error, keeps the staging directory, and says so. That directory's `replaced/`
subdirectory holds the only surviving copy of the previous run's files, so it
must not be deleted by hand without recovering them first.

It is a cyclopts app with three subcommands, invoked bare — there is no
Makefile target and no console-script entry point:

```bash
uv run python scripts/weaver_snapshot.py capture <out-dir>
uv run python scripts/weaver_snapshot.py capture --site netsuke --width 360 --height 800 <out-dir>
uv run python scripts/weaver_snapshot.py shots <out-dir>
uv run python scripts/weaver_snapshot.py diff <before> <after>
```

`capture` serves `public/` and records every published page's computed styles
as JSON. It drives `agent-browser`: sets the viewport, measures the user-agent
defaults once on a blank page with `scripts/weaver_snapshot_defaults.js`, then
for each page opens it, waits for the network to go idle and then for Iconify
to report every icon arrived or missing, and evaluates
`scripts/weaver_snapshot_walker.js` — a copy of css-view's walker that takes
those defaults as a parameter and appends nothing to the page it reads — in the
settled page. The wait is what makes a capture repeatable on a page that draws
its icons after load; a capture taken a moment too early records a different
layout, not a different style. `--site` names the sub-site (the default is
Weaver, which the harness was written for) and `--width`/`--height` the
viewport, since a stylesheet's media queries only show at the widths they apply
to. `shots` screenshots each page at 360, 768, and 1440 CSS pixels, for the
cases a style diff cannot catch on its own — a wrong icon glyph, a texture that
failed to load. `diff` normalizes both snapshot trees and prints a unified diff
per page, exiting non-zero when any page differs; that exit status is what
makes it usable as a gate rather than merely informative.

The typical loop is to capture a baseline before touching anything, make the
change, capture again, and diff the two directories. An empty diff confirms the
change moved nothing it was not meant to; a non-empty one should be read entry
by entry, since every difference ought to trace back to something the change
deliberately did.

### 7.2. Property-based tests for the snapshot normalizer

`tests/test_weaver_snapshot_properties.py` complements the example-based
`tests/test_weaver_snapshot_*.py` suites with
[Hypothesis](https://hypothesis.readthedocs.io/) (`hypothesis` is a `dev`
dependency-group entry in `pyproject.toml`). Rather than asserting what the
normalizer in `scripts/weaver_snapshot_normalize.py` does to worked-example
inputs, it asserts invariants that must hold for every input Hypothesis can
generate — colour notations, style-diff shapes, and walker trees nobody thought
to write by hand.

Four families of property are checked:

- **Idempotence.** Normalizing an already-normalized colour, shadow, or
  walker tree changes nothing, since a snapshot is only ever compared against
  another snapshot.
- **Structure preservation.** Normalizing a walker tree never adds, drops,
  or reorders a node; only the incidental values within it change.
- **Totality of removal.** Every `--tw-*` custom property is stripped from a
  style diff, and no transparent shadow layer survives normalization, whatever
  else the value contains.
- **Injectivity of the slug.** No two distinct page paths produce the same
  snapshot filename stem, since one capture would otherwise overwrite another
  and the diff would compare a page against itself. The generated alphabet
  includes `_`, which is what makes the property able to reach the collision at
  all: the stem uses `__` as its separator.

Every test shares a module-level `SETTINGS` object, applied via `@SETTINGS`
beside each `@given`. It pins `max_examples=200` and sets `deadline=None`, and
it suppresses Hypothesis's `too_slow` and `data_too_large` health checks. This
suite runs inside the commit gate (`make test`), where a health check flagging
one slow-but-valid example, or an unpinned example count happening to pick a
different case on a different run, would fail the gate on a finding rather than
a genuine defect.

Run just this file:

```bash
uv run pytest tests/test_weaver_snapshot_properties.py -v
```

### 7.3. Browser-driven checks against the served pages

`tests/test_weaver_browser.py` and `tests/test_weaver_browser_interaction.py`
are the two Weaver suites that watch a real Chromium rather than reading text.
The former checks what every published page looks like once it has loaded; the
latter checks what happens when something acts on one — a copy-button click, a
resize past the mobile breakpoint, the drawer opening, the `capture` command
run end to end. The build tests read the delivered markup and the compiled
stylesheet as strings, and the snapshot tests exercise the harness that drives
a browser without ever starting one; these two suites serve `public/` and drive
`agent-browser` over it, so they can observe served responses, composited
colours, and the laid-out result rather than the markup that describes them —
whether a declared stylesheet actually 404s, what a translucent panel's colour
composites to once the cascade has had its say, and whether the sidebar
genuinely gives way to the drawer at a narrow viewport.

Both carry the `playwright` marker, so `uv run pytest -m "not playwright"`
deselects them while iterating on something else. Both also degrade to a skip
rather than a failure when a dependency is absent: `agent-browser` not on
`PATH`, `node_modules/.bin/http-server` missing (run `bun install`), or `uv` or
`bun` themselves not on `PATH`.

`built_site`, `served`, and `drive` are session-scoped fixtures in
`tests/conftest.py`, shared with the build suites and between the two browser
suites, so `bun run build` runs once for all of them rather than once per
module. The page list, the viewports, the axe waivers, and the helpers that
read state back out of the browser — the request log, axe's report, the result
of an evaluated expression — live in `tests/support/weaver_browser.py`, so both
suites drive the browser the same way over the same matrix.

**The matrix.** The page list is derived from `config/pages.yaml` — the same
file the generator itself reads — rather than hard-coded or drawn from the
published tree, so all seventeen published pages are covered, and a page added
to the config is covered automatically, without anyone remembering to add it
here. The config has to be read this way because parametrization happens at
collection, before the session-scoped `built_site` fixture has built anything;
a companion test,
`test_the_published_tree_holds_exactly_the_pages_checked_here`, asserts that
the config and the published tree agree, so a config that has drifted from the
build fails loudly rather than leaving a page silently unchecked. Most tests
run at two viewports: 360×800, the narrowest width the design targets and the
one that puts the sidebar off-canvas behind a toggle, and 1440×900, the width
the layout was drawn against. The two layouts share almost no chrome, so both
have to be checked.

**What `test_weaver_browser.py` asserts, per page:**

- `test_a_weaver_page_is_self_contained` — every request the page makes comes
  from the local origin and none fails, and the page actually fetched a
  stylesheet, a font, and a script, so the first half of that check cannot pass
  vacuously on a page that fetched nothing.
- `test_a_weaver_page_meets_wcag_aa` — axe reports no unwaived violation
  against WCAG 2.0 A and AA.
- `test_a_weaver_page_renders_its_chrome` — the current-link and icon
  contracts described below.
- `test_a_weaver_page_fits_a_phone` — at 360px the drawer toggle is present,
  the sidebar does not lay out, and the document's scroll width does not exceed
  the viewport.
- `test_a_weaver_page_lays_out_its_sidebar_on_a_desktop` — the sidebar lays
  out at 1440px, the wide layout's half of the same swap.

Two further tests in this file are not parametrized per page:

- `test_the_recorded_contrast_exceptions_are_still_real` — the two waived
  `safety/` labels still fail exactly as recorded (see below).
- `test_the_published_tree_holds_exactly_the_pages_checked_here` — the
  companion test named above: the published tree and `config/pages.yaml` name
  exactly the same pages.

**The current-link contract.** At most one sidebar link may carry
`aria-current="page"`, and where one does, it has to point at somewhere the
page actually is. Three shapes are legitimate: the page's own href; an ancestor
of it, since the three command sub-pages highlight the Commands section they
belong to; and a fragment, since the design-language page reuses the nav
classes for its own in-page anchors. A page the sidebar does not list — the
three legal pages — has no current link at all, which is also correct: the
chrome macro returns an empty string for them rather than guessing.

**The icon check.** Every rendered `<svg>` must have a body, and no page may
contain the literal text `UNKNOWN ICON`. The count of icons on a page is only
asserted to be non-zero outside `SHARED_CONTENT`, since the three legal pages
carry the sub-site's chrome but no illustration of their own.

**The `ACCEPTED` waiver.** `pages/safety.jinja`'s Operational Guidance panel
carries two status-token labels whose measured contrast is a recorded,
outstanding defect rather than something this suite is meant to catch fresh
each run (see the Decision Log in `docs/execplans/weaver-daisy-migration.md`).
`ACCEPTED` waives exactly those two: it is keyed by page, axe rule, and the CSS
class carried on the failing node, so it excuses the `text-status-ok` and
`text-status-error` labels on `safety/` and nothing else — a contrast failure
anywhere else on the same page still fails the suite.
`test_the_recorded_contrast_exceptions_are_still_real` asserts the two waived
labels still fire; if a future palette change makes them pass, that test fails
instead, so the waiver cannot quietly outlive the defect it was recorded
against.

**What `test_weaver_browser_interaction.py` asserts:**

- `test_a_copy_control_hands_the_clipboard_what_it_shows` — the home page's
  install-command button, and the install page's unlabelled buttons, hand a
  stubbed `navigator.clipboard` exactly the text each sits beside.
- `test_a_long_code_line_scrolls_its_panel_and_not_the_page` — on `docs/`,
  `commands/act/`, and `sempai/`, a three-hundred-character line injected into
  a code panel either wraps or scrolls that panel, and never widens the
  document itself.
- `test_the_capture_command_writes_one_snapshot_per_page` — runs
  `scripts/weaver_snapshot.py capture` end to end and checks it writes one
  non-empty snapshot per published page.
- `test_the_drawer_opens_on_a_published_page` — on `privacy-policy/` and the
  home page, opening the drawer sets its ARIA state, shows the backdrop, moves
  focus inside it, and locks the body's vertical scroll without touching the
  horizontal.
- `test_a_copy_control_reports_its_outcome_and_not_its_contents` — the copy
  telemetry event carries only the fixed `component`/`operation`/`outcome`
  schema, never the copied text or anything identifying the page.

Run either file on its own:

```bash
uv run pytest tests/test_weaver_browser.py -v
uv run pytest tests/test_weaver_browser_interaction.py -v
```

`tests/test_netsuke_browser.py` is Netsuke's counterpart, on the same
`built_site`, `served`, and `drive` fixtures and the same `playwright` marker
and skips, with its page list and layout probe in
`tests/support/netsuke_browser.py`. It checks, for every configured Netsuke
page, that the drawer toggle is the navigation at 360px and the link list is at
1280px, and that the document fits the viewport. The 360px width check applies
to every configured page. At 320px, `tests/test_netsuke_browser_regressions.py`
checks that the design tokens table is a labelled region a reader can reach by
Tab and scroll with the arrow keys without moving the document sideways. It
also checks two pages with long labels at that width, and verifies that both
page layouts load their fonts from the site. The suite checks that the
published tree holds exactly the configured pages; that the vendored walker,
run over a controlled document, reports inherited-versus-default handling, the
always-reported margins, element metadata, the text clip, and the node budget;
that seven representative components on the manifest-reference page render the
paint and box edges pinned in `tests/__snapshots__/test_netsuke_browser.ambr`
at a phone width and a desktop one, with the base-layer pins and the
phone-width full-bleed asserted directly; that `capture --site netsuke` run
through its command line at 1280×720 and at 360×800 writes one snapshot per
page, and that every page so captured renders as
`tests/support/netsuke_baseline.json` records — a SHA-256 of each page's
normalized computed-style tree, the same normalization `diff` compares with, at
each width, with the build date the forthcoming pages stamp into a heading
redacted first; and that `shots --site netsuke` runs end to end. A page that
renders differently fails the baseline test by name; capture the last good
commit and this one and `diff` them to see what moved, and once the change is
meant, rerun the test with `NETSUKE_BASELINE_UPDATE=1` to rewrite the record in
the same commit. Run the suite alone with:

```bash
uv run pytest tests/test_netsuke_browser.py -v
```

Expect it to take around fifteen minutes including the build: the three
command-line runs each visit all 32 pages, `shots` at three widths.

Together they cover every published page at two viewports for the
self-containment, accessibility, chrome, and layout checks, plus the smaller,
non-parametrized batteries described above — 121 cases in the page-level suite
and 9 in the interaction one. Expect the pair to take between three and four
minutes including the build, most of it in the page-level suite, since axe runs
once per page per viewport.

### 7.4. Mobile overflow below the tablet breakpoint

`src/styles/weaver/site-base.css` carries a `@media (max-width: 767px)` block
that lets certain content break mid-token, and headings hyphenate, rather than
let the document scroll sideways. Below the breakpoint, `pre`, `code`, `th`,
`td`, and `.font-mono` get `overflow-wrap: anywhere`; `h1`–`h4` get
`overflow-wrap: break-word` together with `hyphens: auto`.

It exists because four pages laid the document out wider than the 360px viewport
`tests/test_weaver_browser.py` checks against. Their measured widths were
`sempai` at 826px, `jacquard` at 416px, `install` at 370px, and `docs` at
376px. There were two causes, both of them content that cannot break at a
space. A command line, a TOML key, or a table cell holding a path sets a
minimum width its column cannot meet. A display heading has the same problem
for a different reason: "Documentation" at `text-5xl` is 344px on its own,
against a 296px column.

The rule is deliberately scoped below the tablet breakpoint, so the wide layout
— where nothing overflows and a mid-token break would be gratuitous — is
untouched.

### 7.5. Validating rendered pages in a browser

The commit gates render real Netsuke templates through `ContentPageGenerator`
and `SubSiteHomePageBuilder`, but they do not build and inspect the complete
published site in a real browser, so a change to a template, a stylesheet, or
`config/pages.yaml` is checked in a real browser before it is committed. The
normative procedure is
[Validating rendered pages](../AGENTS.md#validating-rendered-pages) in
`AGENTS.md`; this section explains the tools it relies on and why each step is
there.

Two command-line tools do the work, and neither needs a display.
`agent-browser` drives a headless Chromium: it opens a page, waits for
`networkidle`, takes a full-page screenshot, lists the accessibility tree with
element refs, resizes the viewport with `agent-browser set viewport <w> <h>`,
and evaluates JavaScript against the page. `css-view` captures every element's
computed styles and bounding box as JSON, which `jq` can then query or `diff`
can compare. Both have a skill under the agent's skills directory that carries
the current command reference; load it rather than working from memory. For a
whole sub-site the snapshot harness in section 7.1 does the capture instead: it
drives `agent-browser`, waits for the page to settle, and evaluates a vendored
copy of css-view's walker, so `css-view` itself is the ad hoc tool for one page
and the origin of the walker, not the harness's capture path.

The dev server is the target. `bun run dev` watches `src/`, `df12_pages/`,
`config/`, `scripts/`, and `pyproject.toml` and rebuilds on change;
`bun run serve` builds once. Both honour `DF12_PORT`, so several worktrees can
be served at once. Confirm the server answers with `curl` before driving it,
and stop it afterwards.

Four checks follow, and the second is mandatory for every changed page rather
than a spot check:

1. **Read the screenshot.** A rendering that passes every gate can still be
   wrong on the page, and the screenshot is the only check that sees it.
2. **Audit every supported viewport for horizontal overflow.** The site
   supports widths from 320px upwards and the Tailwind breakpoints move the
   layout at 640, 768, 1024, and 1280px, so each changed page is checked at
   1440, 1280, 1024, 768, 390, and 320px. At each width,
   `document.documentElement.scrollWidth` must not exceed
   `document.documentElement.clientWidth`; `clientWidth` is used rather than
   `window.innerWidth` because it excludes the vertical scrollbar. The usual
   cause of a failure is a code block or table inside a grid or flex column:
   the fix is `overflow-x-auto` on the wide content and `min-w-0` on the
   column, never a clip on the page. Section 7.4 records how the same failure
   was found and fixed on Weaver.
3. **Inspect computed styles when a screenshot cannot settle the question.**
   `css-view` shows the value a utility resolved to, whether a theme token
   propagated, and whether an element that should be hidden has a zero-height
   box.
4. **Diff before and after for output-neutral changes.** A refactor that is
   meant to change nothing visible — moving utilities into a component class,
   extracting a macro, reorganizing a stylesheet, upgrading a dependency — is
   proven by capturing computed-style snapshots before and after at the same
   viewport — `css-view` for one page,
   `scripts/weaver_snapshot.py capture --site <site> <out-dir>` for a sub-site
   — and diffing each node's tag, computed styles, and bounding box. Class
   attributes are left out of the projection on purpose, since renaming classes
   is usually the point. An empty diff is the evidence; a non-empty diff is
   either a bug or a change the commit message must describe.

Finish with the accessibility audit in section 8.

## 8. Accessibility checks

Colour choices must meet WCAG 2.2 AA — 4.5:1 for body text, 3:1 for large text
and non-text elements such as icons and borders — per
[Accessibility](../AGENTS.md#accessibility) in `AGENTS.md`. Spot-check affected
pages with an accessibility (a11y) audit tool at both a narrow and a wide
viewport after any change to colour or markup structure, since a pairing that
passes at one breakpoint's layout is not guaranteed to pass at another's.

A colour pairing that fails is not automatically a regression introduced by the
change under review: this repository's execution plans record contrast risks
that were caught and fixed before shipping — for example
`--netsuke-indigo-light` directly on the charcoal background, roughly 2.1:1 and
well below the 4.5:1 floor, which is why the Netsuke syntax-highlighting
palette instead uses the dedicated, separately validated `--netsuke-syntax-*`
variables (see the
[Netsuke update execution plan](execplans/netsuke-update.md)). No outstanding,
unaddressed colour-contrast finding is recorded in this repository's
documentation at the time of writing; this guide could not verify a specific
list of known pre-existing findings from an accessibility (a11y) tooling
report, and none is checked into the repository. Before treating a new audit
finding as a regression, check the change under review actually altered the
colour or markup in question, since an audit run against a wider page surface
than the change touched can surface pairings the change did not introduce.

The Weaver and Netsuke sub-sites' pages are additionally checked with axe over
WCAG 2.0 A and AA by the browser suite, at both viewports; see §7.3,
"Browser-driven checks against the served pages". Weaver carries a short list
of recorded waivers; Netsuke carries none, so any finding there is a failure.

### 8.1. Type roles on the Netsuke palette

A hue that fills something and a hue that sets type in it cannot be the same
value. Amber at `#c48b2c` fills a chip and draws an icon perfectly well, and
measures 2.96:1 as 12px type on white. So the Netsuke entrypoint splits the
two: the daisyUI slot stays the fill, and type in that hue reads from a matching
`--color-*-text` role — `--color-primary-text`, `--color-success-text`,
`--color-warning-text`, `--color-accent-text` — with `--color-charcoal-light`
serving the muted role beside them.

Each role is re-pointed to a light cut on the charcoal grounds by a block in
`src/styles/netsuke/site-base.css`, because no single value clears 4.5:1 on
both paper and charcoal. Custom properties inherit, so setting the token on the
ground is enough and a call site needs no dark-surface variant of its own;
Stilyagi splits `--color-press-red` from `--color-accent-text` for the same
reason. The light cuts are the tints the Himotoshi Pygments style already sets
code in, so a label and the code beside it agree.

The practical rule when writing markup: `text-warning` on an icon,
`text-warning-text` on words. Reach for the plain slot only where the colour is
a fill, a border, or a glyph.

### 8.2. Scrolling regions need a tab stop

A region that scrolls horizontally has to be reachable from the keyboard, or
its content is unreadable without a pointer; axe reports it as
`scrollable-region-focusable`. Which element scrolls is a stylesheet decision,
so the answer differs by sub-site:

- Episodic and Stilyagi wrap each code block in a `.code-scroll` region that
  carries the scroll, the `tabindex`, and an accessible name. Their inner
  syntax wrapper is sized to its content and never scrolls.
- Netsuke has no such wrapper: `.hm-syntax` scrolls itself, so
  `df12_pages/jinja_highlight.py` emits it with `tabindex="0"`. The wrapper
  classes that take the attribute are listed in `SCROLLING_CSS_CLASSES` there,
  and `.hm-syntax:focus-visible` in `himotoshi.css` draws the ring.

A handwritten `overflow-x-auto` wrapper — a wide table, a `pre` that is not run
through the highlight filter — carries `tabindex="0"` in the markup. Whether
one scrolls depends on the viewport, so check at 360px as well as at desktop
width; several Netsuke tables scroll only at the narrow end.

### 8.3. Inline links carry an underline

A link inside running text may not be told apart from the words around it by
colour alone unless the two colours differ by 3:1; indigo against the body's
charcoal-mid manages 1.4:1, and axe reports the pattern as
`link-in-text-block`. So Netsuke's inline links are underlined, through the
`.hm-link` component class in `himotoshi.css` rather than a repeated utility
string — the underline is the cue, and hovering strengthens it rather than
adding it.

`.hm-link` is a component class with no macro, and deliberately so: what
repeats is the class list on an ordinary `<a>`, not a shape, so there is
nothing for a macro to hold. §5 sets out when the pair is warranted.

The rule only reaches links inside a text block, so sidebar entries, cards, and
the footer columns keep the colour-only treatment.

### 8.4. Focus indicators

An audit tool will not catch a missing or invisible focus ring: it inspects the
resting page, and a ring only exists while a control is focused by keyboard.
Two things have removed one on this site, and neither showed up in an axe run.

A control's colour tokens follow the ground its _contents_ sit on; a focus ring
follows the ground it is _painted_ on, and the two are not the same surface.
Stilyagi's ring sits at a positive `outline-offset`, so it is painted on the
page around a control rather than on the control's own fill: an ink-filled chip
on a paper bar still needs the ink ring, because that is what its ring lands
on. Only a ring drawn at a negative offset, over the control's own dark ground,
takes the paper colour — which is why the three scrollers that do so declare it
beside the offset rather than inheriting it from the dark-surface block.

`tests/test_stilyagi_focus.py` holds that rule as a test: any rule granting a
paper ring must also draw it inside its control. It runs without a browser. The
same module carries a Playwright check that measures the ring on the active
RsDoc filter chip — the sharp case, an ink fill on a paper bar, above the
1280px breakpoint where the chip row is the control. Playwright is not a
dependency here, so that check skips unless it is installed:

```bash
bun add -d playwright
bun x playwright install chromium
uv run pytest tests/test_stilyagi_focus.py -v
```

## 9. Template rendering and document publication

The page builders share one MiniJinja environment, defined in
`df12_pages/templating.py`, and the documentation builders separate rendering
from writing so independent bundles can render concurrently without changing
what is published where. The engine and runtime choice are recorded in
[ADR 0001](adrs/adr-0001-minijinja-and-free-threaded-cpython.md).

### 9.1. The shared template environment

`template_environment(directory, variables=..., escape_by_suffix=...)` returns
a MiniJinja `Environment` that loads named templates, imports and includes from
`directory` with `load_from_path`. Templates load on first use rather than
eagerly. The environment sets `trim_blocks` and `lstrip_blocks`, registers the
`highlight`, `forceescape` and `index` filters, and installs a finalizer that
keeps URL-valued macros comparable to raw `href` values when HTML escaping is
on.

Escaping is decided per template name, not globally:

- `escape_by_suffix=True` escapes only `.html` and `.xml` templates. The
  document builder (`PageContentGenerator`) and the docs-index builder use
  this, because they also load fragments whose suffix should not trigger
  escaping.
- `escape_by_suffix=False` escapes every template, including `.jinja`, which is
  what the sub-site content, homepage, shared-content and chrome builders want.

`variables` populates the environment globals, so imported macros see the same
site-wide values as the page template that imports them; this is how a
sub-site's `template_vars` reach both. `render_template(name, **context)`
renders one named template from that environment and is the only entry point
the builders use. MiniJinja exposes no way to load a template without rendering
it, so the document builder registers its whole template directory with
`add_template` before its first render; that is what keeps a lazy `{% from %}`
import from reaching back to the filesystem mid-render.

### 9.2. Reproducible build timestamps

`build_timestamp()` returns the UTC instant a page was rendered. When
`SOURCE_DATE_EPOCH` is set to an integer number of Unix seconds, it returns
that instant instead of the current time, so repeated builds of the same inputs
produce byte-identical pages. A non-integer value raises `ValueError` rather
than silently falling back to the wall clock. The browser capture fixtures set
the reference epoch (`1790899200`, 2 October 2026) so date-bearing headings
keep a stable width.

### 9.3. Fetch, prepare, render and write

A documentation bundle used to be fetched, rendered and written in one step.
`PageContentGenerator` now separates the four, so the rule that decides what a
page contains is a query over values:

- `PageContentGenerator.render()` is the command that reaches the outside
  world. It fetches the upstream Markdown through the injected `DocumentFetcher`
  (`fetch_document` unless the constructor was given another), asks GitHub for
  the latest commit date when no release date is configured, and selects the
  build timestamp. It hands the result to the two steps below.
- `PageContentGenerator.prepare_document(markdown)` does the remaining
  side-effecting work: it registers the template directory with the environment
  and compiles the document's Mermaid fences to SVG figures through
  `MermaidRenderer`. It returns a `PreparedDocument` holding the parsed
  sections, the prepared Markdown, and the template that will render them.
- `PageContentGenerator.render_document(prepared, ...)` is the query. It takes
  the prepared document, the provenance to display and the timestamp as
  parameters, builds the navigation model and renders every section into
  memory. It reads no file, consults no environment variable, starts no
  subprocess and touches no output file. `tests/test_doc_generation.py` deletes
  the template directory between preparation and rendering to show that.
- `RenderedDocument.write()` creates the output directory, writes the HTML
  sections in order, then writes the metadata JSON that points the docs index
  at the first section. It returns a `WrittenDocument` describing what it
  published, including any `OSError` that stopped the metadata.
  `publish_document()` logs that outcome, because the HTML is already published
  and a failed pointer must not fail the bundle. A bundle with no sections
  writes neither HTML nor metadata.

`PageContentGenerator.run()` remains the convenience entry point; it is
`publish_document(self.render())` for a single bundle.

#### Where a bundle is published

A main-site bundle has one path, `PageConfig.output_slug`. The functions in
`df12_pages/doc_addresses.py` derive everything else from it:

- `bundle_dir(output_root, output_slug)` is the directory the sections are
  written to.
- `section_url(output_slug, section_slug)` is
  `/<output_slug>/<section_slug>.html`, which the sidebar uses.

The slug defaults to `docs/<key>`, so an entry in `config/pages.yaml` sets it
only to publish under another name. The loader strips outer slashes and raises
`SiteConfigError` for a slug that is then empty, because that would produce a
`//section.html` link to another host. It also refuses a slug that would name
one place as a directory and another as a URL: a `.` or `..` segment, a doubled
slash, or any character other than ASCII letters, digits, `-`, `_`, `.` and `~`.
`--output-dir` replaces `output_dir`, not the slug.

The docs hub is written to `docs_index_output`, and its links to the rest of
the site are root-absolute because it is not at the site root. Shared content,
such as the legal pages, goes to `SiteConfig.output_dir`, wherever the hub is.
`tests/test_docs_addresses.py` checks the hub and the sub-sites' links into the
documentation against the built site.

#### Links within a guide

An upstream guide is one file, and its links to its own headings use the
anchors GitHub gives them. Splitting the guide puts those headings on several
pages, under anchors of the generator's own.
`df12_pages/generator/section_links.py` reconciles the two:

- `anchor_headings(markdown, output_slug)` runs before the guide is split and
  records the page and anchor that will hold each heading. It also gives
  headings below the third level their GitHub anchors, because the templates
  give them none. An anchor that the page already uses as an `id` is numbered
  instead, so an `id` added to the page templates belongs in `PAGE_IDS` too.
- `link_section(section, addresses)` runs once a section is rendered and
  replaces its links with those addresses. Working on the HTML leaves the
  renderer to decide what is code, so a sample of a link is never changed.
- `subsection_anchors(section)` names the third-level anchors. The page
  templates and `anchor_headings()` both use it, so they cannot disagree.

A link to a heading the guide does not have is left alone.
`tests/test_docs_addresses.py` checks the rewritten links against the built
site.

#### Fetching a document

`df12_pages/generator/document_fetch.py` owns the network call.
`resolve_document_source(page, override=None)` turns a `PageConfig` into a
`DocumentSource`: the configured `source_url` and branch, plus the release tag
and a raw URL pinned to that tag when the page names a repository and a latest
release. An explicit source override replaces the pin and yields that URL alone.
`PageContentGenerator` resolves it once in its constructor, passing the
`source_url` override it was given.

`DocumentSource.attempts()` orders the candidates: the release-pinned URL
first, the configured branch source second, and only when the two differ. The
branch attempt carries no version, so a document added after the release was
cut cannot claim to belong to it.

`fetch_document(source, *, updated_at=None, session=None)` returns a
`FetchedMarkdown` for the first candidate that answers. Only a 404 on a
non-final candidate earns the fallback; any other HTTP error, a transport
failure, or a 404 on the branch source itself is raised, so a missing document
is never published as a blank page.

The result carries the provenance that answered: `source_url` is the URL that
returned the body, `version` is the release tag or `None` for the branch, and
`ref` is the tag or branch attached to the candidate that answered. An explicit
source override attaches neither, so its `ref` and `version` are both `None`.
`updated_at` is the caller's known date when it supplied one and the first
candidate answered, which covers a release-pinned URL, a branch-only source and
an explicit override alike. It is dropped only when a release-pinned 404 falls
back to the branch: then the response's `Last-Modified` date stands in, since
neither the document nor its date may be attributed to a release that does not
contain it.

The fallback is logged at `INFO` with the release tag and the branch name
rather than either URL, which says which tree answered without putting a fetch
target in the build log.

A caller-supplied `session` is used as given and left open; when none is passed,
`fetch_document()` builds a session that retries transient failures with
backoff and closes it before returning. `DocumentFetcher`, a protocol for
`(source, *, updated_at=None) -> FetchedMarkdown`, is the seam the generator
holds: `PageContentGenerator` takes one as `fetcher`, defaulting to
`fetch_document`, so a test can supply a fetcher that never opens a socket.

#### The document date and the section model

`df12_pages/generator/commit_date.py` splits the date into a query and a
command. `resolve_doc_updated_at(page, *, commit)` is the query: it returns the
configured release date when the page has one, otherwise the timestamp of the
commit payload it is given, normalized to UTC, and `None` when it is given no
commit or the timestamp cannot be parsed. It reads only its arguments, so it
never reaches GitHub. `fetch_latest_doc_commit(page, *, client)` is the
command: it reads the latest commit touching `doc_path` on the page's branch
through the client, and returns `None` without a request when the page's
repository slug is missing or malformed. A GitHub failure is raised rather than
swallowed, so the caller distinguishes "there is no date" from "the date could
not be read".

That places the command in the fetch step. `render()` resolves the date through
`_resolve_commit_date()` only when no release or caller-supplied date is
already known; that helper builds the `github3` client at that boundary unless
one was injected, asks `fetch_latest_doc_commit()` for the commit, and catches
`github3.exceptions.GitHubException`. A failed lookup is logged as a warning
naming the page key, and the page still renders: its date then comes from the
fetch's `Last-Modified` header, or from the build timestamp when that is absent.

`prepare_numbered_steps()` and `prepare_split_panel()` in
`df12_pages/generator/section_render.py` are pure helpers, so they belong to
the render step. `render_document()` calls the first when a section's layout is
`numbered_steps` and the second when it is `split_panel`, while building the
section model; each is a pure function of its arguments and returns template
data rather than writing anything. Both forward the document's `figures`
mapping and the `link_ref` captured at preparation to every markdown conversion
they make, so a step, a panel and the section around them all point into the
same tree.

#### Two-phase markdown preparation

`HtmlContentRenderer.prepare_markdown(text, *, link_ref=None)` returns a
`PreparedMarkdown`: the document with each renderable Mermaid fence replaced by
a placeholder token, and `figures` mapping that token to the `<figure>` markup
that replaces it once the document is converted. It is the only step that may
start the Mermaid CLI, and so the only side-effecting half of markdown
rendering. `render_prepared(prepared)` converts an already-prepared document
and compiles nothing, so a caller that needs an I/O-free render runs the first
and hands its result to the second; `markdown(text)` is the one-shot form that
does both. Passed a `figures` mapping, `markdown()` goes straight to
conversion, which is how the section helpers render a slice of a prepared
document.

`prepare_markdown()` also captures a `link_ref` in the result. An explicit
argument wins; otherwise it records the ref the renderer's link extension was
configured with, if it had one. Carrying the ref with the document keeps a
retained document's relative links pointing at the tree its own fetch answered
from, even after another document's fetch has been retargeted to a different
ref. `PreparedDocument.markdown` is the value `prepare_document()` stores, and
`render_document()` reads its figures and ref from there.

#### The Mermaid CLI

`MermaidRenderer` invokes a headless Mermaid CLI to compile a fence's source to
inline SVG. The executable is resolved per invocation, in order: the value
passed to the constructor, then the `DF12_MERMAID_CLI` environment variable,
then `merman-cli`. Reading the environment lazily keeps constructing a renderer
free of ambient configuration, and a test can pin a command without exporting a
variable.

A CLI that is missing, exits non-zero or times out is reported as a warning on
standard error, and the fence is left in the markdown so it falls through to a
highlighted code block; one broken diagram does not abort a build. Results are
cached per source text for the renderer's lifetime, including a failure, so a
repeated diagram shells out once.

### 9.4. From `pages generate` to `build_sites`

`pages generate` crosses one boundary, from the command line to the build:

- `df12_pages.cli` owns the command line. `GenerateOptions` carries the
  Cyclopts flags and the `INPUT_*` variables that set them, flattened into
  `generate`'s own flags by `Parameter(name="*")`. `generate` converts the
  options with `GenerateOptions.to_request`, validates the request, loads the
  site config, reads the GitHub token from the environment, and calls
  `build_sites`.
- `df12_pages.site_build` owns the build and imports nothing from Cyclopts.
  `GenerateRequest` holds what to render, and `GenerateRequest.validate` holds
  the usage rules, raising `PagesUsageError` with the message the command
  prints. `build_sites` routes the request to one sub-site, the main site, or
  the main site and every sub-site. `BuildSettings` carries the worker count
  and the token to every site in the run, and `DocumentOverrides` carries the
  template root, the single-bundle source URL and output folder overrides, and
  the token to each bundle's generator.

`GenerateOptions` and `GenerateRequest` mirror each other field for field;
`tests/test_site_build.py` fails if they drift. Add a flag to both, with its
help text and any `INPUT_*` variable on the options and any usage rule on the
request.

### 9.5. Concurrent document workers

`df12_pages.site_build._publish_documents` renders one site's bundles through a
`ThreadPoolExecutor` when `--doc-workers` (or `INPUT_DOC_WORKERS`) is greater
than one. Each worker renders a whole bundle, and the pool is given at most one
worker-sized batch of pages at a time, so only that many rendered documents are
held in memory. `df12_pages.site_build._write_documents` builds the render
closure, logs the timing and delegates to it.

Rendering order is not publication order. The pool maps each batch in
configuration order and every `RenderedDocument` is written as it is yielded,
so a later-configured bundle always wins a path that two bundles share, even
when it finished rendering first. Tests in `tests/test_doc_generation.py` pin
the serial, multi-batch and reverse-completion cases. The effective worker
count is logged beside the configured limit — it is the smaller of the limit
and the bundle count, so a site with two bundles never claims eight workers —
together with each bundle's render time and the site's total elapsed time, all
at `INFO` through the `df12_pages.site_build` logger. `build_sites()` adds a
total for the whole invocation once every requested site is written. A worker
failure is logged with the page key and re-raised. These figures are log lines
from one process, not the fresh-process measurements in the
[benchmark report](minijinja-benchmark.md), which remain the recorded numbers.

The CLI requires free-threaded CPython 3.15.2 or newer with the GIL disabled.
`main()` checks the interpreter and GIL state before parsing arguments, because
package version metadata cannot express that requirement. Setup and worker
overrides are covered in [Build and serve](#2-build-and-serve).

## femtologging sub-site

The femtologging site follows the native YAML/Jinja/static-asset pipeline and
documents the published 0.2.0-beta1 pre-release. Its legal notices use the
shared Markdown mechanism. See the
[sub-site design and verification notes](femtologging-site.md) for the API
inventory, image provenance and Pygments generation.

Verify the downloadable programs in fresh, standard CPython 3.12, 3.13 and 3.14
environments against the published `femtologging==0.2.0b1` wheels. The
procedure uses `uv` and needs access to PyPI to fetch the wheels. To run the
sample integration tests with a prepared environment, set
`FEMTOLOGGING_SAMPLE_PYTHON` to its interpreter and run
`make test PYTEST_FILTER=tests/test_femtologging_build.py`. The site build also
checks that the rendered programs match their downloads.
`tests/test_femtologging_browser.py` checks the phone-width panel layout and
the buffer-bay callout in a browser.

## Running uv through the helper

Every `uv` call in the Makefile goes through `scripts/uv_gate.py`, a copy of
the helper in
[shared-actions](https://github.com/leynos/shared-actions/tree/main/uv_gate),
with one exception: the spelling baseline requires typos-config-builder at a
release tag to be called directly, so that call does not use the helper. It
cleans the environment, uses the global uv cache, runs offline first, and goes
online at most once, only when uv proves a cache entry, a managed Python or a
Git source is missing. The copy is vendored byte for byte and is never edited
in place: the concordat `uv-gate-baseline` rule audits its digest, so the
repository's file-length and scripting-stack conventions do not apply to it,
and Ruff excludes it. `make prepare` installs the locked environment, and every
gate that runs the project depends on it. A caller's `UV=/path/to/uv` is
honoured by putting that uv's directory on `PATH`, so the executable must be
named `uv`. A Git-sourced tool that is not cached yet needs uv 0.11.28 or
newer; with an older uv, running the tool once with `uvx` warms the cache.
`uv.lock` changes only through a manual `uv lock`; the gates never change it.

## Deploy commands and the credential pre-flight

The `pages preflight`, `init`, `plan`, and `apply` commands deploy the site
with OpenTofu. The [users' guide](users-guide.md#10-deploying-the-site)
summarizes them for operators, and the [deployment guide](deploy.md) holds the
full procedure; this section covers the code and the behaviour a maintainer
needs before changing it.

### Where the code lives

- `df12_pages/cli.py` registers the four commands on the `pages` application
  and does nothing else for them.
- `df12_pages/deploy_commands.py` defines the commands. The options they share
  are frozen dataclasses flattened into each command's own flags by
  `Parameter(name="*")`: `StackOptions` carries `--config-path` and
  `--no-preflight`, and `CredentialOverrides` carries the credential flags and
  `--no-save` that only `init` takes.
- `df12_pages/deploy/__init__.py` runs the stacks. A `CredentialSource` says
  where a command's credentials come from: the config file, any credentials
  already resolved, whether to save them, whether to vet them, and the
  `CheckContext` to vet them with (`None` means a deploy's live one). The
  `_stack_run` context manager does the work in three explicit steps:
  `_resolve` loads the config and resolves the credentials, writing nothing;
  `_vet` runs the pre-flight with the resolved backend; and only then is
  `save_credentials` called, so a credential an issuer rejects is never stored.
  With `--no-preflight` there is no check, and the credentials are saved as
  resolved if saving is enabled. It then builds the subprocess environment and
  writes the temporary backend and tfvars files, registering each with an
  `ExitStack` as soon as it exists, so a failure writing the second still
  removes the first. `preflight_stack` is a pure query: it resolves the config
  and credentials and returns them, asking no issuer and writing nothing.
  `check_stack_credentials`, which `pages preflight` calls, is the effect: it
  asks the issuers over HTTP, whatever its source says about saving or
  skipping, and writes nothing. `preflight_credentials` runs the checks, logs
  them, and raises `CredentialError` only on a rejection.
- The checks are split by reason to change. `df12_pages/deploy/_preflight.py`
  chooses which credentials a deploy uses, in `check_credentials`, from a
  `DeploySite` parsed once from the `[site]` table. It is the composition root:
  its `CheckContext` pairs an HTTP client with the domain's `ExpiryPolicy`, and
  `live_check_context` is the one place the live client and the clock are
  chosen. It exports what callers need from the modules beneath it:
  - `_issuers.py` speaks Scaleway IAM's and Cloudflare's protocols. It is the
    adapter between their JSON and the domain: each check takes the HTTP
    client and the expiry policy as arguments, reads each reply, parses any
    expiry into a `datetime`, and checks that a Scaleway `200` carries the
    key's own record before calling the key valid. It refuses a credential no
    request header can carry before sending anything, since `http.client`
    would quote it whole in an error;
  - `_verdicts.py` is the domain: the four verdicts, the `CheckReason` that
    says why each was reached, and the expiry policy, `classify_expiry` under
    an `ExpiryPolicy` of the injected time and the warning window. It holds
    no HTTP client and parses no wire format;
  - `_report.py` words each check for the operator. Advice naming
    `config.toml`, `--no-preflight`, or `IAMReadOnly` lives there alone;
  - `_http.py` is the client: any `HttpGet` will do, and in a deploy it is
    `urllib_get`, which returns an error status rather than raising and turns
    an unreachable issuer, a malformed reply, or a header it cannot send into
    `OSError`. The last is raised outside the handler, so it carries neither
    a cause nor a context holding the original error, which quotes the header.

  Each check returns a `CredentialCheck` rather than raising, so that one pass
  reports every credential.

The unit tests follow the layers: `tests/test_deploy_verdicts.py` covers the
expiry policy and the operator's wording, `tests/test_deploy_issuers.py` the
two issuers' protocols, and `tests/test_deploy_preflight.py` which credentials
a deploy checks; they share the clock, URLs, and reply builders in
`tests/support/preflight_cases.py`. Tests inject `FakeHttp`, from
`tests/support/issuer_http.py`: as an argument to the issuer checks, as
`tests/test_deploy_issuers.py` does, in a `CheckContext` to
`check_credentials`, or through `CredentialSource.ctx` to the stack functions,
as `tests/test_deploy_stack.py` and the scenarios in
`features/deploy_config.feature` do. Only two kinds of test patch
`urllib.request.urlopen`, with `FakeIssuers` from the same module, and both are
in `tests/test_deploy_preflight_http.py`: the tests of `urllib_get` itself, and
the end-to-end tests that run `cli.main`, where no context can be handed in.
Patch the stack's other collaborators on the `df12_pages.deploy` package, where
`_stack_run` looks them up.

### What the pre-flight checks

Each credential checked is the one the deploy will use:

- **The provider's Scaleway key**, when `cloud_provider = scaleway`: `[site]`'s
  `scaleway_access_key` and `scaleway_secret_key` when set, as the tfvars carry
  them, and otherwise the resolved pair.
- **The state backend's key**, when the backend endpoint is in Scaleway Object
  Storage: the AWS-style pair the backend file carries, checked as a Scaleway
  key unless it is the provider's key. Either Scaleway pair missing a half,
  including through an empty `[site]` value, is reported as `NOT_CONFIGURED`
  without a request.
- **The Cloudflare token**: `[site]`'s `cloudflare_api_token` when the table
  has the key, even empty, as the tfvars carry it; otherwise the resolved
  token, including CLI and environment overrides. An empty token is reported as
  not configured.

An expired, disabled, or refused credential stops the command with one `error:`
line and exit status 1, before the backend bucket or OpenTofu is touched. A
credential that expires within 30 days, one whose expiry or status cannot be
read, and one whose issuer is unreachable, rate-limited, or failing only warn,
because none of them shows the credential is unusable. The policy, status by
status, is recorded in
[ADR 0002](adrs/adr-0002-credential-pre-flight-verdicts.md).

Run the check on its own with `pages preflight`. Pass `--no-preflight` to
`init`, `plan`, or `apply` to skip it, for example offline. The Cloudflare
token needs Zone → DNS → Edit, Zone → Cache Purge → Purge, and Zone → Zone →
Read, the last of which the pre-flight uses to verify an account-owned token.
See
[the deployment guide's pre-flight section](deploy.md#credential-pre-flight)
for the details.

### Upgrading

The pre-flight is on by default from 0.2.0. See
[Upgrading to 0.2.0](upgrading-to-0.2.0.md) for what changes for a deploy and
how to keep the old behaviour.
