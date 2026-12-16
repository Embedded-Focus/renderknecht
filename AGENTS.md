# AGENTS.md

## Repository Overview

- Purpose: Renders Markdown files into PDFs via pandoc and the eisvogel LaTeX template.
- Core tech: Python, pandoc, Flask (web mode), GraphViz, PlantUML, Mermaid (mmdc + Chromium), uv, ruff, ty, pytest, hatchling.

Used (minimum) versions can be found in pyproject.toml.

## Layout

- `src/renderknecht/`: main Python package (src layout)
  - `renderers/`: pandoc-based renderers — `pandoc.py` is the Markdown → PDF
    renderer (it lists the diagram tools in `TOOLS`), `html.py` is the
    standalone HTML export, `weasyprint.py` is the opt-in WeasyPrint PDF
    backend (it needs the locked `weasyprint` extra and imports the library
    only when a render starts)
  - `util/`: utilities — YAML handling (`yaml.py`), pandoc argument builder (`pandoc_wrapper.py`)
  - `web/`: Flask app (`__init__.py`) and the isolated WeasyPrint worker
    process (`weasyprint_worker.py`) that the web route starts for its backend
  - `resources/`: bundled defaults — `preamble.yaml`, `authors.yaml`, `ieee.csl`, logo PDFs,
    the HTML template (`html-template.html`), the print template and
    stylesheet of the WeasyPrint backend (`pdf-template.html`, `print.css`),
    and the vendored
    `github-markdown*.css` stylesheets with `github-markdown-css-VENDORED.md`
- `src/renderknecht/podman_wrapper.py`: podman wrapper; exposes the `renderknecht-wrapper` CLI entry point
- `tests/`: unit tests
- `examples/rendering-reference.md`: shared sample for LaTeX, WeasyPrint, and
  HTML. Render it before and after changes to templates, fonts, or print CSS
  and compare the results. Keep generated outputs out of Git.
- `Dockerfile.renderknecht`: container image build; the default (last) target
  `runtime` uses `runtime-weasyprint` without TeX.
  `runtime-latex` is the opt-in image built by `make build-latex`.
- `compose.yaml`: full stack (HedgeDoc + PlantUML + renderknecht + Caddy reverse proxy)
- `entrypoint.sh`: auto-detects render mode (stdin pipe) vs serve mode (Flask)
- `pyproject.toml`: project configuration and dependencies

## Common Commands

Always prefix any Python-related command with `uv run`, e.g.:

- Run tests: `uv run pytest`
  - Run test "name": `uv run pytest -k name`
  - Run test in specific path: `uv run pytest tests/file.py`
- Collect tests: `uv run pytest --co`
- Lint/format: `uv run ruff check`, `uv run ruff format --check`, `uv run ty check`

## Commit Messages

Read this section before running `git commit`.

### General rules

- Group changes by feature. One commit carries one feature or one fix.
- Never mix unrelated changes in one commit. Stage only the files that
  belong to the change; leave unrelated files unstaged.
- Never commit generated files, editor state, or local configuration.
  Check `.gitignore` first. If a local artifact is not ignored, ask
  before adding a new ignore pattern.
- Write the subject line in the imperative mood. Say what the commit
  does: "Add a debug panel", not "Added" or "Adds".
- Keep the subject line under 60 characters (excluding the Conventional
  Commit prefix, see below). Do not end it with a period.
- Add exactly one paragraph of description below the subject, separated
  by one blank line. Keep it short; three sentences are enough for most
  changes.
- Write the message in simple English. Use short sentences, active
  voice, and simple tenses. Name the actor. Do not use contractions.
- Say why the change is needed, then what it does. Do not list every
  file. Do not describe the code line by line.
- Do not add AI credits, tool names, or "Generated with" footers.

This repository uses Conventional Commit prefixes on the subject line
(`feat:`, `fix:`, `refactor:`, `test:`, `chore:`, ...), with an optional
scope such as `(pyproject.toml)`, `(pre-commit)`, or `(gitignore)`.
Most commits carry no scope. Follow the established style of recent
commits.

Message shape (adapt the words, keep the shape):

- New feature:

  ```text
  feat: add <feature>

  <User needs this because ...>. Add <what you built>. <One sentence
  about how it behaves or how it is enabled.>
  ```

- Bug fix:

  ```text
  fix: <what was broken>

  <What happened before, in one sentence.>. <What the cause was.>.
  <What the code does now.>.
  ```

