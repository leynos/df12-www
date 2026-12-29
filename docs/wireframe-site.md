# wireframe sub-site

The sub-site at `/wireframe/` documents wireframe, the Rust router for
frame-based binary protocols that mxd runs on. It publishes 18 routes: the home
page, 14 content pages, and the three shared legal pages. The parent homepage
links it from its libraries group.

This document records where the site's facts come from, what the release
taught, how the identity was applied, and how the code and art were made.

## Sources and release status

Every claim describes wireframe 0.4.0-alpha2, tagged on 28 December 2026,
unless the page labels it as history. The sources are, in order of authority:

1. The library's source, which settles any disagreement.
2. The sample crate under `templates/wireframe/samples/`, which compiles and
   runs every working example.
3. The library's `docs/users-guide.md` and `docs/v0-4-0-migration-guide.md`,
   which are audited and carry tested examples.

If the library and its documents disagree, tell the library's maintainers.

`config/pages.yaml` holds the release facts in the sub-site's `template_vars`:
`wireframe_version`, `wireframe_tag`, `wireframe_published`,
`wireframe_released`, `samples_verified_against`, `rust_minimum`,
`rust_verified`, `samples_verified_on`, and `mxd_wireframe_version`. mxd has
its own variable because it moves on its own schedule, and it still pins 0.3.0.
The API reference is docs.rs (`docs_url`) rather than a transcription, because
rustdoc is generated from the release and cannot drift from it.

### Release status

The `v0.4.0-alpha2` tag points to `109b9b67`. Both `wireframe` and
`wireframe_testing` were published on 28 December 2026. The samples now take
the connection view in handlers and setup, and name the request lifetime in
middleware. All 33 tests passed against crates.io with Rust 1.101.0 on
29 December 2026.

#### Previous release

wireframe 0.4.0-alpha1 was published on 2 December 2026: the `v0.4.0-alpha1`
tag, its GitHub pre-release, and the `wireframe` and `wireframe_testing` crates
at that version. The site was written ahead of it, against the release
candidate, wireframe PR #873, verified at `9408f167`. The PR's final head was
`d6e72aee`, and the tag is `20c5d491`. Between `9408f167` and the tag no
library source changed, only documents, tests, CI, and the toolchain pin. The
users' guide gained two rules that the site already followed: a custom codec
enforces its frame limit in its encoder as well as its decoder, and a client
drains a response stream through its terminator, or reconnects, before reusing
the connection.

At publication the sample crate was relocked against crates.io, and all 33
sample tests passed against the published crate with Rust 1.100.1.

### Moving to a new release

The site may be written ahead of a release, as it was for 0.4.0-alpha1. Until
the tag and crates exist, set `wireframe_published: false` so that pages call
the date a target, and do not deploy: `source_base` and `docs_url` point at the
release, and `make wireframe-samples` needs the published crate. Verify the
samples meanwhile in a scratch copy whose `[patch.crates-io]` points
`wireframe` at the candidate. Merging is safe, because nothing deploys on a
merge to `main`.

The committed lockfile has to agree with the flag, so its `wireframe` entry
must carry no registry `source` while the flag is false. The scratch copy
produces exactly that: under the patch, Cargo records the candidate as a path
package, without `source` or `checksum`. After running
`cargo update -p wireframe` in the scratch copy, copy its `Cargo.lock` back over
`templates/wireframe/samples/Cargo.lock`, and leave the patch out of the
committed `Cargo.toml`. The relock at publication then restores the registry
entry.

At publication, in this order:

1. Confirm the published crates: `wireframe` and `wireframe_testing`, both at
   the same version, since the testing page names the latter. Diff the
   candidate the site was verified against with the tag, and re-read every
   claim the diff touches.
2. Relock the sample crate against crates.io and run the samples:

   ```bash
   cargo fetch --manifest-path templates/wireframe/samples/Cargo.toml
   make wireframe-samples
   ```

   `cargo update -p wireframe` cannot do this while the lockfile's entry has no
   registry source, because the package ID does not match. `cargo fetch`
   re-resolves only the mismatched entry and adds its `source` and `checksum`,
   keeping every other pin.
