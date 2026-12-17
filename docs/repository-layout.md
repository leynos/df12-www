# Repository layout

This document describes the directory structure of the df12-www repository and
the responsibilities of each major path. The tree below is simplified;
generated artefacts and tool caches are omitted for clarity.

```plaintext
df12-www/
├── config/
│   ├── pages.yaml
│   └── shared/
├── df12_pages/
│   ├── config/
│   ├── generator/
│   └── templates/
├── docs/
│   └── execplans/
├── features/
├── modules/
├── public/
│   ├── cuprum/
│   ├── mxd/
│   ├── episodic/
│   ├── netsuke/
│   ├── pgtestkit/
│   ├── rstest-bdd/
│   ├── stilyagi/
│   ├── weaver/
│   └── wireframe/
├── reference/
├── scripts/
├── src/
│   ├── static/
│   └── styles/
├── templates/
│   ├── cuprum/
│   ├── mxd/
│   ├── episodic/
│   ├── netsuke/
│   ├── rstest-bdd/
│   ├── stilyagi/
│   └── weaver/
├── tests/
│   ├── bdd/
│   └── cassettes/
├── Makefile
├── package.json
├── pyproject.toml
└── *.tofu
```

## Top-level directories

### `config/`

Site generation configuration. `pages.yaml` is the single source of truth for
page definitions, sub-site declarations, shared content references, homepage
layout, and theme settings. The `shared/` subdirectory holds Markdown source
files for legal pages (terms of use, privacy policy, code of conduct) that are
rendered into every site through each site's own template wrapper.

### `df12_pages/`

The Python package that powers the `pages` CLI. Contains the site generator,
config loader, Markdown parser, and all builder classes. Key subdirectories:

- `config/` — Dataclass models, YAML loader, and config helpers.
- `generator/` — Page rendering pipeline: section models, HTML renderer, link
  rewriter, and the `PageContentGenerator` orchestrator.
- `templates/` — Jinja templates for the main df12 site (doc pages, docs index,
  homepage, about page, shared content wrapper).

### `docs/`

Project documentation, design documents, and reference guides. Includes
Tailwind migration guides, OpenTofu coding standards, the documentation style
guide, and deployment notes.

- `execplans/` — Execution plans for non-trivial repository changes.

### `features/`

Gherkin feature files for behaviour-driven tests. Each `.feature` file
describes acceptance scenarios exercised by the corresponding step definitions
in `tests/bdd/`.

### `modules/`

OpenTofu modules for infrastructure provisioning. Each subdirectory is a
self-contained module (static site hosting, state bucket, monitoring,
Scaleway-specific variants, and deployment configuration).

### `public/`

Generated output directory. The main df12 site pages live at the top level.
Sub-site output lands under path-prefixed subdirectories (`mxd/`, `episodic/`,
`netsuke/`, `weaver/`, `stilyagi/`, `cuprum/`, `rstest-bdd/`, `wireframe/`,
`pgtestkit/`), each containing the full static site including assets, doc
pages, and shared content pages. This directory is the deployment root.

### `reference/`

Reference HTML snapshots and screenshots used for visual regression or
documentation illustration. `.gitignore` ignores the directory's _contents_
(`reference/*`) rather than the directory itself, so anything dropped here is
scratch by default while `index.html` can still be exempted — an ignored
directory is never descended into, so a negation for a file inside one would
never be reached. That one file is kept deliberately: a prototype homepage
themed after a cathode-ray tube (CRT) terminal, predating the generator, which
nothing in the build references.

Nothing under `reference/` is built, shipped, or linted: `biome.jsonc` excludes
the directory so that a snapshot keeps reading the way it did when it was
written rather than being churned into the house style.

### `scripts/`

Build-time scripts outside the Python package:

- `copy-static.ts` — Copies `src/static/` into `public/`, skipping the
  TypeScript sources the compile step owns.
- `compile-browser-scripts.ts` — Compiles the browser scripts under
  `src/static/**/assets/js/*.ts` to plain classic `.js` at the mirrored path
  under `public/`, with swc. It strips types only; `make typecheck` checks them.
- `generate-image-variants.ts` — Produces responsive image variants with Sharp.
- `build-netsuke-search-index.mjs` — Builds the MiniSearch full-text index for
  the Netsuke documentation sub-site.