- Dependency or tooling change:

  ```text
  chore: <what was updated>

  <What failed or was outdated.>. <What you changed.>. <One sentence
  that says the checks still pass.>
  ```

### Before you commit

- Run the checks and catch failures early:

  ```bash
  uv run pytest
  uv run ruff check
  uv run ruff format --check
  uv run ty check
  ```

- If a hook fails, fix the problem and commit again. Do not use
  `--no-verify` unless the user asks for it.
- Do not GPG-sign commits. Run `git commit` with `--no-gpg-sign`, and do
  not use `-S`.
- Recent commits carry a `Signed-off-by:` trailer with the committer's
  name and email. It is a DCO statement, not a GPG signature. Add it
  with `git commit -s` (`--signoff`); it is compatible with
  `--no-gpg-sign`.
- Show the user the commit hash and subject after a successful commit.

## Wrapper

`renderknecht-wrapper` is the host-side CLI entry point. Install both scripts at once:

```sh
uv tool install -e .
```

This installs:
- `renderknecht` — the renderer CLI (runs inside the container, or locally if pandoc is available)
- `renderknecht-wrapper` — the podman wrapper for host-side use

Usage: `renderknecht-wrapper < input.md > output.pdf`

The wrapper (`src/renderknecht/podman_wrapper.py`) mounts
`$XDG_CONFIG_HOME/renderknecht/` (default: `~/.config/renderknecht/`) into the container as
`RESOURCES_DIR=/resources` when that directory exists, then replaces itself with
`podman run` via `os.execvp`. Override the image:

```sh
RENDERKNECHT_IMAGE=renderknecht:dev renderknecht-wrapper < input.md > output.pdf
```

## Container modes

Two operating modes, selected by the first CMD argument passed to `entrypoint.sh`:

- **Render mode** (first arg is `render`): set by the wrapper; runs the renderknecht CLI
- **Serve mode** (no arg / default): started by `compose.yaml`; runs the Flask web UI

Resource override priority (highest to lowest):

- `PREAMBLE_YAML` / `AUTHORS_YAML` env vars
- `RESOURCES_DIR/<file>`
- `$XDG_CONFIG_HOME/renderknecht/<file>` (auto-mounted by wrapper)
- Bundled defaults in `src/renderknecht/resources/`

## Supply chain

The image build pins every part of the toolchain. See the `Pinned versions` section
in README.md and the `ARG` block at the top of `Dockerfile.renderknecht`.

- The base image is `debian:trixie-slim` at an image digest.
- apt packages come from one Debian snapshot, not from `unstable`. A mixed apt pool
  is what made texlive configuration fail during the build.
- Each download is checked against a SHA-256 checksum before it is installed.
- The build has two stages. The builder stage downloads and installs the tools,
  and the build tools (wget, unzip, xz-utils, uv, npm) stay there. The runtime
  stage installs the runtime apt packages and copies only the files that the
  renders use. `python3` carries the same version in both stages, because the
  venv from the builder points at `/usr/bin/python3`. When you add a tool to the
  builder, also add a `COPY --from=builder` line for it to the runtime stage.
- TeX Live comes from the frozen upstream archive of TeX Live 2024, the release
  that Debian trixie ships, and not from apt. The build pins the SHA-256 of the
  installer and of the package database (`texlive.tlpdb`). The TeX Live key
  inside the 2024 installer has expired, so the installer prints "(not
  verified)" and installs anyway; the build does not rely on the installer's
  GPG check. Instead, it resolves every package that
  `docker/texlive-packages.txt` names through the pinned database, downloads
  each package archive, and checks it against the SHA-512 that the database
  holds. `install-tl` and `tlmgr` install from that checked local repository
  and verify each archive once more. A document that loads a LaTeX package
  outside that list stops with `File 'x.sty' not found`; see "Adding a LaTeX
  package" below. The image build renders `docker/smoke-features.md` with both
  engines, so a package that falls off the list stops the build.
- `uv sync --locked` fails the build when `uv.lock` is stale.
- The build renders one small PDF at the end through `render_markdown`. That test covers
  preamble.yaml, the pandoc filters and the template. If that render fails, the build
  fails.

When you bump a version, change one version at a time. Then run a few renders and
compare the PDFs. pandoc-crossref works with one pandoc version, so its version and
PANDOC_VERSION must change together. When the two differ, the filter prints a warning
and can write wrong figures and cross-references. The build compares the two versions
after it installs the filter. It stops when they differ.

