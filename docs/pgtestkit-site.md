# pgtestkit sub-site

The site at `/pgtestkit/` introduces pgtestkit, the Rust library published from
`leynos/pg-embed-setup-unpriv`. It is one home page and the three shared legal
pages. Reference documentation is the users' guide, which the main site renders
as the `pg-embedded-setup-unpriv` bundle in `config/pages.yaml`.

## Identity

The site is a drawing kit: white sheets, drafting-blue line, and Barlow. Its
parts are few, and each has one job.

- **Line drawings** (`templates/pgtestkit/_drawings.jinja`) use
  entity-relationship notation, the notation the template in the photographs is
  cut for. A double tick means exactly one, a crow's foot means many, and a
  dashed line means optional or copied. A drawing states something the text
  beside it says, so change the two together.
- **The scale** (`.pk-scale`) is a steel rule that docks under the masthead. Its
  cursor shows the reading position through a CSS scroll timeline, and a
  browser without scroll timelines shows the rule alone.
- **The blueprint** (`.pk-examples`) is the only blue ground. It re-points
  `--pk-link`, `--pk-muted`, `--pk-rule`, and `--pk-heading`, so nothing inside
  it needs a colour of its own.
- **The title block** is the footer. Each cell states a fact about the
  release, read from the site's `template_vars`.

Classes carry a `pk-` prefix, because daisyUI restyles the component names it
knows. Photographs and drawings do not appear on legal pages.

## Photographs

The four photographs were generated with gpt-image-2 from the compositions in
the design mockup, without the manufacturers' marks the mockup's pictures
carried. Each is published as WebP at the widths named where the `photo` macro
is called. `stencil-crop` is the hero cropped close, for widths where the copy
and the photograph stack. A new version of a photograph needs every width
replaced, and the crop and `cover.webp` as well when it is the hero.

Both pencils in the hero are whole and sharpened, and match the pair in the
flat lay. The snapped point belongs only to `pencils`, the close-up beside
"What if the test fails?".

## Code samples

`templates/pgtestkit/samples/` is a Cargo workspace. `first-test` is the quick
start as a reader types it, and `examples` holds one integration test for each
example. The templates include the files verbatim, and the build test fails if
a panel and its file differ, or if a test is not shown.

`make pgtestkit-samples` compiles the workspace and runs it against the
published crate. It needs the matching `pg_worker` on `PATH`, or
`PG_EMBEDDED_WORKER` set to its path, and network access for the first run:

```bash
cargo binstall pgtestkit@0.9.1
make pgtestkit-samples
```

To add an example, add its test, its entry in `data/examples.jinja`, a drawing
of the same name, and a selector in `home.css`. The choices are radio buttons,
and the stylesheet shows the example in the same position as the checked one.

The code has two palettes in `df12_pages/pgtestkit_highlighting.py`, one for
each ground. They must colour the same tokens. After changing either, run:

```bash
uv run python -m scripts.generate_pgtestkit_pygments_css
```

## Moving to a new release

1. Update `pgtestkit_version`, `pgtestkit_released`, `source_base`, `api_url`,
   and, where they have moved, `rust_floor` and `rstest_version`.
2. Update `latest_release` and `latest_release_published_at` in the
   `pg-embedded-setup-unpriv` bundle.
3. Update both manifests under `samples/`, refresh `Cargo.lock`, install the
   matching worker, and run `make pgtestkit-samples`.
4. Read the answers under "Will it fit?" and "What if the test fails?" against
   the new users' guide. The PostgreSQL versions named for Ubuntu 26.04 are the
   ones most likely to change.
5. Point the upgrade note under "Start a test server" at the new release's
   migration guide, and rewrite its summary.
6. Rebuild and run the tests below. They fail if the versions disagree, or if a
   link into the guide no longer lands because a heading was renamed.

## Checks

- `tests/test_pgtestkit_build.py` holds the published pages to the samples, the
  release, the guide's anchors, and the class and colour conventions.
- `tests/test_pgtestkit_browser.py` runs axe over every page at two widths, and
  over every example and answer, and measures overflow at six widths. It also
  checks that the "Will it fit?" answers open one at a time: they share a
  `<details name>`, so the browser closes the others with no script.
- `tests/test_pgtestkit_highlight.py` holds both palettes to 4.5:1 and the
  syntax partial to its generator.
- `tests/js/pgtestkit-*.test.mjs` cover the Copy buttons, the links that choose
  an example, and closing the navigation popover at desktop width.
