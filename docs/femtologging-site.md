# femtologging sub-site

The site at `/femtologging/` uses the native df12 generator and publishes 28
routes. The parent homepage includes a library link to the sub-site.

## Sources and release status

`config/pages.yaml` contains the sub-site routes, navigation, and version
variables. Templates live in `templates/femtologging/`; assets live in
`src/static/femtologging/`. `src/styles/femtologging.css` imports `fonts.css`,
`base.css`, `chrome.css`, `content.css`, `survey.css`, `code-bleed.css`,
`legal.css`, and the generated `syntax.css`, in that order. The shared build
compiles the stylesheet.

The site documents femtologging 0.2.0-beta1, published to PyPI as `0.2.0b1` on
28 November 2026. The wheels were verified against
`72870631c8e8862e09624a723ca123bf7b2bdf60`. The `v0.2.0-beta1` tag now points to
`5b3c5abe2e2f5fae9ca5217c0cac3a982861a3ed`, which fixes source distribution
packaging and leaves the runtime code unchanged. The installation instructions
pin `femtologging==0.2.0b1` because pip and uv skip pre-releases by default.
Source links follow the tag through `source_base`. Record the verified commit
here if the tag is re-pointed again.

Wheels cover CPython 3.12, 3.13, and 3.14 on manylinux2014 x86-64,
manylinux_2_28 AArch64, macOS x86-64 (10.12+) and arm64 (11.0+), and Windows
x86-64. There are no free-threaded, musl, or Windows on Arm wheels. The wheels
are built with the default Cargo features, so the `log` and `tracing` bridges
are present and the `test-util` hooks are not.

`templates/femtologging/data/pages.jinja` supplies article metadata and local
navigation from one catalogue. Article copy remains in the page templates.
`data/api.jinja` is a transcription of public exports and declarations at the
tag. Signatures for classes and functions the extension stub declares are
rendered from `_femtologging_rs.pyi` and the Python modules with `ast`; classes
the stub types as `Any` (the stream, file, socket, and HTTP handlers,
`ConfigBuilder`, `LoggerConfigBuilder`, and the module-level helpers) use the
published wheel's runtime `__text_signature__`. When updating the release,
reconcile every `__all__` export with that inventory: each is either a
documented entry or listed in `internal_exports`.

## Design and asset provenance

The primary direction is the supplied brand pack: carbon/alumina surfaces, IBM
Plex, the lattice mark, and its authored SVG icons. Font licences accompany the
redistributed WOFF2 files. The concept mockups inform the cover, the
magnification series, the specimen notes, and the roadmap's exploratory
what-ifs.

The masthead is sticky, and its first navigation item is “← df12”, as on the
Cuprum and rstest-bdd sub-sites. The root's `scroll-padding-top` keeps anchor
targets clear of it. The shared legal pages follow the Netsuke layout: a
breadcrumb, then one raised panel with the eyebrow from `config/pages.yaml`,
the title, the summary, and the body. `legal.css` styles the generator's
contents list, sections, and badge cards. Legal pages carry no plates and no
page head.

### Survey plates

Every illustration is a *survey plate*: a fictional false-colour scanning
electron micrograph, lit from within by the amber record crates and the teal
crystal channels. `templates/femtologging/data/plates.jinja` is the single
catalogue. Each entry records the raster, its dimensions, plate number,
specimen ID, alt text, caption, illustrative scale, and any numbered callouts.
The same file holds the magnification series, the three specimens, and the
`page_plates` mapping that gives product pages a plate in their header. Task
guides, reference pages, and legal pages carry none.

The `plate` macro in `components.jinja` renders an entry. The raster carries no
text. The instrument strip (specimen ID, detector mode, and an illustrative
scale bar), the numbered markers, and the caption are HTML. A legend in the
caption repeats every marker in words, so the markers are hidden from assistive
technology. Captions carry a plate number rather than a repeated disclaimer;
the Design and field guide states once that every plate is fictional scientific
illustration. Specimen IDs identify artwork, not test results. Scale values are
fiction and always render beside “illustrative scale”. The strip is a container
query target and drops detail as the plate narrows, rather than wrapping.