The npm parts carry no checksum in the Dockerfile. npm makes sure that each package it
downloads is intact, and the two `ARG` values set the versions we name. npm still picks
the newest build of each package that mermaid-cli needs, so you cannot fix the whole npm
tree with those two values. Chrome comes from the puppeteer version inside mermaid-cli,
so nothing pins the Chrome version of its own.

Mermaid runs through the Chrome headless shell, not the full browser. `fontconfig` and
`fonts-liberation` are in the image, because Chrome draws no text when it finds no
font on the system.

### Adding a LaTeX package

The image carries a short list of TeX Live packages
(`docker/texlive-packages.txt`). A document that loads a package outside that
list stops with `File 'x.sty' not found`. To add one, find its TeX Live name on
CTAN ("Contained in" on the package page), add a line to
`docker/texlive-packages.txt`, and rebuild. Render a document that uses the
package with both engines, and compare the PDFs. When the package belongs to an
Eisvogel option, extend `docker/smoke-features.md` so the build keeps checking
it.

## WeasyPrint PDF backend

`--pdf-backend weasyprint` renders the PDF through `renderers/weasyprint.py`.
pandoc still does the Markdown-to-HTML conversion; WeasyPrint prints the
result with `resources/pdf-template.html` and `resources/print.css`. The CLI
flag wins over `PDF_BACKEND`, and the default backend is WeasyPrint. The
backend is an optional dependency (`[project.optional-dependencies]`); the
renderer imports the library lazily and raises `MissingBackendError` with an
install hint when it is absent.

The print path reuses the HTML export's front-matter preparation
(`prepare_markdown_html`) and the shared pandoc HTML arguments
(`_common_html_arguments` in `util/pandoc_wrapper.py`). Diagrams become data
URLs: GraphViz and PlantUML as SVG, Mermaid as vector SVG with
`htmlLabels: false` (`MERMAID_PRINT_SVG_CONFIG`), so WeasyPrint draws the
labels itself. When the SVG still carries a `foreignObject` element (a
diagram type or a document directive asked for HTML labels), the diagram
falls back to a PNG at print resolution (`MERMAID_PRINT_SCALE`), because
WeasyPrint's SVG renderer drops `<foreignObject>` labels. Under PDF/A the
interpolation CSS (`PDF_A_IMAGE_CSS`) pins `/Interpolate false` on every
element, because an image XObject may not interpolate and
`image-rendering` does not inherit to background images. `make_url_fetcher`
denies remote fetches and,
when `allowed_roots` is set, every local file outside those directories.

The web route selects the backend from `PDF_BACKEND` only (no flag reaches
it). The WeasyPrint job runs in `web/weasyprint_worker.py` as its own
process: `RLIMIT_AS` memory limit (`WEASYPRINT_MEM_LIMIT`), wall-clock
deadline (`WEASYPRINT_TIMEOUT`) enforced by the route with `killpg`, and the
strict asset policy: uploads root only, no raw document HTML, and no
`bibliography`/`csl` metadata keys.

The `runtime-weasyprint` image target builds without TeX Live and Eisvogel
and bakes in `PDF_BACKEND=weasyprint`. Its build-time smoke renders cover
the CLI (Unicode, GraphViz, Mermaid, a relative image), a Mermaid-only
document whose labels must stay extractable vector text with no raster
object, a Mermaid document whose HTML-label directive forces the PNG
fallback, and the worker with an upload.

Both images install Raleway, the body font that `print.css` names first in
its font stack. The font files are pinned by commit in the `google/fonts`
repository and checked against SHA-256; `docker/fonts/raleway-OFL.txt`
carries the license text and lands next to the fonts in the image. Each
runtime stage proves the family name with `fc-match`. A render on a host
without the font falls back to Liberation Sans.

The WeasyPrint path also loads the premium component layer:
`resources/premium.lua` rewrites named fenced divs into the layout markup
and `resources/premium.css` positions it. The web render runs the same
layer with the attribute-stripping web policy on. The print arguments
embed an optional operator-installed footer logo
(`footer-logo.svg`, resolved through the resource chain) as a data URL;
a document opts into a dedicated title page with a `::: title-page` div,
which the filter turns into a metadata flag the print template renders
as a named `cover` page.

## Diagram rendering

`embed_diagrams()` in `renderers/pandoc.py` renders diagram blocks before pandoc
runs. It rewrites each block into an image reference that points at a temporary
file. `TOOLS` in the same file lists the tools and their fence languages:

