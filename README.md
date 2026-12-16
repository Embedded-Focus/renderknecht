<div align="center">

<img src="assets/renderknecht_logo.png" alt="Renderknecht" width="260">

# Renderknecht

*Render Markdown files into polished PDFs and standalone HTML pages.*

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![CI](https://github.com/Embedded-Focus/renderknecht/actions/workflows/ci.yml/badge.svg)](https://github.com/Embedded-Focus/renderknecht/actions/workflows/ci.yml)
[![Security](https://github.com/Embedded-Focus/renderknecht/actions/workflows/security.yml/badge.svg)](https://github.com/Embedded-Focus/renderknecht/actions/workflows/security.yml)
[![Dependabot](https://img.shields.io/badge/dependabot-enabled-025e8c?logo=dependabot)](https://github.com/Embedded-Focus/renderknecht/security/dependabot)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Flask](https://img.shields.io/badge/Flask-web%20UI-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![Pandoc](https://img.shields.io/badge/Pandoc-renderer-2F7BBF)](https://pandoc.org/)
[![Podman](https://img.shields.io/badge/Podman-supported-892CA0?logo=podman&logoColor=white)](https://podman.io/)
[![uv](https://img.shields.io/badge/uv-supported-DE5FE9)](https://docs.astral.sh/uv/)
[![Last commit](https://img.shields.io/github/last-commit/Embedded-Focus/renderknecht?logo=github)](https://github.com/Embedded-Focus/renderknecht/commits/main)

**[Quick Start](#quick-start)** ·
**[PDF Backends](#pdf-backends)** ·
**[HTML Export](#html-export)** ·
**[Per-user Resources](#per-user-resources)** ·
**[Markdown Front Matter](#markdown-front-matter)** ·
**[Diagrams](#diagrams)** ·
**[Container Stack](#container-stack-hedgedoc--renderknecht)** ·
**[Resource Overrides](#advanced-resource-overrides)** ·
**[Future Work](#future-work)**

</div>

Renders Markdown files into PDFs via [pandoc](https://pandoc.org/), with a
choice of two PDF backends: the [eisvogel](https://github.com/Wandmalfarbe/pandoc-latex-template)
LaTeX template (default) or [WeasyPrint](https://weasyprint.org/) with a print
stylesheet, see [PDF backends](#pdf-backends).
The `--format html` option produces a standalone HTML page instead, see
[HTML export](#html-export).

All tooling (pandoc, LaTeX, graphviz, and Chromium for Mermaid) runs inside a
container. You need nothing on your machine beyond podman.

## Quick start

**1. Build the image** (once):

```sh
make build              # uses podman by default
make build RUNTIME=docker  # use Docker instead
```

**2. Install** (gets both `renderknecht` and `renderknecht-wrapper`):

```sh
uv tool install -e .
```

**3. Render**:

```sh
renderknecht-wrapper < input.md > output.pdf
```

The default output format is PDF. Pass `--format html` for a standalone HTML
page instead:

```sh
renderknecht-wrapper --format html < report.md > report.html
```

The wrapper always mounts the **current working directory** read-only into the
container (`/work`), so relative image references in the Markdown resolve
correctly as long as the images live alongside the input file:

```sh
cd /my/project
renderknecht-wrapper < report.md > report.pdf   # images in /my/project/ work
renderknecht-wrapper --format html < report.md > report.html
```

Write the exported HTML file next to the source document. Relative image
references resolve through the browser against the HTML file's location, so
moving the HTML file breaks them unless the referenced assets keep the same
relative layout. The generated page needs no network access: styles and
diagrams are embedded in the file.

Try the [rendering reference](examples/rendering-reference.md) from the
repository root:

```sh
renderknecht-wrapper < examples/rendering-reference.md > reference.pdf
```

## PDF backends

Two backends make PDFs. Both read the same Markdown, run the same diagram
renderers, and keep citations and cross-references. They differ in how they
typeset the page.

The LaTeX backend is optional. pandoc writes LaTeX, and XeTeX prints it
with the eisvogel template. Use it for documents that need a cover page, a
watermark, raw TeX, custom LaTeX environments, sheets of another size, or
advanced math.

WeasyPrint is the default PDF backend. pandoc writes HTML, and WeasyPrint prints
it on A4 pages with a dedicated print stylesheet. A PDF from this backend
has a title block, page numbers, a table of contents with page references,
PDF bookmarks, links, citations, figures, tables, and code, and states its
PDF/A-3b conformance. Mermaid diagrams print as vector graphics: the
renderer asks the Mermaid CLI for SVG with HTML labels off, so WeasyPrint
draws the labels itself. A diagram whose SVG still carries an HTML label
falls back to a PNG at print resolution, because WeasyPrint drops labels
inside `foreignObject` elements. GraphViz and PlantUML diagrams keep their
SVG.

With `crossref` in `pandoc-options`, references such as `@fig:example` link
to the figure labeled `{#fig:example}` in the PDF. Other references resolved
by pandoc-crossref, such as table references, also become links.

The WeasyPrint backend does not render raw TeX, the eisvogel layout options,
PDF-only image assets, or math. pandoc writes math as MathML, and
WeasyPrint does not lay MathML out. Render such documents with the LaTeX
backend.

Choose the backend for one render with the flag:

```sh
renderknecht-wrapper --pdf-backend weasyprint < input.md > output.pdf
```

Render the same [reference document](examples/rendering-reference.md) with
both PDF backends and the HTML exporter to compare the layouts:

```sh
make build-latex
RENDERKNECHT_IMAGE=renderknecht:latex renderknecht-wrapper --pdf-backend latex \
    < examples/rendering-reference.md > reference-latex.pdf
renderknecht-wrapper --pdf-backend weasyprint < examples/rendering-reference.md > reference-weasyprint.pdf
renderknecht-wrapper --format html < examples/rendering-reference.md > reference.html
```

The WeasyPrint backend also carries premium layout components: callouts,
KPI grids, formula strips, columns, floating sidebars,
signature blocks, cover-bottom blocks, page breaks, and landscape
sections. It also offers a dedicated title page: set `titlepage: true` in
the front matter to print the front-matter title, subtitle, authors,
and date on a cover page of its own, without a footer. The [premium
component example](examples/premium-components.md) shows every component
with original content. The example names its own cover logo, and a
relative logo path resolves against the working directory of the render,
so the documented render runs from `examples/`:

```sh
cd examples
renderknecht-wrapper --pdf-backend weasyprint \
    < premium-components.md > premium-components.pdf
cd ..
```

A document from the premium reference tool needs a small syntax
migration. The [migration guide](examples/migrate-to-premium.md) maps
each pattern of that tool to the renderknecht syntax and explains the
differences of the web route.

Or choose it for every render with the environment:

```sh
PDF_BACKEND=weasyprint renderknecht-wrapper < input.md > output.pdf
```

The flag wins over the environment variable. The default backend is WeasyPrint.
`--pdf-backend` only applies to PDF output; a render rejects it together
with `--format html`.

The WeasyPrint backend writes PDF/A-3b, an archiving variant that carries an
sRGB output intent and XMP metadata next to the usual PDF info fields, so
the file states its own conformance. Plain PDF 1.7 stays available:

```sh
renderknecht-wrapper --pdf-variant none < input.md > output.pdf
```

`--pdf-variant` only applies to the WeasyPrint backend and to PDF output.

### Installing the WeasyPrint backend

The standard image built by `make build` includes WeasyPrint without
TeX Live, Eisvogel, or the LaTeX filter.
For local renders outside the container, install the optional extra:

```sh
uv tool install --with weasyprint renderknecht -e .
# or
pip install 'renderknecht[weasyprint]'
```

WeasyPrint needs the Pango libraries of the operating system. On Debian and
Ubuntu, install `libpango-1.0-0` and `libpangoft2-1.0-0`.

A render with a missing dependency stops with a message that names the
extra. Nothing else changes for LaTeX and HTML renders.

### The typeface of the WeasyPrint PDFs

The print stylesheet sets Raleway for body text and headings. Both container
images ship the font, so the PDFs look the same in the standard image and in
the slim image. The font carries the SIL Open Font License 1.1, which allows
redistribution; the license text sits next to the font files in the image and
in `docker/fonts/raleway-OFL.txt` in this repository.

A local render outside the container uses Raleway when the operating system
provides it. Without the font, the render falls back to Liberation Sans and
keeps the layout. Code stays in the packaged monospace font of the image in
every environment.

### Paragraph alignment in WeasyPrint PDFs

Regular paragraphs align along both margins and hyphenate automatically.
Set `paragraph-alignment: left` in the document front matter for left
alignment. You can also set a default in `preamble.yaml`. The CLI and web
service both accept the setting.

Both settings enable automatic hyphenation when a dictionary is available.
Set `lang` to the document language, for example `de-AT` for Austrian
German. If you omit `lang`, the PDF uses US English for hyphenation.

### The footer logo of the WeasyPrint PDFs

The WeasyPrint print path draws an optional company logo at the center of
the footer, between the running title and the page number. Put a
self-contained SVG file at `$XDG_CONFIG_HOME/renderknecht/footer-logo.svg`,
or drop it into the resources directory that a container deployment mounts.
The stylesheet caps the logo at 6 mm height and 30 mm width and keeps its
aspect ratio; without the file, the center position stays empty.

The logo is a deployment asset, not document content. Every render of one
deployment shares the same file, and a web pad cannot name a logo of its
own. The print path embeds the file as a data URL, so the
artwork stays vector in the PDF and the web asset policy stays untouched.
The cover prints the same logo above the date when the preamble names no
cover logo of its own (see "Operator branding for the WeasyPrint PDFs").

A local document can reuse its own cover artwork in the footer with
`footer-logo: true`, or remove the running footer logo with
`footer-logo: false` (see "Cover settings in a local document"). Without
the key, the footer shows this operator-installed logo.

### The cover page of the WeasyPrint PDFs

A document prints a dedicated cover page when one source asks for it. The
cover carries the title, the subtitle, the authors, and the date, and it
prints no footer. Without a cover request, the document keeps the inline
title block on the first page. The sources are, from strongest to weakest:

1. `titlepage: true` or `titlepage: false` in the document front matter.
2. `titlepage: true` or `titlepage: false` in the operator's custom
   preamble.
3. The legacy `::: title-page` block in the document body.

An explicit `false` at the first two levels suppresses the cover, so a
document can opt out of an operator default, and an operator can opt out
of the legacy block. The switch accepts a YAML Boolean only. A document
that carries the legacy block and an explicit `false` gets no cover, and
the block leaves the page either way, so at most one cover prints.

The bundled preamble carries `titlepage: true` for the LaTeX backend. The
WeasyPrint backend treats that bundled value as unset, so existing PDFs
keep their page count. A custom preamble changes the default for the
WeasyPrint backend.

### Operator branding for the WeasyPrint PDFs

The LaTeX cover keys of the preamble also brand the WeasyPrint PDFs. Put
the keys into your `~/.config/renderknecht/preamble.yaml`:

```yaml
titlepage: true
titlepage-color: "0a1a2f"
titlepage-rule-color: "00b4d8"
titlepage-text-color: "ffffff"
titlepage-logo: logo.pdf
weasyprint-brand:
  accent: "0055ff"
  link: "0077aa"
  tint: "eef7ff"
```

The colors are six hexadecimal digits with an optional leading `#`. A
missing or invalid color keeps the shipped color for that property.

`titlepage-color` fills the cover page, `titlepage-rule-color` colors the
rule above the title group, and `titlepage-text-color` colors the cover
text. `titlepage-logo` names the logo of the cover. The path can point to
an SVG file directly, or to a PDF file. For a PDF file, the print path
looks for the sibling SVG with the same base name
(`logo.pdf` to `logo.svg`), because
the LaTeX cover prints the PDF and the print path needs the SVG. A
relative path resolves against the directory of the preamble. When no
cover SVG is available, the cover prints the footer logo.

`weasyprint-brand` recolors the body of the WeasyPrint PDFs. `accent`
colors the accent marks: the rules above headings, the quote bars, the
KPI edges, and the pull quotes. `link` colors the body links. `tint`
fills the tinted backgrounds: the code panels, the quotes, and the zebra
table rows. Mermaid diagram colors and code colors stay outside this
mapping.

The branding keys are operator settings, with one exception: a local
document can set its own cover formatting and its own `weasyprint-brand`
body palette (see the next section). A web pad cannot set a body brand
color, and a web pad cannot select a logo or pass CSS to the template.

### Cover settings in a local document

A local Markdown document can set its WeasyPrint cover colors and logo
in the leading YAML front matter. The command line reads these keys; the
web service ignores them and uses its operator configuration. Example:

```yaml
---
title: Quartalsbericht
titlepage: true
titlepage-color: "0a1a2f"
titlepage-rule-color: "00b4d8"
titlepage-text-color: "ffffff"
titlepage-logo: honeytreelabs_WIP.pdf
footer-logo: true
weasyprint-brand:
  accent: "00b4d8"
  link: "0077aa"
  tint: "eef7ff"
---
```

Run the render from the directory that holds the Markdown file and the
logo files. The wrapper mounts that directory into the container, so a
relative logo path resolves there:

```sh
cd path/to/your/document
renderknecht-wrapper < report.md > report.pdf
```

Each key is resolved on its own. A usable document value wins over the
operator's custom preamble. A missing or invalid document value falls
back to the operator's setting, and then to the shipped color.

`weasyprint-brand` follows the same rule, per key: a local document can
recolor its own body (accent marks, links, tinted backgrounds) in the
front matter, which makes a document self-contained when no operator
preamble exists. Each key a document leaves out falls back to the
operator's palette, and then to the shipped color.

`titlepage-logo` accepts an SVG file directly, or a PDF file. For a PDF
file, the print path uses the sibling SVG with the same base name
(`honeytreelabs_WIP.pdf` to `honeytreelabs_WIP.svg`), because the LaTeX
cover prints the PDF and the print path needs the SVG. Keep the SVG next
to the PDF. A relative path resolves against the working directory of
the render. When no cover artwork is usable, the cover prints the
footer logo.

`footer-logo: true` reuses the resolved cover artwork in the running
footer. This works even when the document sets `titlepage: false` or
asks for no cover. When no cover artwork is usable, the footer shows
the operator's footer logo. `footer-logo: false` removes the logo from
the running footer. The cover keeps its own logo in that case. Without
the key, the footer keeps the current behavior. The switch applies to
WeasyPrint only.

These settings work on the local command line. A pad in the web service
cannot set them. The web service uses its operator configuration for
colors, logos, and the footer.

### Branding in the web service

The web service reads the same resource directory as the wrapper. Mount
your resource directory read-only into the renderknecht container, and
set `RESOURCES_DIR` in a Compose override file:

```yaml
# compose.override.yaml
services:
  renderknecht:
    environment:
      RESOURCES_DIR: /resources
    volumes:
      - ./renderknecht-resources:/resources:ro
```

Put `preamble.yaml`, the logo files, and the optional `footer-logo.svg`
into `./renderknecht-resources/`. The web worker keeps its asset policy:
a pad loads images from the uploads volume only, and the logos and colors
come from the mounted directory. A pad can request or suppress a cover
with `titlepage` in its front matter, but it cannot brand the render.

### Premium layout components of the WeasyPrint PDFs

Beyond the shared elements, the WeasyPrint backend renders premium layout
components from named Pandoc fenced divs: callouts (`note`, `tip`,
`warning`, `danger`, `error`), `lead`, `pullquote`, `highlight`,
`highlight-accent`, `sidebar`, `caption`, `fineprint`, `kpi-grid`,
`formula`, `columns`, `columns-outer`, `title-page`,
`cover-bottom`, and `signature`. The profile blocks of the premium
reference tool (`kandidat`, `kandidat-team`) are no longer components; a
document that carries one shows its content as ordinary Markdown. Comment
markers add page breaks
(`<!-- pagebreak -->`) and landscape sections (`<!-- landscape -->`,
`<!-- landscape-start -->` / `<!-- landscape-end -->`) in CLI renders.
The front-matter key `mermaid-brand: true` renders Mermaid diagrams in the
print palette.

The components are print-only: the LaTeX backend and the HTML export show
their content in plain form. The `title-page` block is the legacy way to
ask for a cover; the `titlepage` switch (see "The cover page of the
WeasyPrint PDFs") decides, and an explicit `false` wins over the block.
The web render supports the fenced divs but
not the comment markers, because raw HTML never passes the web route; it
also strips div and span attributes that a pad carries. The [premium
component example](examples/premium-components.md) demonstrates every
component, and the [migration guide](examples/migrate-to-premium.md) maps
the syntax patterns of the premium reference tool to this syntax.

### Installing the optional LaTeX backend

Build the image that carries both backends and select LaTeX explicitly.

```sh
make build-latex                  # use RUNTIME=docker if needed
RENDERKNECHT_IMAGE=renderknecht:latex renderknecht-wrapper \
    --pdf-backend latex < input.md > output.pdf
```

For local LaTeX renders, install `renderknecht[latex]`, a supported TeX
engine, and the Eisvogel template in Pandoc's data directory. Install the
LaTeX packages that your documents require. The container target
`runtime-latex` includes the tested toolchain. The existing
`runtime-weasyprint` target remains an alias for the TeX-free build path.

### Asset rules of the WeasyPrint backend

A WeasyPrint render loads local images only. The CLI render resolves
relative paths against the working directory (`WORK_DIR` in the container),
like the LaTeX backend does. A remote image (`https://...`) prints as a
missing image in both backends.

In the web service, the rules are stricter, because a pad is untrusted
input:

- A WeasyPrint render loads images from the HedgeDoc uploads volume only.
  The worker rewrites the upload URLs that HedgeDoc emits
  (`https://<host>/uploads/<name>` and `/uploads/<name>`) into that volume,
  and the render refuses a reference that escapes it, through `..` or
  through a symlink. Remote fetches are denied.
- The render runs in a separate worker process with a time limit and a
  memory limit. See [Resource overrides](#advanced-resource-overrides) for
  the limit settings.
- Only the front-matter keys the print path supports reach pandoc: the
  title block, the language, inline citation data, and the `pandoc-options`
  switches. They travel in a metadata file of the renderer's own, and the
  render does not parse YAML metadata blocks out of the pad, so metadata
  cannot hide in the document body either. A pad cannot name a file through
  `bibliography` or `csl`, or carry LaTeX through `header-includes`.
- The render passes the pad to pandoc without its own markup: raw HTML,
  raw attribute blocks, raw TeX and pandoc's native `div` and `span`
  elements from HTML tags all print as literal text, with real pandoc
  output as the proof.
- No diagram tool runs on this route. The route cannot restrict what the
  diagram programs read or fetch: GraphViz reads files that the diagram
  names, Mermaid's Chromium fetches URLs that a node label embeds, and the
  PlantUML server follows `!include` directives. Every diagram block
  becomes a visible note in the PDF, and the worker logs the skip. Render
  documents with diagrams from the command line.
- The render writes its one temporary file, the approved-metadata file,
  into a per-job directory that the web service owns and deletes, even
  when it kills a timed-out render.

## HTML export

The HTML export turns a Markdown document into a standalone HTML5 page styled
with the vendored [github-markdown-css](https://github.com/sindresorhus/github-markdown-css).
The reading column is centered. By default, its maximum width is 1280
pixels, the page container width of GitHub. Wide tables and long code
blocks scroll. The page renders offline, without CDN, fonts or JavaScript.

A document picks its color theme with the `theme` front-matter key:

```yaml
---
theme: system   # light, dark or system (default)
---
```

- `system` follows the browser's light/dark preference. Mermaid diagrams are
  rendered once per palette and the browser picks between them.
- `light` and `dark` pin the page to one palette.

A document sets the maximum width of the reading column with the
`content-width` front-matter key:

```yaml
---
content-width: 60em   # 1280px (default), 900, 60em, 80ch, 90%, none, ...
---
```

A number without a unit is a width in pixels. A width with a unit uses one of
`px`, `em`, `rem`, `ch`, `vw` or `%`. `none` removes the maximum width, so the
column fills the window. A window that is narrower than the maximum width
makes the column narrower too. Any other value stops the export with an
error.

Mermaid labels in the HTML export use Arial. The renderer measures each
label with Liberation Sans, which has the same character widths, so the
label fits into its box in the browser. A reader without Arial or Liberation
Sans gets the default sans-serif font of the browser, and a long label can
lose its last characters. A `fontFamily` in a Mermaid directive of the
document wins over the default and has the same risk.

Diagrams and their captions are centered in the column. A Mermaid diagram
keeps the size at which Mermaid drew it, so its labels match the size of the
page text. It does not grow with a wider column. In a column that is
narrower than the diagram, the diagram gets smaller. To make one diagram
fill the column, give it a width, for example
`` ```mermaid [Caption|width=100%] ``.

A document picks the drawing style of the Mermaid diagrams with the
`mermaid-look` front-matter key:

```yaml
---
mermaid-look: classic   # classic (default) or neo
---
```

`classic` draws the diagrams with Mermaid's classic look and the `default` and
`dark` themes. `neo` uses Mermaid's newer neo look with its matching `neo` and
`neo-dark` themes. Mermaid applies the neo look unevenly: flowcharts, class
and state diagrams get gradient borders and shadows, but sequence diagrams
only get rounder corners and look almost classic. A single diagram can still
choose its own look with a directive, for example
`%%{init: {"look": "neo"}}%%`. The PDF export ignores `mermaid-look`.

To set a default for all your documents, put `theme`, `mermaid-look` and
`content-width` in your `~/.config/renderknecht/preamble.yaml`. The
document's own keys win. A document without any front matter gets the
preamble too.

GraphViz and PlantUML diagrams keep their own baked-in colors and read best on
a light page. The HTML export renders Mermaid diagrams as SVG on a transparent
background, so the page color shows through; the PDF export keeps its PDF
output. Code blocks get the GitHub code colors of the active theme. A block
needs a language name after the fence, for example `` ```lua ``. LaTeX-specific
front matter (header includes, fonts, title pages) does not apply to HTML and
is ignored.

## Per-user resources

Place custom resources in `~/.config/renderknecht/` (respects `$XDG_CONFIG_HOME`).
The wrapper mounts that directory read-only into the container automatically.

```
~/.config/renderknecht/
├── preamble.yaml   # front-matter defaults and operator branding
├── authors.yaml    # short name → display name mapping
├── footer-logo.svg # optional SVG logo in the running footer
└── logo.pdf        # cover logo, referenced via titlepage-logo
```

Any file present there takes priority over the bundled defaults. A
`titlepage-logo` that names a PDF needs a sibling SVG with the same base
name for the WeasyPrint cover (see "Operator branding for the WeasyPrint
PDFs").

## Markdown front matter

Renderknecht merges the default preamble with the document's YAML front matter.
The document always wins over preamble defaults. A document without front
matter gets the preamble alone. Example:

```yaml
---
title: My Document
author:
  - rainer
date: 2026-03-06
---
```

Authors listed in `authors.yaml` are expanded to their full display names automatically.

The shared cover switch is one document setting that works on both PDF
backends. Put `titlepage: true` or `titlepage: false` into the front
matter to print or suppress a cover page. The LaTeX cover keys
(`titlepage-logo`, `titlepage-color`, and the rest) are preamble and
LaTeX settings; the WeasyPrint print path reads them from the operator's
preamble only (see "Operator branding for the WeasyPrint PDFs").

### Citation links

Renderknecht enables Pandoc's `link-citations` metadata by default. Citation markers
such as `[1]` therefore link to the matching bibliography entry, while URLs printed
by the bibliography style remain external links. A document can disable the internal
citation links in its front matter:

```yaml
---
link-citations: false
---
```

### Bibliography heading

Renderknecht derives the generated bibliography heading from the document language.
German language tags such as `lang: de`, `lang: de-AT`, or `lang: de-DE` produce
`Literaturverzeichnis`; documents without a German language tag retain `References`.
Set Pandoc's `reference-section-title` metadata to use a custom heading:

```yaml
---
reference-section-title: Quellen und Literatur
---
```

### Boxes and wide tables

Five marked-up blocks work in every document, and nothing is needed in front
matter to get them:

| Mark-up in the document | What it becomes |
|-------------------------|-----------------|
| `::: info` | cyan box |
| `::: warning` | orange box |
| `::: error` | red box |
| `::: box` | plain tcolorbox, own frame only |
| `::: landscapepage` | landscape page, one table per sheet |
| `::: a3page`, `::: a4page`, `::: a5page`, `::: b5page`, `::: letterpage` | sheet of that paper size |

`landscapepage` is the one to reach for when a table runs past the text block.
It puts the table on a page of its own and back to portrait afterwards.
`pdflscape` rotates the page. The sheet also gets a head and a foot that
match the portrait pages: title, date, author, and page number. It reads
like the rest of the document.

The boxes live in `src/renderknecht/resources/preamble.yaml`. A document
that carries them in its own front matter is not wrong, only redundant.
The driver merges `header-includes` entries with the preamble's list and
drops exact duplicates, so each LaTeX definition runs once. Two copies
without that merge stop the build with an "already defined" error.

`landscapepage` is different: the driver adds it, not the preamble file. A
preamble loaded through `PREAMBLE_YAML`, `RESOURCES_DIR`, or
`~/.config/renderknecht/` can replace everything else in the bundled file.
A landscape feature that this file drops is a feature documents lose
without warning. The sheet sizes work the same way, and the bundled
preamble carries a copy of that definition too. The driver checks the
definitions per size, so a document that defines `a3page` itself still
gets the rest of the family.

The environment classes are merged the same way, per environment. A document
that adds a class of its own keeps the classes above:

```yaml
---
pandoc-latex-environment:
  hint: [hint]
---
```

The landscape definition is guarded, so a document that predates this change
and defines `landscapepage` itself still renders. Its copy is inert and can go.

### Sheets of another size

A diagram or a table that does not fit A4 can sit on a bigger sheet. Mark the
block with one of the five sizes:

```markdown
::: a3page

![Deployment diagram](diagram.png){ width=100% }

:::
```

The text block grows with the sheet, and the head and foot follow. Each sheet
records the paper and the layout it starts from and writes them back at its
end, so a document that sets `papersize:` in its front matter keeps its own
paper, and a sheet inside another sheet hands the outer sheet its size back. Sizes outside the
family are not available as divs; use `papersize:` there.

The environments nest. Put `landscapepage` inside a bigger sheet when a wide
table needs both the room and the turn:

```markdown
::: a3page

::: landscapepage

| Column A | Column B | Column C | Column D |
|----------|----------|----------|----------|
| ...      | ...      | ...      | ...      |

:::

:::
```

## Special characters in the text

Renderknecht makes the PDF with XeTeX. XeTeX is a typesetting engine that reads
Unicode text directly. A document can use characters such as `e⁻`, `10⁶`, or
`H₂O` without extra setup. These characters are common in physics and chemistry
text.

Earlier renders went through pdfLaTeX. pdfLaTeX reads characters through tables,
and the tables do not carry the superscript and subscript family. A document with
`e⁻` stopped with this error:

```
! LaTeX Error: Unicode character ⁻ (U+207B) not set up for use with LaTeX.
```

The renderer sets `mainfont: Source Sans Pro` when the document sets no main
font. Eisvogel, the LaTeX template, would otherwise load a font package that
Debian does not ship. A document that sets `mainfont` itself keeps its font.

To render with pdfLaTeX again, set `PDF_ENGINE=pdflatex` inside the container.
The renderer then maps the superscript and subscript characters to LaTeX
commands. A preamble or a document that loads `newunicodechar` keeps its own
mappings, and the renderer stays out.

## Pinned versions

`Dockerfile.renderknecht` fixes every part of the toolchain. The base image is
Debian trixie at an image digest, and all apt packages come from one Debian
snapshot date. Each download carries a version and a SHA-256 checksum. The build
checks the checksum before it installs the download, and it stops when a checksum
does not match.

| Part | Pin | How |
|------|-----|-----|
| Base image | `debian:trixie-slim` | image digest in the `FROM` line |
| apt packages | one snapshot date | `SNAPSHOT_DATE` |
| graphviz, librsvg, python3 | exact versions | version suffix on each package |
| uv | 0.13.10 | `UV_VERSION`, `UV_SHA256` |
| pandoc | 3.14 | `PANDOC_VERSION`, `PANDOC_SHA256` |
| pandoc-crossref | 0.3.26b | `PANDOC_CROSSREF_VERSION`, `PANDOC_CROSSREF_SHA256` |
| Eisvogel template | 3.5.1 | `EISVOGEL_VERSION`, `EISVOGEL_SHA256` |
| Node.js | 26.13.1 | `NODE_VERSION`, `NODE_SHA256` |
| mermaid-cli | 12.2.0 | `MERMAID_CLI_VERSION` |
| mermaid | 12.4.0 | `MERMAID_VERSION` |
| TeX Live | 2024 (tlnet-final), packages from docker/texlive-packages.txt | `TEXLIVE_REPOSITORY`, `TEXLIVE_INSTALLER_SHA256`, `TEXLIVE_TLPDB_SHA256` |
| github-markdown-css | 5.9.0 | vendored under `src/renderknecht/resources/`, see `github-markdown-css-VENDORED.md` |

To change one part, edit only its version and checksum, then build and check a few
PDFs. To take in security updates for the apt packages, change `SNAPSHOT_DATE` and
build. `uv sync --locked` also stops the build when `uv.lock` no longer matches
`pyproject.toml`.

pandoc-crossref works with one pandoc version, so change the two versions together.
When pandoc and the filter differ, the filter prints a warning and can write wrong
figures and cross-references. The build compares the two versions after it installs
the filter. It stops when they differ. The build renders one small document at the
end. It does that through `render_markdown`, so preamble.yaml, the pandoc filters and
the template all run. When they do not fit together, the build stops there.

## LaTeX packages in the image

The image carries a short list of TeX Live packages, not Debian's full TeX Live.
The build installs the packages in `docker/texlive-packages.txt` and everything
they depend on. A document that loads another LaTeX package through its own
`header-includes` stops with `File 'x.sty' not found`.

To add a package, find its TeX Live name on [CTAN](https://ctan.org/pkg/) (see
"Contained in" on the package page), add one line to
`docker/texlive-packages.txt`, and rebuild the image.

Eisvogel 3.5 loads the LaTeX packages `sourcesans` and `sourcecodepro` for the default
look. No TeX Live 2024 installation carries `sourcesans`; the older name `sourcesanspro`
is available, so the renderer defaults
to `fontfamily: sourcesanspro` with `fontfamilyoptions: [default]`. The option is
needed, because the package only defines the font. Without the option, the document
keeps the serif font that LaTeX starts with. Eisvogel skips its own `sourcecodepro`
once a font family is set, so the renderer loads Source Code Pro itself. Code
snippets therefore stay in Source Code Pro in every render. The typeface is the same,
so documents look the same as before.

The newest mermaid-cli release is 12.2.0. It asks for `mermaid ^12.2.0`, so the image
installs mermaid 12.4.0 next to it. A test makes sure that `mmdc` loads that copy. The
npm packages carry no checksum in the Dockerfile, and npm picks the newest build of each
one. npm makes sure that each package it downloads is intact. The set of npm packages is
still not fixed.

The Chrome build that `mmdc` starts comes from the puppeteer version inside
mermaid-cli, so the mermaid-cli version sets it. The build renders one Mermaid
diagram, so a broken browser stops the build.

## Diagrams

A fenced code block in `graphviz`, `plantuml` or `mermaid` produces a diagram in the
PDF and in the HTML export. Renderknecht renders the block instead of printing it as
code:

`````markdown
```graphviz [The holy hand grenade]
digraph { rankdir=LR; 1 -> 2 -> 3 -> lob }
```

```plantuml [Login flow]
@startuml
Alice -> Bob: Authentication Request
Bob --> Alice: Authentication Response
@enduml
```

```mermaid [Deployment]
graph TD
  push(commit) --> ci(build)
  ci --> registry(push)
```
`````

Write a caption in square brackets after the tool name. Add a LaTeX image attribute
after the caption, behind a pipe character, for example `|height=90%`:

`````markdown
```mermaid [Deployment|height=90%]
graph TD
  push(commit) --> ci(build)
```
`````

renderknecht puts the text behind the pipe into the attribute block that follows the
image. Write one attribute there, for example `height=90%`. Do not add braces around
it. When your text already starts with `{`, renderknecht passes it through unchanged.

Pandoc-crossref numbers the figures and lets the text refer to them. Turn the filter
on with `pandoc-options: [crossref]` and write a `fig:` identifier in the same slot:

`````markdown
```mermaid [Deployment| #fig:deploy]
graph TD
  push(commit) --> ci(build)
```
`````

`@fig:deploy` in the text then gives `fig. 1`. A size attribute and the label go
together, for example `| width=100% #fig:deploy`. Pandoc-crossref gives only the
number. LaTeX writes the word in front of it. That word is `Figure` until the document
sets `\renewcommand{\figurename}{Abbildung}` in `header-includes`. Tables and sections
work in the same way with `tbl:` and `sec:`.

| Tool | Renderer | Output | Works with renderknecht-wrapper? |
|------|----------|--------|--------------------------------------|
| `graphviz` | `dot` from the graphviz package | SVG | yes |
| `plantuml` | the `plantuml` service in `compose.yaml` | SVG | no |
| `mermaid` | `mmdc` with Chromium | PDF | yes |

When you render with `renderknecht-wrapper`, the `plantuml` service does not answer.
That service only exists inside the compose network.

A Mermaid label must be plain text. HTML inside a label, for example `<b>bold</b>`, does
not work. Mermaid renders to a PDF and not to an SVG, because librsvg cannot convert
Mermaid SVG. `renderers/pandoc.py` gives the reason.

## Container stack (HedgeDoc + renderknecht)

```sh
podman compose up
```

Starts HedgeDoc, PlantUML, Caddy, and the renderknecht web service. The renderknecht
service auto-detects whether it is running in render mode (stdin pipe) or serve mode
(no stdin / detached). The web service renders PDFs only. For the HTML export, use
`renderknecht-wrapper --format html` on the host.

The HedgeDoc uploads volume is shared with the renderknecht service, so images
uploaded to HedgeDoc are embedded in the PDF automatically — no additional
configuration required.

The `/pdf/<pad_id>` route uses WeasyPrint by default. To build and serve
with LaTeX, select the image target and backend when starting Compose.

```sh
RENDERKNECHT_TARGET=runtime-latex RENDERKNECHT_IMAGE=renderknecht:latex \
    PDF_BACKEND=latex docker compose up --build -d
```

A WeasyPrint render for the web route runs in its own worker process with a
time limit and a memory limit. A pad that renders too long, or that loads
an asset outside the uploads volume, gets an error response. The route
renders no diagrams. Diagram blocks become a note in the PDF. Use the
opt-in LaTeX deployment if your pads need the LaTeX diagram path.

## Advanced: resource overrides

The wrapper exposes the same override mechanism as the container directly:

| Mechanism | Description |
|-----------|-------------|
| `~/.config/renderknecht/` | Per-user XDG config dir (auto-mounted by wrapper) |
| `RESOURCES_DIR=/path` | Mount an arbitrary directory; overrides XDG |
| `PREAMBLE_YAML=/path` | Override just the preamble (highest priority) |
| `AUTHORS_YAML=/path` | Override just the authors map (highest priority) |
| `MERMAID_ARGS` | Extra arguments for `mmdc`, for example to change the page fit. You can use this inside the container only |
| `MERMAID_PUPPETEER_CONFIG` | Path to a different puppeteer configuration file. You can use this inside the container only |
| `PDF_ENGINE` | LaTeX engine that makes the PDF, for example `pdflatex`. The default is `xelatex`. You can use this inside the container only |
| `PDF_BACKEND` | PDF backend: `weasyprint` (default) or `latex`. The `--pdf-backend` flag wins over it. The wrapper passes the host value into the container |
| `WEASYPRINT_TIMEOUT` | Wall-clock deadline of one WeasyPrint render in the web service, in seconds. The default is `120`. You can use this inside the container only |
| `WEASYPRINT_MEM_LIMIT` | Memory limit of the WeasyPrint worker process and its subprocesses, in MiB of writable memory (data segment). The default is `1024`. You can use this inside the container only |
| `WEASYPRINT_UPLOADS_DIR` | Directory that the WeasyPrint worker treats as the HedgeDoc uploads volume. The default is `/hedgedoc/public/uploads`. You can use this inside the container only |

```sh
podman run --rm -i \
    -v /my/project:/resources:ro \
    -e RESOURCES_DIR=/resources \
    renderknecht:latest < input.md > output.pdf
```

Override the image name used by the wrapper:

```sh
RENDERKNECHT_IMAGE=renderknecht:dev renderknecht-wrapper < input.md > output.pdf
```

## Future work

These items are known and open. None of them blocks a render today.

- **PlantUML in render mode.** The PlantUML server exists only in the compose
  stack, so `renderknecht-wrapper` cannot render `plantuml` blocks. Java and
  `plantuml.jar` in the image would fix this, but they make the image larger.
  For now, PlantUML stays a separate service.
- **Diagrams on dark pages.** GraphViz and PlantUML diagrams keep their light
  colors in the `dark` and `system` themes. Only Mermaid diagrams get a dark
  variant.
- **Web server in serve mode.** Serve mode runs Flask's built-in development
  server, although `gunicorn` is already a dependency. The app has no page at
  `/`, so a request there gets a 404.
- **Container user.** The renderer runs as root in the container, so Chrome
  must run with `--no-sandbox`. A non-root user would let Chrome keep its
  sandbox.
- **Other CPU types.** The image downloads the amd64 builds of uv, pandoc,
  pandoc-crossref and Node.js, so it builds on amd64 only.
- **Full npm pinning.** The build pins mermaid-cli and mermaid only. npm picks
  the newest matching build of every package that mermaid-cli needs. A
  committed `package-lock.json` with `npm ci` would pin the whole tree.
- **Image size.** The standard image omits TeX Live and the LaTeX filter.
  The opt-in LaTeX image adds TeX Live from a frozen upstream archive and
  includes a short package list. The largest parts of the standard image
  are in the diagram toolchain:
  Node.js and Chromium alone account for over 500 MB. Making Mermaid optional
  would shrink a deployment further.
- **TeX Live version.** The image installs TeX Live 2024, the release that
  Debian trixie ships. A move to TeX Live 2025 or newer is a later, separate
  bump. The package list and the PDF output need a fresh comparison then.
- **A rule at the start of a document.** A document that starts with a `---`
  line and has a second `---` line further down is read as having front
  matter. Start such a document with a heading or a blank line.