3. Set `wireframe_published: true`, the true release date, and
   `samples_verified_against: "wireframe <version>"`, and update
   `rust_verified` and `samples_verified_on`. A test holds the flag to the
   lockfile, so doing only one fails the build tests.
4. Check that every link under `source_base` and `docs_url` resolves.
5. Run `pages bump` to update `latest_release` for wireframe. It asks GitHub
   for the latest release, which skips pre-releases, so an alpha leaves the
   main site's Wireframe documentation at the last stable release; 0.4.0-alpha1
   left it at v0.3.0.

### What the release taught

The site follows these, and states each plainly where it matters:

- **Inbound order.** Codec decode, deserialize envelope, reassemble, assemble,
  route. Outbound, through the connection's actor: fragment, serialize, wrap,
  `before_send`, encode. Earlier copy had reassembly before deserialization and
  serializing before fragmenting, which was wrong for 0.3.0 too.
- **The factory runs once per server run**, and the prepared application is
  shared by every connection.
- **Without a preamble, nothing is read.** A preamble that encodes to no bytes,
  including the default `()`, decodes without reading, so the connection goes
  straight to the application and the server may speak first. The 10-second
  deadline applies only to a configured preamble.
- **An error from the preamble success handler closes the connection.**
- **`middleware::from_fn` cannot be passed to `WireframeApp::wrap`.** `wrap`
  accepts only a `Transform` whose output is a `HandlerService`.
- **Handler replies.** A `route` handler returns nothing; the default
  `HandlerService` echoes the request payload, and middleware writes replies
  through `ServiceResponse::frame_mut()`. A `route_response` handler returns a
  `Response`, which may stream, and middleware around it sees an empty frame.
- **Every connection runs an actor.** Streamed and multi-packet replies, pushes
  through `with_push_queues`, and the session registry all reach the wire, and
  all six `WireframeProtocol` hooks run. A connection dispatches one request at
  a time. Opt-in `streaming_route` handlers receive request body chunks and
  bypass middleware.
- **A custom `Packet` changes what handlers see, not the wire.** The sample
  sends and receives `Envelope` and shows the handler a `Stroke`.
- **The read timeout is a housekeeping tick.** An idle connection stays open
  while the server runs. `stop()` closes connections waiting for input, but
  shutdown can interrupt a pending request body or reply. The listener is
  released once all accept loops have exited. Tracked tasks may still delay the
  drain.
- **Pushes reserve room, then a rate permit.** `try_push` shares the limiter and
  refuses with `RateLimited`; a drop without a dead-letter queue is counted in
  `wireframe_push_drops_total`.
- **Pool sockets open on first use.** Measured in the sample: against a port
  with nothing listening, `acquire` returns at once, and the first `call` takes
  30 seconds and fails with `pooled connection checkout timed out`, from bb8's
  default checkout timeout.
- **`wireframe_connections_active` counts accepted connections**, from accept
  until the task ends, and the server records `wireframe_codec_errors_total`
  itself, consulting a `RecoveryPolicyHook` if one is installed.
- **Extractors and `app_data` are gone** (ADR 0017). Shared state travels in
  closures.

Two facts the reference mockup got wrong are absent: there are no derive macros
for protocol definition and no string routes. The mockup's illustrative Rust is
not used anywhere.

## Identity

The visual direction is "Wireframe | Visual identity and design language:
Common Signal", version 0.4 (18 November 2026), in
`../wireframe-reference/wireframe-visual-identity-v0.4.md`. It retains the
original mood book's palette and premise: a legible civic network drawn in
early-1980s X-Y vector geometry, with deliberate roads and junctions, crisp
line cores, limited local bloom, and generous near-black space. Version 0.4
superseded 0.3 on two points that govern this site: keep the existing home page
in its order and let the plates play under ordinary motion settings.