| Fence | Renderer | Output | Works in render mode? |
|-------|----------|--------|-----------------------|
| `graphviz` | `dot`, through the `graphviz` package | `.svg` | yes |
| `plantuml` | the `plantuml:8080` service | `.svg` | no |
| `mermaid` | the `mmdc` command | `.pdf` | yes |

The `plantuml` service exists only inside the compose network, so render mode
cannot reach it.

Adding a tool means one `render_<name>()` function and one `TOOLS` entry. The
fence regex comes from `TOOLS`, so you change nothing else.

renderknecht puts the text behind the pipe in `[caption|attributes]` into the
attribute block after the image. Write one attribute there, for example `height=90%`
or the identifier `#fig:deploy` for pandoc-crossref. Do not add braces around it.
When your text already starts with `{`, renderknecht passes it through unchanged.
Pandoc reads one level of braces, so `{ {#fig:x} }` is text and not an attribute. The
braces stay on the page, and every `@fig:x` prints `??`.

In the PDF path, Mermaid output is a PDF from Chromium, not an SVG from librsvg.
Pandoc converts SVG with librsvg, and Mermaid SVG does not survive that step.
librsvg drops the text inside `<foreignObject>` elements, which carry Mermaid
labels by default. librsvg drops text inside a group that holds a CSS `filter:`
or `opacity:` declaration.

librsvg also drops the spaces between the per-word `<tspan>` elements that Mermaid
writes. The PDF from `mmdc -o out.pdf` matches what a browser shows for every diagram
type.

- `MERMAID_ARGS` passes extra arguments to `mmdc`. The image ships
  `/etc/renderknecht/puppeteer.json`, which sets `--no-sandbox`, because Chromium
  runs as root inside the container.
- mermaid-cli 12.2.0 is the newest CLI release. It asks for `mermaid ^12.2.0`, so the
  image installs mermaid 12.4.0 next to it. A test makes sure that `mmdc` loads that
  copy. If npm puts another copy in a nested folder, the build stops. `mmdc` loads
  that copy instead of the pinned one.
- The image build renders one diagram with `mmdc`. If `mmdc` cannot render it, the build
  stops. A broken browser otherwise fails on the first real document.

## HTML export

`--format html` renders a standalone HTML5 page through `renderers/html.py`.
The page is styled with the vendored github-markdown-css files. The renderer
merges the preamble under the document front matter and drops the LaTeX-only
keys (`LATEX_ONLY_METADATA_KEYS` in `renderers/html.py`). It turns off pandoc's
default document CSS with `-M document-css=false`, because that CSS narrows the
page to 36em. `resolve_theme` reads the merged metadata, so a `theme` in the
preamble sets a default and the document's own key wins.

The `content-width` key sets the maximum width of the reading column. The
default is `DEFAULT_CONTENT_WIDTH` (`1280px`) in `util/pandoc_wrapper.py`.
`resolve_content_width` in `renderers/html.py` accepts a positive number
(pixels), `none`, or a number with one CSS unit, and nothing else. The
template puts the value into the CSS without escaping, so keep the check
strict.

The HTML export renders Mermaid as SVG, not as PDF. It embeds every diagram as
a `data:image/svg+xml;base64` URL, so the page works after the container is
gone. The SVGs are rendered with `-b transparent`, so the page color shows
through behind the diagram. Mermaid writes `width="100%"` on the SVG root,
which makes the browser stretch the image to the column width.
`fix_mermaid_svg_size` in `renderers/html.py` replaces that width with the
`viewBox` size, so the diagram keeps its drawn size. Mermaid measures each
label in the Chrome of the container and writes a box of that width into
the SVG. The browser cuts off a label whose font is wider than the font that
Mermaid measured. For this reason, `MERMAID_HTML_FONT_FAMILY` in
`renderers/pandoc.py` sets Arial, and the image measures it with the
metric-compatible Liberation Sans. If you remove `fonts-liberation` from the
image, labels get cut off again. The template centers
the diagrams with the selector `img[src^="data:image/svg+xml"]`. If the
diagrams stop being SVG data URLs, change that selector too. `MERMAID_LOOKS` in `util/pandoc_wrapper.py` maps
each look to one Mermaid theme per palette, and `classic` is the default. The
look is always sent to `mmdc` in the config file, because some diagram types
have no look default of their own and fall back to `classic`. With
`theme: system`, it renders each Mermaid diagram twice, once per palette, and
wraps the two images in a `<picture>` element. The browser picks the palette.
The README tells the user how to bump the vendored CSS; the exact versions,
URLs and checksums live in `github-markdown-css-VENDORED.md`.