- `generate_*_pygments_css.py` — Regenerate the marked Pygments block in each
  sub-site's syntax stylesheet from its Pygments `Style`; Cuprum's is
  `generate_cuprum_pygments_css.py`, and rstest-bdd's
  `generate_rstest_bdd_pygments_css.py`.
- `cuprum_api_parser.py` and `build_cuprum_api_data.py` — Read Cuprum's public
  API from a Cuprum checkout, with `ast` alone, and write the generated
  `templates/cuprum/data/api.jinja` the API reference renders; run through
  `make cuprum-api-data` and checked by `make check-cuprum-api-data`.
- `build_wireframe_logo_assets.py` — Crops and keys the supplied `logotype.png`
  master into the wireframe sub-site's lockup, wordmark, symbol, and favicon
  images under `src/static/wireframe/assets/logos/`.
- `generate_wireframe_pygments_css.py` — Writes
  `src/styles/wireframe/syntax.css` from `SignalStyle`, the wireframe
  sub-site's Pygments style.
- `generate_pgtestkit_pygments_css.py` — Writes
  `src/styles/pgtestkit/syntax.css` from `DraftingStyle` and `BlueprintStyle`,
  the pgtestkit sub-site's two Pygments styles.
- `import_wireframe_plates.py` — Vendors the pinned `wireframe-3js` plate
  module, posters, licence, and `PROVENANCE.txt` under
  `src/static/wireframe/assets/vendor/plates/`, after the local patches in
  `scripts/wireframe-plates/` are applied; run through `make wireframe-plates`,
  and with `--check` through `make check-wireframe-plates`.
- `render_wireframe_posters.py` — Renders reduced-motion poster stills of the
  plates the local patches redraw, through `agent-browser`, into
  `scripts/wireframe-plates/posters/`; run through `make wireframe-posters`.

### `src/`

Frontend source files. `styles/` contains one Tailwind CSS entry point per
compiled site — `site.css` for the main site, and `mxd.css`, `episodic.css`,
`weaver.css`, `stilyagi.css`, `netsuke.css`, `cuprum.css`, `rstest-bdd.css`,
`femtologging.css`, `wireframe.css`, and `pgtestkit.css` for those sub-sites —
plus any plugins. Each is compiled to its own file under `public/`:
`public/assets/site.css`, `public/mxd/assets/tailwind.css`,
`public/episodic/assets/styles/tailwind.css`,
`public/weaver/assets/styles/weaver.css`,
`public/stilyagi/assets/styles/stilyagi.css`,
`public/netsuke/assets/css/himotoshi.css`,
`public/cuprum/assets/styles/cuprum.css`,
`public/rstest-bdd/assets/styles/rstest-bdd.css`,
`public/femtologging/assets/styles/femtologging.css`,
`public/wireframe/assets/styles/wireframe.css`, and
`public/pgtestkit/assets/styles/pgtestkit.css`.

An entry point that has grown past a single file keeps its partials in a
directory beside it. `styles/episodic/`, `styles/weaver/`, `styles/stilyagi/`,
`styles/netsuke/`, `styles/cuprum/`, `styles/rstest-bdd/`, `styles/wireframe/`,
and `styles/pgtestkit/` are the examples: the entry point declares the theme
and imports partials named for what they style, each into an explicit cascade
layer. Netsuke's `styles/netsuke/himotoshi.css` carries the generated Pygments
block that `scripts/generate_himotoshi_pygments_css.py` owns.