Callout coordinates are percentages of the uncropped raster. A plate with
callouts must therefore keep its aspect ratio; header plates crop to 3:2 and
carry no callouts. A marker's label appears beside it only on the cover at
desktop widths, where `side: 'left'` places the label left of the marker.

### Generation

The fifteen plates were generated with gpt-image-2 on 1 October 2026, using the
brand-pack anchors as character references and crops of the concept mockups as
lighting references. The cover plate was then used as the style reference for
the rest of the set. Each prompt asked for the same material grammar:
monochrome SEM greys with granular secondary-electron texture and edge-relief
halos; amber only on the record crates and their light; teal only on crystal
channels and instruments; carbon falloff and shallow depth of field. Every
prompt also excluded text, numbers, labels, scale bars, logos, plush, cartoon,
and glossy plastic.

The WebP files under `src/static/femtologging/assets/images/` were encoded at
quality 80 with Pillow. Each plate has a full-size file and a `-half` file at
half its linear size, which the macro offers through `srcset`. The sub-site's
images are outside the main site's `build:images` step, so re-encode both sizes
when replacing a plate.

The earlier brand-pack anchors and the record-transport survey are superseded
on the site.

## Code panels and verification

The complete Python programs under `templates/femtologging/samples/` are
included verbatim and highlighted at build time. Downloadable copies under
`src/static/femtologging/assets/samples/` must remain byte-identical. The build
tests compare both against the rendered code panels.

`FemtoStyle` in `df12_pages/femtologging_highlighting.py` owns syntax colours.
Regenerate the syntax partial after changing that style:

```bash
uv run python scripts/generate_femtologging_pygments_css.py
make fmt
```

Never edit generated token rules by hand. `content.css` defines the default
code-panel structure and overflow behaviour. Below 460px, `code-bleed.css` uses
the `--fl-gutter` property from `chrome.css` to extend code, output, and
signature panels to the viewport edges and align their padding with the prose.
Import `code-bleed.css` after `content.css` and `survey.css` so its overrides
take precedence within the components layer.

Run the examples against the published wheels. The website environment
intentionally excludes these upstream-dependent programs from its own typecheck:

```bash
uv venv -p 3.13 /tmp/femto && uv pip install -p /tmp/femto/bin/python "femtologging==0.2.0b1"
for sample in templates/femtologging/samples/*.py; do
  /tmp/femto/bin/python -I "$sample"
done
```

On 28 November 2026, all four programs printed exactly the output shown on the
site in 100 consecutive runs each on CPython 3.12, 3.13, and 3.14 (Linux
x86-64), with nothing on standard error. Every tested example in the tag's
users' guide (38), README (1), and 0.2.0 migration guide (16) also passed
against those wheels, and a source build of the tag with `pip install .`
succeeded. Further checks covered the claims the site adds: field values reach
handlers as strings (`42` becomes `"42"`, `None` becomes `"None"`), reserved
field names raise `ValueError`, logger name and registry limits, rejected
`basicConfig`, `dictConfig`, and `fileConfig` options, `log_context()`
isolation between asyncio tasks, and callback-filter enrichment that drops a
reserved name with a warning.

The 0.2.0-beta1 dispatcher releases the GIL during `flush_handlers()` and calls
Python handlers' `flush()`, so the examples no longer wait on delivery Events:
the earlier source revision could time out while a queued Python handler waited
for the GIL.

For site changes, run the contributor guide’s formatting, lint, typecheck,
Python, JavaScript, and Markdown gates. Rebuild through `bun run build`.
Inspect all 28 pages at 1440, 1280, 1024, 768, 390, and 320px, check horizontal
overflow, and audit WCAG A/AA. The build tests also check local assets, route
links, heading anchors, release status, and legal-page boundaries.
