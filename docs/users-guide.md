# Users' guide

This guide is for readers who need to use the published sub-sites as they exist
today: operators, integrators, and other people who need the supported
workflows without changing the implementation. It covers the user-facing
surfaces that are currently documented in this repository, and the `pages`
commands operators use to deploy the site. Maintainer-only build and extension
guidance belongs in the [developers' guide](developers-guide.md).

## 1. Where to start

For any task, begin with the document that matches it:

Example: to verify a fresh checkout, start with
[Getting started](/episodic/docs/getting-started/) and expect the local site to
serve on `http://127.0.0.1:8080/episodic/`.

| Task                                               | Read                                               |
| -------------------------------------------------- | -------------------------------------------------- |
| Bring up a development checkout and verify it runs | [Getting started](/episodic/docs/getting-started/) |
| Understand the HTTP surface                        | [API reference](/episodic/docs/api/)               |
| Prepare source material for intake                 | [Workflow: content](/episodic/workflow/content/)   |
| Review evaluator output and guardrails             | [Workflow: quality](/episodic/workflow/quality/)   |
| Confirm hosting and deployment expectations        | [Hosting](/episodic/hosting/)                      |
| Check delivery progress                            | [Roadmap](/episodic/roadmap/)                      |

The companion site starts at [Episodic](/episodic/). Its available routes are
the overview and [why](/episodic/why/); the
[workflow](/episodic/workflow/), [content](/episodic/workflow/content/), [quality](/episodic/workflow/quality/),
and [audio](/episodic/workflow/audio/) sections; the
[architecture](/episodic/architecture/) and [interfaces](/episodic/interfaces/)
references; the
[documentation](/episodic/docs/), [getting-started](/episodic/docs/getting-started/),
and [API](/episodic/docs/api/) pages; plus the
[roadmap](/episodic/roadmap/), [contributing](/episodic/contributing/), and
[hosting](/episodic/hosting/) pages. The shared
[terms](/episodic/terms-of-use/), [privacy policy](/episodic/privacy-policy/),
and [code of conduct](/episodic/code-of-conduct/) complete the public route set.

For Python logging, start with [femtologging](/femtologging/) and its
[getting-started guide](/femtologging/getting-started/).

### Documentation search

The [documentation](/episodic/docs/) page provides search across the published
Episodic pages and the upstream documentation catalogue. Enter at least two
characters to show matching pages, sections, and upstream documents. The
category listing remains available when JavaScript or the search index is
unavailable.

### Documentation addresses

The reference library is at [/docs/](/docs/). Each project has a directory
there, and each section of its guide is a page in that directory, such as
[/docs/netsuke/introduction.html](/docs/netsuke/introduction.html).

These addresses replaced `/docs.html` and names such as
`/docs-netsuke-introduction.html`. The old addresses do not redirect. To update
a bookmark or an external link, open the project from the reference library and
copy the new address. If you maintain a site configuration, see
[Documentation addresses have moved](upgrading-to-0.2.0.md#documentation-addresses-have-moved).

## 2. Supported behaviour

The current checkout is useful for three things:

1. validating the service in a development environment,
2. exercising the implemented REST surface, and
3. reading the workflow, hosting, and roadmap documents that define the
   current contract.

The [API reference](/episodic/docs/api/) is the best summary of what the
application currently serves. The workflow pages explain the current content
and quality path in the order readers are expected to use it.

The [femtologging documentation](/femtologging/docs/) covers the published
0.2.0-beta1 pre-release, including logger configuration, handlers, structured
records and migration.

## 3. What is not here yet

Do not assume the following are available just because they are designed:

- audio delivery, preview, and export are still roadmap work,
- approval flows are not part of the current contract, and
- the system stops at the draft and evaluation surfaces documented above.

## 4. Weaver

Weaver's documentation begins at [/weaver/](/weaver/). Two pages answer most
first questions: [Install](/weaver/install/) for getting the tool, and
[Commands](/weaver/commands/) for what it does once installed.

### 4.1. Navigating the sub-site

The sidebar on the left is the navigation for the whole sub-site. The current
page is highlighted in it, and screen readers announce it as such.

Below 1024 pixels wide there is no room for a sidebar, so it becomes a drawer.
In that layout the sidebar is hidden and a square indigo button — the Weaver
mark — appears at the top left. Pressing it opens the navigation over the page.

The drawer closes four ways, and any of them will do:

- pressing the button again,
- pressing `Escape`,
- clicking or tapping the dimmed area beside the drawer, or
- following any link in it.

While the drawer is open, focus moves into it, so the next `Tab` moves through
the navigation rather than through the page behind it. Closing the drawer
restores focus to wherever it was before the drawer opened; if nothing in
particular held it, focus returns to the button that opened the drawer. The
same fallback applies if whatever held focus has since been removed from the
page or can no longer be focused.

The page behind the drawer does not scroll vertically while it is open, so
dismissing the drawer leaves the page at the same position rather than
somewhere further down. The drawer itself scrolls if the navigation is longer
than the screen.

### 4.2. Copying commands

The install page and the home page show commands with a **Copy** control beside
them. Pressing it puts that command on the clipboard, ready to paste into a
terminal.

There is no on-screen confirmation: the page does not change, and nothing is
announced. Pasting the command is the way to verify that the copy worked. A
browser may also refuse the clipboard on an insecure connection or without
permission, and that refusal is likewise silent.

### 4.3. Current and planned command surface

Weaver still has a prototype surface in the current checkout. These examples
work today:

- `weaver --capabilities`
- `weaver definitions get`
- `weaver act apply-patch`

`act apply-patch` consumes patch content from standard input.

The planned 0.1.0 surface is `weaver <resource> <verb> [FLAGS]`, with `--json`
as the machine switch. Selector-driven commands pass `weaver.selector.v1`
records through `--selectors -`; the daemon is per-user and local, using Unix
sockets by default and loopback-only TCP only for compatibility on non-Unix
systems. Shared mutation guarantees stay the same: parser and language-server
checks where they apply, stale-source refusal, Double-Lock verification, and
idempotent mutations.

Use the current examples until the planned commands ship. `patches apply` and
`symbols rename` remain target wording in the docs, not a promise about the
current binary.

## 5. Netsuke

Netsuke's documentation begins at [/netsuke/docs/](/netsuke/docs/); the home
page is [/netsuke/](/netsuke/).

### 5.1. Navigating the documentation

On screens 1024 pixels wide and up, the documentation and guides pages carry a
sidebar on the left. On a documentation page its entries are grouped under
"Introduction", "Core Concepts", and "Reference"; the current page is
highlighted and announced to screen readers as the current page, and its own
section anchors are listed indented beneath it. A search box sits above the
groups: enter at least two characters to search the documentation, and the
search lists matches to follow.

Below 1024 pixels wide, there is no room for the sidebar. On a documentation
page it is replaced by a bar at the top of the content holding a drop-down of
the documentation pages — choosing one navigates there — and the same search
box.

A guide page's sidebar instead lists that guide's sections under "On this page"
and a short set of "Helpful links", with no search box. Below 1024 pixels wide,
a guide has no sidebar or bar; its sections follow in reading order, and the
site-wide navigation bar is the way to other pages.

The site-wide navigation bar has its own menu button below 768 pixels wide.
Pressing it opens the menu; pressing it again, pressing `Escape`, or clicking
outside the menu closes it. This is the same mobile menu shared across the site.

### 5.2. Breadcrumbs

Every documentation, guide, and example page carries a breadcrumb trail above
its heading, showing the route from the section hub down to that page. The
final entry in the trail is the current page and is marked as such for
assistive technology; earlier entries are links back up the route, except that
an example page's category is shown as plain text.

### 5.3. Example pages

Each example page opens with three labels: the example's category (Basics, Web,
Media, Design, C / C++, or Docs), its level (Beginner or Intermediate), and
"Reviewed syntax", meaning the manifest has been checked against the shipped
example. Two buttons follow the labels: the first usually returns to the
examples hub, and the second points at the most relevant documentation page.
Below the manifest, the transcript of the build runs in a terminal-styled panel.

### 5.4. Keyboard and reading access

Code samples, wide reference tables, and the example panels are often wider
than a narrow screen and scroll sideways to show the rest of their content.
Each such region is a stop in the tab order: `Tab` moves focus to it, and once
it holds focus the left and right arrow keys scroll it. This is how a reader
using only a keyboard reaches the part of a command or table that has scrolled
out of view. Whether a given region scrolls, and so whether it is a tab stop,
depends on the window width; a narrow screen turns more regions into tab stops
than a wide one does.

A region that holds focus draws a pale ring just inside its own edge, visible
against the dark ground of a code block, so it is clear which region the arrow
keys will scroll.

A link inside a paragraph is underlined as well as coloured, so recognizing it
does not depend on colour alone. Links in the sidebar, in cards, and in the
footer columns sit outside running text and are not underlined; their position
identifies them instead.

The two navigation landmarks carry distinct names for assistive technology. A
screen reader's landmark list gives the site-wide bar as "Primary navigation",
so it is never confused with the sidebar beside it. The sidebar is named for
what it lists rather than for the page showing it: a documentation page's
sidebar is "Documentation pages", a guide's is "Page sections", and a preview
page's is "Preview pages". Section 5.1 describes what each one contains.

### 5.5. Responsive layout and actions

Several Netsuke controls adapt to narrower screens:

- Below 420 pixels wide on [/netsuke/](/netsuke/), the secondary hero proof
  pills (`.hm-proof-pill--wide`) hide while the third pill stays visible.
- Between 768 and 1023 pixels wide, the GitHub and Install action buttons in
  the navbar collapse to square icon-only buttons that keep visible, centred
  icons.
- Below 480 pixels wide on [/netsuke/install/](/netsuke/install/), the
  installation tabs (`.hm-install-tabs`) wrap into a 2x2 grid instead of
  scrolling sideways. Keyboard arrow navigation between tabs is unchanged.
- Below 460 pixels wide, the featured hero cards on
  [/netsuke/examples/](/netsuke/examples/) and
  [/netsuke/guides/](/netsuke/guides/) run full-bleed across the viewport.
  Full-width single-row cards across the Netsuke sub-site stay still on hover
  rather than lifting.
- On [/netsuke/examples/](/netsuke/examples/), the example contribution callout
  links to the upstream GitHub issue form
  (<https://github.com/leynos/netsuke/issues/new>) rather than an email address.
- On [/netsuke/design/](/netsuke/design/), the token download button links
  directly to
  [/netsuke/assets/himotoshi-tokens.json](/netsuke/assets/himotoshi-tokens.json).

### 5.6. Upgrading from v0.1.0-beta4

The Netsuke sub-site documents the published v0.1.0 release. Teams moving from
v0.1.0-beta4 should review six breaking changes: strict schema admission
requiring `netsuke_version: "1.0.0"`, stricter recipe scanning around path
markers, whole-manifest cycle checks through `order_only_deps`,
workspace-confined file-reading filters, automatic configuration discovery that
selects a user file before any system file without merging both, and trusted
Windows interpreter binding plus the `C:\Program Files\netsuke` MSI path. See
the upgrade checklist on [/netsuke/roadmap/](/netsuke/roadmap/) and the
security migration cards at
[/netsuke/docs/security/#moving-from-a-beta](/netsuke/docs/security/#moving-from-a-beta).

## 6. Cuprum

Cuprum's documentation begins at [/cuprum/](/cuprum/); its guided entry point is
[Getting started](/cuprum/getting-started/). The
[documentation landing page](/cuprum/docs/) links its
[guides](/cuprum/docs/guides/) and [API reference](/cuprum/docs/api/); readers
upgrading from 0.1.0 should start with the
[migration guide](/cuprum/docs/guides/migrate/). Beyond the documentation, the
sub-site carries [worked examples](/cuprum/examples/), an
[internals](/cuprum/internals/) page with a
[Rust extension preview](/cuprum/internals/rust-extension/), a
[roadmap](/cuprum/roadmap/), and the [Setwork](/cuprum/setwork/) preview.

The sub-site documents Cuprum 0.2.0-beta3, installed with
`pip install cuprum==0.2.0b3`. Every code sample was run against that release
before publication, and each panel's footer names it. Where the site's
navigation would otherwise overflow a narrow window, it degrades to a
drop-down: the documentation's own navigation becomes a `<details>` drop-down
below 64rem wide, and a long page's in-page route map becomes a drop-down below
80rem wide. Above those widths, both render as the fuller strip or rail
described above for the equivalent Netsuke and Weaver surfaces.

### 6.1. The main home page's Libraries group

The df12 Productions home page carries a short Libraries list beneath its
product grid. It links to these sub-sites:

- [femtologging](/femtologging/)
- [Cuprum](/cuprum/)
- [rstest-bdd](/rstest-bdd/)
- [wireframe](/wireframe/)
- [pgtestkit](/pgtestkit/)

## 7. rstest-bdd

rstest-bdd's site begins at [/rstest-bdd/](/rstest-bdd/), where the lantern
picnic's eight chapters introduce each idea beside the code for it. Its guided
entry point is [Getting started](/rstest-bdd/getting-started/), which takes a
reader from three dev-dependencies to a passing scenario and a deliberate
failure. The [pattern book](/rstest-bdd/guides/) holds seven short guides, from
writing feature files to migrating to 0.6, each ending at the matching section
of the full user's guide in the df12 reference library. The sub-site also
carries a [harnesses](/rstest-bdd/harnesses/) page, a
[comparison with cucumber-rs](/rstest-bdd/compare/), and a
[roadmap](/rstest-bdd/roadmap/).

The sub-site documents rstest-bdd 0.6.1. The
[upgrade guide](/rstest-bdd/guides/migrate-to-0-6/#patch-upgrade) covers the
matching harness and macro versions, literal Outline tokens, and doc string
changes.

Every code panel that names a file comes from a package that compiles and runs
against that release from crates.io. The transcripts show its output. Where the
release and its documentation disagree, the pages say what the release does.

## 8. femtologging

Start at [femtologging](/femtologging/) or follow
[Getting started](/femtologging/getting-started/) to emit a first record.
[Docs](/femtologging/docs/) links to the task guides and the API reference. The
main navigation also leads to these pages.

- [Examples](/femtologging/examples/)
- [Architecture](/femtologging/architecture/)
- [Compatibility](/femtologging/compatibility/)
- [Roadmap](/femtologging/roadmap/)

The site documents 0.2.0-beta1, published as a pre-release on PyPI. Installers
skip pre-releases by default, so pin `femtologging==0.2.0b1`. Wheels cover
CPython 3.12–3.14 on glibc Linux x86-64 and AArch64, macOS Intel and Apple
silicon, and Windows x86-64. For other targets, consult the
[platform matrix](/femtologging/compatibility/#platform) and follow the
[source-build instructions](/femtologging/getting-started/#install) for the
`v0.2.0-beta1` tag. Those instructions require Python 3.12 or later and the
Rust toolchain.

Below 460px, code, output and API signature panels extend to both viewport
edges. Long code and signatures scroll within their panels. To move from 0.1,
read the [migration guide](/femtologging/docs/guides/migration/) before
updating application code or configuration.

For implementation detail rather than usage guidance, switch to the
[developers' guide](developers-guide.md) or the
[df12 Pages App Design](df12-pages-app-design.md).

## 8. Wireframe

Wireframe's documentation begins at [/wireframe/](/wireframe/). It is for
developers building a binary protocol server or client in Rust with the
wireframe library. The site documents wireframe 0.4.0-alpha1, which is not yet
published, and its claims are checked against that alpha's source.

### 8.1. Where to start

[Getting started](/wireframe/getting-started/) takes a reader from a Cargo
dependency to a first server running end to end. The
[guides index](/wireframe/guides/) lists the topic guides, covering routing,
codecs, middleware, streaming, large messages, the client, testing, and
production use. The [architecture](/wireframe/architecture/) page describes the
stack, layer by layer.

### 8.2. Working examples

Every working example is cut from a Cargo package in
`templates/wireframe/samples/`, so the code on a page is code that compiles and
runs. Each panel names its source file, and where it shows only part of that
file, it shows the lines between a named anchor. Illustrations of an API's
shape are labelled as illustrations and are not drawn from that package.

Maintainers can compile and run the package with `make wireframe-samples`. The
package pins `wireframe = "=0.4.0-alpha1"`, so the target requires that release
to be published.

### 8.3. Plate playback

Each illustration is a Three.js scene with a poster image and a caption. The
header's **Static / Animate** toggle sets the mode for the current tab. Choose
**Static** to show the posters and stop the journey rail. Choose **Animate** to
play illustrations and run the rail. Before you choose a mode, the site follows
your browser's motion setting.

- When illustrations play automatically, the hero loads with the page and
  other plates start near the viewport. Hover over a plate or focus its **Pause
  illustration** button to reveal the control in its top-right corner. On
  touchscreens the button stays visible. Use **Resume illustration** to
  continue. An off-screen plate stops drawing.
- Under reduced motion, every plate shows its poster with a **Play
  illustration** button. Pressing it plays that plate alone, and a **Show
  still** button returns it to the poster. Scroll-linked movement does not run
  under reduced motion, even after Play.
- Without script, the poster and caption are the whole plate. Where the browser
  has no WebGL 2 support or the scene fails to load, the poster stays and the
  plate says "Live illustration unavailable; showing the still."

### 8.4. Copying code

Each code panel has a Copy button in its bar. Its label reports the outcome and
returns to "Copy" after two seconds:

- "Copied" means the panel's text is on the clipboard.
- "Copy failed" means the browser refused the write.
- "Copy unavailable" means the page has no clipboard, as on an insecure
  connection.

Command panels leave out their `$` prompts, so a copied command can be pasted
and run as it stands. The outcome is also announced to screen readers. Without
script, the code is still selectable text in a region that a keyboard can reach.

### 8.5. Release status

Wireframe 0.4.0-alpha1 is targeted for release on 2 December 2026. It is not
yet published, so the pages describe that date as a target. Links to the
library's source and API reference point at the `v0.4.0-alpha1` tag and at
docs.rs, and they resolve once the release exists.

## 9. pgtestkit

pgtestkit's site is one page, at [/pgtestkit/](/pgtestkit/). It is for Rust
developers whose tests need a real PostgreSQL server. The quick start takes a
project to a passing test in four steps, and five examples cover template
databases, a shared server, plain Rust, Tokio, and Diesel. Choose an example
with the buttons above it.

The users' guide is part of the main site, beginning at
[its introduction](/docs/pg-embedded/introduction.html). Its addresses sit under
`/docs/pg-embedded/`, after the library's former name, `pg-embed-setup-unpriv`.

## 10. Deploying the site

Operators deploy the site with four `pages` commands, which read their
credentials and settings from `~/.config/df12-www/config.toml` (or the file
named by `--config-path` or `DF12_CONFIG_FILE`):

| Command           | What it does                                                                 |
| ----------------- | ---------------------------------------------------------------------------- |
| `pages preflight` | Checks the deploy credentials with the services that issued them, and stops. |
| `pages init`      | Checks the credentials, then initializes the OpenTofu backend and providers. |
| `pages plan`      | Checks the credentials, then writes an OpenTofu plan.                        |
| `pages apply`     | Checks the credentials, then applies a plan or the configuration.            |

The check asks Scaleway about the Scaleway keys the deploy uses and Cloudflare
about its API token, before the state bucket or OpenTofu is touched:

- An expired, disabled, or refused credential stops the command with one
  `error:` line and exit status 1, and is not saved to `config.toml`. Replace
  it and run the command again.
- A credential that expires within 30 days only warns, as does one whose
  expiry or status cannot be read, and one whose issuer cannot be reached,
  rate-limits the check, or fails. The command goes on.
- `--no-preflight` on `init`, `plan`, or `apply` skips the check, for example
  without network access to the issuers' APIs. Nothing is checked then, so the
  credentials are saved as given, as they were before 0.2.0.

The Cloudflare token needs Zone → DNS → Edit, Zone → Cache Purge → Purge, and
Zone → Zone → Read. See the deployment guide's
[credential pre-flight](deploy.md#credential-pre-flight) section for the full
procedure, and [Upgrading to 0.2.0](upgrading-to-0.2.0.md) for what changed for
existing deploys.