`static/` holds the hand-crafted assets — stylesheets, scripts, images, fonts,
and favicons — that are published at the same path. Its layout mirrors the
output, so `src/static/stilyagi/assets/fonts/` is published at
`/stilyagi/assets/fonts/`. Most files are copied verbatim; the browser scripts
under `static/<site>/assets/js/` are TypeScript, typechecked against
`tsconfig.browser.json` and compiled to `.js` at the mirrored path, and
`static/browser-globals.d.ts` declares the globals those classic scripts can
see beyond the DOM. Edit the files here. The copies under `public/` are build
output and are overwritten on the next build. The one stylesheet still under
`src/static/stilyagi/assets/styles/` is `syntax.css`, whose marked block is
generated Pygments output; it compiles into the Stilyagi entry point rather
than being linked on its own. Cuprum's `src/static/cuprum/assets/styles/` holds
the same kind of `syntax.css`, and `src/static/cuprum/assets/images/` holds,
beside its illustrations, the engraved alpha masks (`*-mask.webp`) its marks
are painted through: `seal-emblem-mask.webp`, `skyline-engraving-mask.webp`, and
`town-hall-engraving-mask.webp`. The documentation's engraved plates use the
same convention; their masks live under
`src/static/cuprum/assets/images/docs/`. rstest-bdd's
`src/static/rstest-bdd/assets/` holds its `syntax.css`, its fonts, its
illustrations as 768- and 1536-pixel WebP pairs, the eight storybook chapters
under `images/story/`, and the round felt guide badges, with transparent
corners, under `images/badges/`. wireframe's `src/static/wireframe/assets/`
holds its fonts, logos, icon sprite, and `vendor/plates/`, the plate runtime
and posters that `scripts/import_wireframe_plates.py` vendors from a pinned
`wireframe-3js` build, with their `PROVENANCE.txt`.

### `templates/`

Per-sub-site Jinja template sets. Each subdirectory (`mxd/`, `episodic/`,
`netsuke/`, `weaver/`, `stilyagi/`, `cuprum/`, `rstest-bdd/`, `wireframe/`,
`pgtestkit/`) holds the templates for that sub-site's design system. Episodic,
Netsuke, Cuprum, and rstest-bdd keep shared macros in `components.jinja`;
Cuprum adds `_icons.jinja`, `_marks.jinja` for its fictional municipal marks,
and `data/` for the lists its pages loop over; rstest-bdd adds `data/` for its
guides, storybook, and roadmap, and `samples/`, a Cargo package whose files its
pages include as code and `make rstest-bdd-samples` compiles and runs;
wireframe has the same `samples/` arrangement, run by `make wireframe-samples`,
with `_code.jinja` for its code panels and `data/` for its page and plate
catalogues; pgtestkit follows it, with `make pgtestkit-samples`, and adds
`_drawings.jinja` for its line drawings; Netsuke adds `chrome.jinja` for page
furniture, `docs_nav.jinja` for the docs navigation, `examples_data.jinja` for
the examples catalogue, and `forthcoming_data.jinja` for the
forthcoming-capability preview catalogue. Netsuke, Weaver, Stilyagi, Cuprum,
and rstest-bdd each centralize their chrome in a `_layout.jinja`: every Netsuke
content page reaches it through `doc_page.jinja` and the homepage extends it
directly; the one standalone document is `pages/icon-replacements.jinja`, which
carries its own head and scripts. These are distinct from the main-site
templates in `df12_pages/templates/`.

### `tests/`

Test suite for the Python package:

- `bdd/` — Step definition modules that implement the Gherkin scenarios in
  `features/`.
- `cassettes/` — Betamax HTTP recording cassettes for reproducible API tests.
- Top-level test modules cover doc generation, docs index rendering, release
  bumping, and the deployment subsystem.

## Top-level configuration files

| File                       | Purpose                                                        |
| -------------------------- | -------------------------------------------------------------- |
| `Makefile`                 | Build, lint, format, and test orchestration                    |
| `package.json`             | Node/Bun scripts and frontend dependencies                     |
| `pyproject.toml`           | Python project metadata and tool configuration                 |
| `uv.lock`                  | Locked Python dependency graph                                 |
| `bun.lockb`                | Locked Node dependency graph                                   |
| `biome.jsonc`              | Biome linter and formatter configuration                       |
| `stylelint.config.js`      | Stylelint rules for the CSS, with each preset departure's why  |
| `tsconfig.json`            | TypeScript solution file referencing the two projects below    |
| `tsconfig.base.json`       | Strict compiler options shared by both projects                |
| `tsconfig.browser.json`    | Typechecks the browser scripts under `src/static/`             |
| `tsconfig.scripts.json`    | Typechecks `scripts/` and the Tailwind plugin; read by TypeDoc |
| `typedoc.json`             | TypeDoc documentation gate configuration                       |
| `.markdownlint-cli2.jsonc` | The estate markdownlint baseline, plus local ignores           |
| `*.tofu`                   | OpenTofu infrastructure definitions                            |
| `AGENTS.md`                | Agent and contributor workflow instructions                    |

_Table 1: Top-level configuration files and their responsibilities._