This branch, `wireframe-common-signal`, was cut from `0227ac5` at the owner's
request. A v0.3 pass made on `wireframe-www` (`f3c317b`) reorganized the home
page into four documentary chapters, which version 0.4 forbids; nothing was
taken from it except the checked logo hashes, which match.

- **Marque and tagline.** "Common Signal" is a small typographic marque beside
  the retained wordmark, as real text. The principal tagline, "What we connect,
  we should understand.", appears exactly in the hero and once in the closing
  strip.
- **Colour.** The daisyUI `wireframe` theme carries the seven roles: void
  `#040911`, cobalt `#477CF8` (structure), signal `#63EBF4` (information,
  focus, the primary action), flow `#38F49D` (the route taken, and links),
  capacity `#F04FA5` (budgets only), halt `#FE536C` (real stops only), and
  notice `#FFEB39` (notices and proposals). The supporting tokens are the
  identity's, plus three the audit required: `--color-ink-dim` `#8FA6B8` for
  captions (5.99:1 on raised), `--color-cobalt-text` `#7A9FFA` for cobalt as
  type (cobalt itself is 3.97:1 on raised), and `--color-tick` `#4F7896` for
  boundaries that identify a control (3.21:1 on raised). Every old use of mint,
  cyan, amber, and magenta was reassigned by meaning, not by hue: magenta no
  longer marks the current page or a correlated message (flow and explicit
  labels do), and amber no longer marks traffic.
- **Type.** Sintony (400 and 700) sets all interface and prose, with synthesis
  off. Monaspace Krypton (400 and 600) sets code, with ligatures off. Both are
  the Fontsource 5.3.0 Latin builds, self-hosted beside their OFL licences.
- **Logotype.** The site publishes the supplied raster master,
  `logotype.png`, at the owner's request.
  `scripts/build_wireframe_logo_assets.py` crops the master into a header
  lockup, a hero wordmark, a symbol, and PNG favicons, keying the near-black
  ground to alpha. Common Signal keeps these files exactly;
  `tests/fixtures/wireframe-logos.sha256` records their bytes, and their green
  is a deliberate exception to the palette. The wordmark no longer flickers on
  load.