The HTML export sets `--syntax-highlighting=pygments`, so pandoc writes the
code tokens as `<span>` elements and puts the pygments colors into the page.
`syntax_stylesheet()` in `util/pandoc_wrapper.py` inlines
`syntax-light.css`/`syntax-dark.css` after that CSS, and those files override
the pygments colors with the GitHub palette of the theme. A new pandoc version
can add a token class to its highlighting CSS. The test
`test_syntax_stylesheets_color_every_token_class` then fails until both files
name the class.

## Testing Patterns

- Naming: test files `test_<feature>.py`, test functions `test_<action>_<expected_outcome>`.
- Isolate environment-dependent tests using the `provide_env` fixture (copies/restores `os.environ`).
- Set `os.environ["PREAMBLE_YAML"] = "/dev/null"` in tests that should not load the default preamble.
- Use `unittest.mock.patch` for external HTTP calls (e.g. PlantUML server).
- Patch `subprocess.run` for the Mermaid renderer. The fake writes a file to the
  path after `-o` (see `_fake_mmdc`). For each tool in `TOOLS`, keep one test that
  shows that the fence matches and that the tool uses its own file suffix.

## Implementation Details

- Eisvogel 3.5 loads the LaTeX package `sourcesans` when the document sets no font
  family. Debian trixie has the older name `sourcesanspro` only, so the renderer
  defaults `fontfamily: sourcesanspro` with `fontfamilyoptions: [default]`. The option
  is needed, because the package only defines the font. Without the option, the
  document keeps the serif font that LaTeX starts with. Eisvogel only loads
  `sourcecodepro` (the code font) when no font family is set, so the renderer adds
  that include itself: `CODE_FONT_INCLUDE` in `renderers/pandoc.py`. It also keeps
  document front-matter `header-includes` from replacing the preamble entries.
  A wrong font does not fail the build, so look at a rendered PDF after you change
  the template or the Debian snapshot.
- The image installs apt packages without Recommends. The only render-relevant
  package that Recommends used to bring in is `fonts-urw-base35` (Nimbus Roman,
  which fontconfig picks for the Times labels of GraphViz), so the list names
  it. The build also names `unzip` in the builder, because puppeteer unpacks
  the Chrome download with it. TeX Live comes from the upstream archive, so a
  missing TeX package is fixed by a line in `docker/texlive-packages.txt`.
  A missing font does not fail the renders, so compare the fonts of a rendered
  PDF after you change the list.
- The PDF runs through XeTeX by default (`--pdf-engine xelatex` in
  `util/pandoc_wrapper.py`). XeTeX reads every Unicode character natively, so a
  document with `e⁻` or `H₂O` renders instead of dying with "not set up for use
  with LaTeX", which is what pdfLaTeX does. Three driver pieces make XeTeX
  work:
  - The driver sets `mainfont: Source Sans Pro` when the document does not.
    Eisvogel would otherwise load the `sourcesans` package as its XeTeX
    default, and Debian trixie ships the older `sourcesanspro` name only.
  - The image links the OpenType fonts of the TeX Live tree in `/opt/texlive`
    into the fontconfig path (`/usr/local/share/fonts/`). XeTeX finds font
    families through fontconfig, and fontconfig does not scan the texlive
    tree.
  - The driver maps the one character the main font lacks, the subscript n,
    through `UNICODE_CHAR_XETEX_INCLUDE` in `renderers/pandoc.py`. Source
    Sans Pro carries the rest of the superscript and subscript family, and
    its own glyphs look better than what `\textsuperscript` fakes.
  The TeX Live package `xetex` brings the engine, and the TeX Live package
  `lm-math` brings `latinmodern-math.otf`, which `unicode-math` loads as its
  default math font.
  `PDF_ENGINE=pdflatex` opts a render back into pdfLaTeX; the driver then adds
  the full superscript and subscript mapping block
  (`UNICODE_CHAR_INCLUDE`). A preamble or document that loads `newunicodechar`
  itself owns the mappings, and the driver stays out. A wrong font does not
  fail the build, so look at a rendered PDF after you change the engine or
  the font setup.

- Add concise/precise docstrings to utility functions.
  - Docstrings use Python Sphinx format (e.g. `:param foo:`, `:returns:`, `:raises ValueError:`).
- Add Python type hints where possible.
- Prefer pragmatic solutions; if a shortcut is taken, call out the shortcomings explicitly.
- Bundled resources are accessed via `importlib.resources.files("renderknecht") / "resources"`;
  environment variables are checked first as overrides.