- **Motion.** The plates move as described under [Plates](#plates). The
  journey rail keeps the original site's amber trace at the owner's request:
  `--color-trace` `#FFB347`, outside the palette and used for that trace and
  its stations only, with a three-layer halo and a pulse that runs down it
  every 2.8 seconds. Its stations light as they scroll past. In Static mode the
  rail is lit and still. The identity excludes recurring glitches and logo
  motion, so the hero line and wordmark stay steady.
- **Icons.** `src/static/wireframe/assets/icons/sprite.svg` draws frame,
  route, gates, pulses, fragments, outbound, proof, and budget on a 24 by 24
  grid.

### The four movements

The mood book's movements, the visible city, the public machine, bounds and
budgets, and operations in the open, are a visual and editorial vocabulary
across the existing sections, not a sitemap. Copy follows the identity's
register: a short heading, then the literal mechanism. The city is a setting;
no page implies a municipal customer, a hosted service, or live telemetry.

## Site map

| Route                                     | Page                             |
| ----------------------------------------- | -------------------------------- |
| `/wireframe/`                             | Home                             |
| `/wireframe/getting-started/`             | A first server, end to end       |
| `/wireframe/guides/`                      | Guide index                      |
| `/wireframe/guides/routing/`              | Routes, envelopes, and handlers  |
| `/wireframe/guides/codecs/`               | Frame codecs and preambles       |
| `/wireframe/guides/middleware/`           | Middleware and lifecycle hooks   |
| `/wireframe/guides/streaming/`            | Streaming, push, and sessions    |
| `/wireframe/guides/large-messages/`       | Fragmentation and memory budgets |
| `/wireframe/guides/client/`               | The client runtime               |
| `/wireframe/guides/testing/`              | Testing at the frame             |
| `/wireframe/guides/production/`           | Running in production            |
| `/wireframe/architecture/`                | The stack, layer by layer        |
| `/wireframe/examples/`                    | Worked examples                  |
| `/wireframe/roadmap/`                     | Released, next, and further out  |
| `/wireframe/scope/`                       | Common Signal (field guide)      |
| `/wireframe/commons/`                     | Keeping the commons (the story)  |
| `/wireframe/privacy-policy/` and siblings | Shared legal pages               |

The home page keeps the sections and order it had at `0227ac5`, as version 0.4
requires, with one owner-directed removal: the hero with its figure, now Plate
27; the capability row and release readout; three numbered panels (two working
examples and Plate 28), on a wider 105rem row; the "Frame. Route. Handle."
station track, with its anchors; the "What it carries" bento; mxd;
installation; and the tagline strip. On 19 November 2026, at the owner's
request, the "The scope" section's heading, copy, and colour key were removed;
its Plate 29 fly-through stays as a full-width band between the bento and mxd.
The field guide at `/wireframe/scope/` remains, linked from the footer. Two
bento cells swapped places so that the large-messages cell, with Plate 15 and
its RFC 0007 note, is the full-width plate cell; a cell holding playback
buttons cannot be a link, so its heading carries the link. The fly-through also
carries the door to the story: its title sits over the avenue on a frosted
panel, linking `/wireframe/commons/`.

### The story

`/wireframe/commons/`, "Keeping the commons", tells how one connection stays
fair as civic engineering, in a prologue, seven works, and a coda: one steward
per street (the connection actor), queues at the lights (back-pressure), the
reservoir and its gauges (memory budgets), two marks on the gauge (the soft
limit and the hard cap), nothing wider than the passage (fragmentation), two
decks and one writer (RFC 0004, proposed), and changing the guard (RFC 0005,
proposed). Each chapter is a `scene`: a civic plate full-bleed behind the
words, fading into the void at its top and bottom, fog across the words' side,
the words on a frosted panel, and, where one helps, a diagram plate projected
beside them. Every chapter after the prologue ends with a status line saying
what ships in the release or that the work is only proposed, with the proposal
linked; a test holds each chapter to that.

The conceit stops where it would mislead. The city's queues, gauges, and
barriers map to named wireframe types and RFC sections, and every number in the
copy (eight high-priority frames before a low one, 100 pushes a second, 80% and
5 ms, 16, 64, and 64 KiB, 30 seconds) was read from the release's source or the
guides that cite it. The duplex chapter's claim that a routed connection
finishes one reply before it dispatches the next request is the release's
users' guide ("Replies are serial") and its changelog entry for #874.

## Templates

- `_layout.jinja` is the chrome, `_article.jinja` the rail-and-column layout
  for getting started, the guides, and architecture.
- `data/pages.jinja` is the one catalogue of article titles, leads, sections,
  icons, upstream sources, and docs.rs paths. The guide index, the side rail,
  and each page's contents list read from it; a test holds the contents list to
  the page's section headings.
- `data/plates.jinja` catalogues every plate: its source title, kind
  (technical diagram, concept artwork, or civic setting), alt text, caption,
  and status line, with a source link where it has one. The `plate` macro
  renders the poster, the hidden controls, and the caption.
- `components.jinja` holds the macros that need no highlighting. `_code.jinja`
  holds the code panels, because they use the build-time `highlight` filter
  that the shared legal-page renderer does not load.
- `proposal` names an RFC at the point of use, with its status and link.

## Code panels and verification

Every working example is cut from `templates/wireframe/samples/`, a Cargo
package that depends on `wireframe = "=0.4.0-alpha2"`. A panel is
`code.code(file, anchor)`, which includes the file and keeps the lines between
`// ANCHOR: name` and `// ANCHOR_END: name` (or `#` in TOML), the mdBook
convention. Each panel's bar says "Working example" in words, as the
specification's source taxonomy asks; shell commands are labelled as commands.
Tests hold every panel to consecutive lines of its file, every named anchor to
its file, the crate's wireframe version and lockfile to `template_vars`, and
every sample to containing no Jinja delimiters.

Run the samples with:

```bash
make wireframe-samples
```

It needs a Rust toolchain and the network, so it is not a commit gate. On
7 November 2026 all 13 test binaries passed with Rust 1.99.1 against the
library's source at the candidate `cd634074`, with tokio-util 0.7.20. On
2 December 2026, 33 tests in 13 binaries passed with Rust 1.100.1, first in a
scratch copy whose `[patch.crates-io]` pointed `wireframe` at the candidate
`9408f167`, with `--locked --offline`, and then against the published crate.
Two samples were rewritten for the release (`production.rs`'s shutdown and
preamble tests, and `streaming_client.rs`'s server, now a `route_response`
handler), and `streaming.rs` gained a server push. When the release moves, bump
the crate and `template_vars` together, rerun the samples, re-read each "In
0.4.0-alpha2" callout against the new release, and update the verification date.

Some samples are not rendered at all, and exist to hold a page's claim to code
that ran: a rejected preamble closes, a client that never sends its preamble is
disconnected at the deadline, a trailing byte fails decoding, `before_send`
sees routed replies, an idle connection survives the read timeout but not
`stop()`, and a pool opens its sockets on first use.

`SignalStyle` in `df12_pages/wireframe_highlighting.py` owns syntax colours, and
`scripts/generate_wireframe_pygments_css.py` writes
`src/styles/wireframe/syntax.css`. A test fails when the two disagree.

`copy-code.ts` adds a labelled copy control to each panel. Without script the
code is still selectable text in a keyboard-reachable region.

## Plates

Every illustration is a Three.js scene from
[leynos/wireframe-3js](https://github.com/leynos/wireframe-3js) at
`57be19c6183be36f5d4b811d31ea29bae3fdf251`, the pin the identity brief named.
The research for the brief inspected `94ed75af`; `57be19c` is newer and already
moves Plates 27 and 28 from the old site palette to the new roles, with
matching posters captured by the source's documented procedure. The source tree
states no licence for the original scenes; they are reused at the owner's
direction. Three.js's MIT licence is vendored beside the module.

| Plate | Title                 | Kind              | Where                                               |
| ----- | --------------------- | ----------------- | --------------------------------------------------- |
| 27    | One request's path    | Technical diagram | Home hero                                           |
| 28    | Complexity, reduced   | Technical diagram | Home, third step                                    |
| 15    | Memory budgets        | Technical diagram | Home bento; large-messages guide; story, III        |
| 29    | Avenue fly-through    | Civic setting     | Home, full-width band and door to the story         |
| 04    | The threshold         | Civic setting     | Getting started; story, VII                         |
| 08    | Routing table         | Civic setting     | Guide index                                         |
| 07    | The envelope          | Concept artwork   | Routing guide                                       |
| 12    | Inside the channel    | Concept artwork   | Codecs guide; story, IV                             |
| 22    | Service interchange   | Civic setting     | Streaming guide; story, VI                          |
| 09    | Queued frames         | Concept artwork   | Streaming guide interlude; story, II                |
| 31    | The connection actor  | Technical diagram | Streaming guide; story, I (new)                     |
| 32    | Push queues           | Technical diagram | Streaming guide; story, II (new)                    |
| 33    | Duplex session driver | Technical diagram | Streaming guide; roadmap; story, VI; RFC 0004 (new) |
| 16    | The bounded passage   | Concept artwork   | Large-messages guide; story, V                      |
| 13    | Guarded core          | Concept artwork   | Large-messages guide interlude; story, III          |
| 17    | Buffer pressure       | Technical diagram | Large-messages guide; story, IV                     |
| 18    | Civic sphere          | Civic setting     | Client guide; streaming guide interlude; story, I   |
| 21    | Conformance harness   | Technical diagram | Testing guide; roadmap; RFC 0008, proposed          |
| 10    | Flush barrier         | Technical diagram | Roadmap; story, VII; RFC 0005, proposed             |
| 11    | Streams and datagrams | Technical diagram | Roadmap; RFC 0009, proposed                         |
| 25    | Maintenance           | Civic setting     | Production guide                                    |
| 03    | System architecture   | Civic setting     | Architecture                                        |
| 30    | Transit panorama      | Civic setting     | Examples; field guide; story, coda                  |
| 06    | Seven proposals       | Concept artwork   | Roadmap; RFCs 0003 to 0009, proposed                |
| 26    | The common signal     | Civic setting     | Field guide; story, prologue                        |

Every page but the middleware guide and the legal pages carries one. The
middleware guide has none: the nearest scene, Plate 13, draws a guarded core in
the capacity colour, which would misstate what middleware is. Plate 07's tag
reads `DATA-ID` and `ROUTE`; its caption says those are the artwork's labels,
not wireframe's field names.

Plate 27's labels were checked against the release's inbound path: `FrameCodec`
cuts frames, the envelope carries message ID 2 and correlation ID 7, the router
selects one handler through middleware, and the reply keeps the correlation ID.
It omits optional reassembly and assembly, and says so. Its reply path is violet
(`#C9A2FF`, the source's civic-sphere colour), not capacity magenta, and is
labelled. Plates 09 and 16, whose payloads travel in red, and Plate 11, which
would imply datagram support, were at first left out; the local patches below
made them fit to use. The old gpt-image-2 rasters drew the retired palette's
meanings and were removed.

Rebuild the vendored copy with:

```bash
make wireframe-plates WIREFRAME_3JS_SOURCE=../wireframe-3js
make check-wireframe-plates WIREFRAME_3JS_SOURCE=../wireframe-3js
```

The first exports the pin, applies `scripts/wireframe-plates/*.patch`, runs the
source's `make build` (Node.js 22 or later; `npm ci` against its lockfile,
Three.js 0.182.0, esbuild 0.28.2), and writes the module, the posters, the
licence, and `PROVENANCE.txt`; the second rebuilds and compares. Two builds
matched byte for byte. The module is 607,059 bytes (about 166 KB gzipped),
because it bundles Three.js and all 33 scenes. The 25 posters total about 1.7
MB, 17 to 177 KB each, and only the plates on a page are fetched.

### Local patches

The patches in `scripts/wireframe-plates/` apply in name order.

- `diagram-plates.patch` redraws the diagrams to say what wireframe and its
  RFCs actually say, and adds three. Plate 10 becomes RFC 0005's writer flush
  barrier (encoded frames flushed first, accepted but unencoded work cancelled,
  unread bytes handed over once). Plate 11 shows RFC 0009's datagram events,
  one duplicate and one truncated. Plate 15 becomes the three `MemoryBudgets`
  caps that ship, with their defaults, the 80% soft limit, and the hard cap;
  Plate 17 becomes the shared pressure gauge and its three tiers. Plate 21's
  labels follow RFC 0008 and lose a stray hyphen in "wireframe". Plate 31 draws
  the connection actor's biased select in its real order with the fairness
  rule; Plate 32 the push handle's two paths and three policies; Plate 33 RFC
  0004's duplex session. Plate 09's queued frames turn from halt red to
  capacity magenta, because a frame waiting for room has not failed. The source
  catalogue's titles and captions follow.
- `explicit-motion.patch` adds an `allow-motion` attribute, described below.
- `legible-complexity.patch` makes Plate 28 legible where it is smallest, in
  the home page's third step on a phone. The camera frames the drawing rather
  than the floor, the labels are larger and bolder, and the trays widen so each
  name sits inside its tray's top face, clear of the edges.
- `scroll-response.patch` adds three numeric attributes a page can tie to
  scroll: `tempo` scales the scene's clock (0 holds the traffic still),
  `approach` dollies the camera towards its target, and `warp` bends the glass
  and splits the beams into their primaries. The element ignores all three
  while it honours reduced motion. A page sets them on every scroll frame, so a
  change is read by the frame already pending rather than rescheduling one;
  rescheduling restarts the frame timer, and the first version of the patch
  held the clock still for as long as the reader scrolled. The opening scan
  runs in real time, and the settled scene's time starts when it ends and runs
  at the tempo; measuring it from the tempo-scaled clock, as the second version
  did, held it at zero for as long again as the scan at tempo 0.5.

A patch that redraws a scene makes the source's poster wrong, so
`make wireframe-posters WIREFRAME_3JS_SOURCE=../wireframe-3js` renders the
replacement stills the source's README describes (reduced motion, normal glow,
929 × 494 at device pixel ratio 1, WebP) through `agent-browser`, into
`scripts/wireframe-plates/posters/`. The importer copies them over the source's
posters and records their digests as `poster` lines. Rendering depends on the
local GPU stack, so the stills are committed and `--check` does not re-render
them; rerun the target after changing a patch that redraws a scene, and add the
plate's ID to `PATCHED` in `scripts/render_wireframe_posters.py`.

`explicit-motion.patch` adds an `allow-motion` attribute. The pinned element
always draws a fixed still when `prefers-reduced-motion: reduce` matches, so
without it the site could not let visitors animate a plate under reduced
motion. The site sets it on a plate opted in through Play or on plates the
visitor enables through the header's Animate setting.

To add a plate, add its ID to `POSTERS` in the import script, rerun it, and add
a catalogue entry; a test fails if the two disagree.

### Playback

`plates.ts` runs in the head to select the motion mode before first paint. In
Animate, each stage stays blank until its scene paints in. The poster keeps its
alt text and becomes visible if playback fails or a paused renderer is
unloaded. Resuming an unloaded plate starts the paint-in again. The Three.js
module loads only when a plate may render. The header's **Static / Animate**
toggle applies across page navigation in the current tab. An explicit choice
takes precedence over the browser's preference and is stored in session storage
when available. CSS reads `data-wf-motion` on the document root for the journey
rail and scroll-driven scenes.

| Situation                                        | Result                                                                                       |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| Ordinary motion, page load                       | The hero's module load starts at once; the scene mounts and plays when in view, no Play gate |
| A plate scrolls into view in Animate             | It mounts and plays with a **Pause illustration** overlay                                    |
| Pause an autoplaying plate                       | That plate freezes and offers **Resume illustration**                                        |
| Static selected in the header                    | Posters replace the scenes and the journey rail stops                                        |
| Animate selected in the header                   | In-view plates can play and the journey rail animates                                        |
| Reduced motion at load                           | Posters only, with **Play illustration**; no module, no WebGL                                |
| Play under reduced motion                        | That plate alone plays, with **Show still** to return it to the poster                       |
| Browser preference changes without a site choice | Reduced motion removes scenes and forgets opt-ins. Ordinary motion lets visible plates play  |
| No JavaScript                                    | The poster and caption; controls stay hidden                                                 |
| No WebGL 2 or failed runtime setup               | The poster, with "Live illustration unavailable; showing the still."                         |
| The WebGL context is lost                        | The poster stays visible until playback can draw again                                       |
| `prefers-contrast: more` or forced colours       | Live scenes draw with low glow                                                               |
| Print                                            | The poster and caption; no controls                                                          |

Four renderers is a soft cap. Eviction happens only when a plate mounts: it
releases the least recently seen plate that is out of view, and never one in
view. So more than four plates in view keep more than four renderers, and once
that has happened the extra renderers stay until later mounts evict them, even
after their plates leave view.

A playing figure with `data-wf-drive` follows the reader's scroll in Animate.
`approach` dollies the camera in as the plate rises through the viewport;
`hold` slows the scene's clock to 6% of normal speed while the plate is
centred, so the queued frames on the avenue all but stop, which is
back-pressure drawn; `strain` bends the glass at the same moment. CSS adds a
scroll-driven focus pull to scenes and interludes: blurred and dimmed as they
enter and leave, sharp in the middle. Local pause freezes the plate's scroll
effects. In the browser's default reduced-motion mode, an individual Play click
animates the plate without scroll effects. The element suspends its own frames
off screen and in a hidden tab and caps itself at 30 frames a second.

The element is hidden from assistive technology. The poster's `alt` and the
caption are the plate's one description; a civic setting's poster has empty alt
text. The plate's title describes its native playback buttons, which have a
44-pixel minimum height. The pause overlay sits above the art and appears on
hover or focus. It stays visible on touchscreens and while the plate is paused.
The header toggle stops the journey rail and all plates for WCAG 2.2 SC 2.2.2.

## Release evidence

The copy distinguishes three targets, and each claim names its own:

| Target                       | Evidence                                                                                       | Used for                                             |
| ---------------------------- | ---------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| 0.3.0, released              | crates.io                                                                                      | mxd's dependency; the migration starting point       |
| 0.4.0-alpha2                 | Library source at `109b9b67`. The samples ran against the published crate on 29 December 2026  | Every guide, working example, and roadmap entry      |
| Proposals, RFCs 0003 to 0009 | `docs/rfcs/rfc-000N-*.md` at `109b9b67`, each "Status: proposed". Roadmap phase 21 is unticked | Proposal labels, links, and concept-artwork captions |

Until 1 December 2026 the copy described a candidate, `cd634074`, with asides
for what main at `7351347` had changed since. The release contains `7351347`
but not `cd634074`, so on 1 December every page was audited against `8f8d7851`,
the asides were folded into the text or removed, and the `main_revision`,
`main_source_base`, and `main_checked_on` variables were retired. Plate 32 was
redrawn, because the release reserves queue room before it draws a rate permit.
On 2 December, the affected pages were rechecked against `9408f167`, which
wires streaming request bodies into server dispatch, counts retained metadata
in message limits, releases the listener when accept loops exit, and adds a
loopback-server test harness.

## Checks

Run the contributor guide's gates, rebuild with `bun run build`, and inspect
the pages at 1440, 1280, 1024, 768, 390, and 320 pixels.
`tests/test_wireframe_build.py` checks routes, local links and fragments,
sample parity, generated assets (the syntax partial and the keyed logotype),
the protected logo bytes, the vendored plates against their provenance, plates
that stand without script, the home page's section order and station anchors,
the marque and tagline, proposal labels beside every RFC link, release
boundaries, and legal pages. `tests/js/wireframe-plates.test.mjs` drives the
playback table above with fakes, and adds fast-check property tests over
generated visibility sequences: one holds the renderers to `MAX_LIVE` while no
more than `MAX_LIVE` plates are in view, and another, over unrestricted
sequences, checks that every plate in view stays mounted, which is why the cap
cannot hold beyond that. Others check `driven`'s ranges, its non-decreasing
approach, and its clamping for any progress. These are property tests, not
proofs. `tests/js/wireframe-copy-code.test.mjs` holds `stripPrompts` to a
line-wise oracle. `tests/test_wireframe_browser.py`, marked `playwright`, runs
axe over every page at 390 and 1440 pixels, checks that nothing but a code or
table region scrolls sideways at 320, and runs the real runtime in both motion
modes. `tests/test_wireframe_plate_runtime.py` drives the vendored runtime's
`tempo`, `approach`, and `warp`, including attribute updates on every frame and
when settled time starts. It checks that resizing preserves playback time and
redraws a paused scene. `tests/test_wireframe_logo_assets.py` covers the logo
crops, feathered edges, and the icons' ground.
`tests/test_wireframe_plate_tools.py` covers plate import, drift checks, and
poster rendering against a fake `agent-browser`.
`tests/test_wireframe_plate_inventory.py` checks that `PATCHED` names the
plates that the patches redraw or add. The pure panel and version checks live in
`tests/support/wireframe_checks.py`, tested by
`tests/test_wireframe_checks.py`.
