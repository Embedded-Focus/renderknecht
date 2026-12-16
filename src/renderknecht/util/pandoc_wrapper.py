import datetime
import importlib.resources
import os
import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from .yaml import YAMLMetadata

_RESOURCES = importlib.resources.files("renderknecht") / "resources"

#: The creator string that names renderknecht in the PDF metadata. The
#: LaTeX path writes it into ``pdfcreator`` through hypersetup, the
#: WeasyPrint print path passes it as the ``pdf-creator`` template variable
#: for the ``<meta name="generator">`` tag. The hash comes from the image
#: build; outside the container it reads ``unknown``.
PDF_CREATOR = (
    f"renderknecht {os.environ.get('RENDERKNECHT_GIT_HASH', 'unknown')} "
    "(https://github.com/Embedded-Focus/renderknecht/)"
)


#: A dotted date, the German convention: day, month, four-digit year.
_DOTTED_DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")


def normalize_date_meta(value: object) -> str | None:
    """Return the ISO 8601 form of a dotted date, or None.

    Pandoc derives `date-meta` (the field the print template writes into
    the PDF creation date) only from the date formats it recognizes, and
    the dotted format of the examples is not among them. The print
    argument builder passes this function's result as `date-meta`
    metadata, which wins over pandoc's own derivation, while the `date`
    field itself stays intact for the displayed date.

    :param value: The raw `date` metadata value.
    :returns: The date as `YYYY-MM-DD` when the value is a string in
        dotted `D.M.YYYY` form (the German convention) and a valid
        calendar date, else None. An ISO date needs no normalization and
        returns None, so pandoc keeps deriving the field itself.
    """
    if not isinstance(value, str):
        return None
    match = _DOTTED_DATE.match(value.strip())
    if match is None:
        return None
    day, month, year = (int(part) for part in match.groups())
    try:
        return datetime.date(year, month, day).isoformat()
    except ValueError:
        return None


def _usable_svg(path: Path) -> bool:
    """Report whether a file is a readable SVG document.

    The check parses the file as XML and accepts it when the root element
    is an ``svg`` element. A file that is missing, unreadable, or not
    well-formed XML counts as unusable, so the caller falls back to the
    next logo source instead of printing a blank box.

    :param path: The file to check.
    :returns: Whether the file parses as an SVG document.
    """
    try:
        # The SVGs come from the operator's resource directory (the
        # document's own logo is a CLI-only setting), the same trust level
        # as the Markdown that pandoc parses. The parse is a
        # well-formedness check only; no entity is resolved into output.
        root = ElementTree.fromstring(path.read_bytes())  # noqa: S314
    except (OSError, ElementTree.ParseError, ValueError):
        return False
    return root.tag.rsplit("}", 1)[-1] == "svg"


def resolve_footer_logo() -> Path | None:
    """Return the path of the optional SVG footer logo, or None.

    The logo is an operator-controlled asset: only the resource lookup
    chain selects it (a `FOOTER_LOGO_SVG` override, the mounted
    `RESOURCES_DIR`, or the user config directory). A document or a web
    pad cannot name a logo URL of its own, so the web asset policy stays
    intact. The bundled resources carry no footer logo, so a deployment
    without the file prints no logo.

    :returns: Path of an existing SVG file, or None when no footer logo
        is installed. A `FOOTER_LOGO_SVG` override that names a missing,
        malformed, or unreadable file counts as not installed.
    """
    # The import is lazy: the pandoc renderer module imports this module,
    # so a top-level import would be circular.
    from ..renderers.pandoc import _resolve_resource  # noqa: PLC0415

    path = _resolve_resource("FOOTER_LOGO_SVG", "footer-logo.svg")
    return path if path is not None and path.is_file() and _usable_svg(path) else None


@dataclass(frozen=True)
class CoverSettings:
    """The resolved cover state of one WeasyPrint render.

    The renderer resolves the explicit Boolean levels of the cover switch
    before the pandoc command is built; this object carries the result to
    :func:`determine_pandoc_print_arguments`, which turns it into template
    variables and metadata. The defaults describe "no explicit Boolean and
    no operator branding": the premium filter then decides from the legacy
    `::: title-page` blocks of the parsed document.

    :var switch: The explicit Boolean of the cover switch, or None. True and
        False are decided levels (the document's front matter or the
        operator's custom preamble); the builder turns them into the
        `cover-page` variable and a `titlepage` Boolean for the filter.
        None makes the builder send the defer value
        (:data:`COVER_SWITCH_DEFER`), which tells the filter to decide from
        the parsed legacy `::: title-page` divs.
    :var color: Cover page background as `#rrggbb`, or None to keep the page
        background.
    :var rule_color: Color of the rule above the title group as `#rrggbb`,
        or None to keep the stylesheet color.
    :var text_color: Color of the cover text as `#rrggbb`, or None to keep
        the stylesheet colors.
    :var logo_path: Path of the winning `titlepage-logo` setting (the
        document's on a CLI render, else the operator preamble's), or None.
        The builder maps it to an SVG and falls back to the operator footer
        logo when the file is unavailable.
    :var footer_logo: The document's `footer-logo` switch, or None when the
        key is absent, non-Boolean, or the route does not accept document
        settings. True reuses the cover artwork in the running footer,
        False suppresses it, None keeps the operator footer logo.
    """

    switch: bool | None = None
    color: str | None = None
    rule_color: str | None = None
    text_color: str | None = None
    logo_path: Path | None = None
    footer_logo: bool | None = None


#: The non-Boolean `titlepage` metadata value for a render whose cover is
#: undecided. The argument builder always sends `--metadata titlepage`, so
#: a YAML block in the document body can never reach the filter through
#: that key: pandoc merges command-line metadata into the same map as
#: parsed metadata, and the command-line value wins. A Boolean tells the
#: filter the decision; this value tells it to defer to the parsed legacy
#: `::: title-page` divs.
COVER_SWITCH_DEFER = "legacy"


def cover_switch_metadata(switch: bool | None) -> str:
    """Return the `titlepage` metadata value that carries the switch to the filter.

    :param switch: The resolved switch: True or False for an explicit
        decision, None when the legacy div decides.
    :returns: The value for `--metadata titlepage:<value>`: `true` or
        `false`, which pandoc hands to Lua as a plain boolean, or
        :data:`COVER_SWITCH_DEFER`, which arrives as a string.
    """
    if switch is None:
        return COVER_SWITCH_DEFER
    return "true" if switch else "false"


#: Template variable names that the print path owns. Pandoc exposes document
#: metadata to the template under the same names as the renderer's own
#: variables, so a CLI front matter could otherwise fake an operator
#: setting: `cover-page: true` would print a cover the switch suppressed,
#: and `brand-accent` would recolor the body. The metadata preparation
#: strips these names before the front matter reaches pandoc. The web
#: route's allowlist excludes them already; this strip is the CLI-side
#: guard. `has-title-page` is the retired name of the cover flag and strips
#: with the rest.
#:
#: Pandoc also parses YAML blocks in the document body into the same
#: metadata map, so the premium filter (resources/premium.lua) clears this
#: list from the parsed metadata before it decides the legacy cover. The
#: filter carries its own copy of the names; the branding test compares
#: both lists. The `titlepage` switch itself is not in the list: pandoc
#: merges command-line metadata into the same map, so a filter cannot tell
#: the renderer's `--metadata` value from a parsed one, and the
#: command-line value already overrides every parsed value.
RESERVED_PRINT_VARIABLES = frozenset(
    {
        "cover-page",
        "cover-color",
        "cover-rule-color",
        "cover-text-color",
        "cover-logo-svg",
        "footer-logo-svg",
        "brand-accent",
        "brand-link",
        "brand-tint",
        "has-title-page",
    }
)


def resolve_cover_logo(logo: Path | None) -> Path | None:
    """Return the SVG file that a `titlepage-logo` setting contributes to the cover.

    The LaTeX cover prints a PDF logo (Eisvogel includes it with
    `\\includegraphics`), so an operator preamble usually names a `.pdf`
    file. The print path needs vector art that WeasyPrint renders itself,
    so a `.pdf` setting maps to the sibling SVG with the same base name
    (`logo.pdf` to `logo.svg`). An `.svg` setting is used directly. Any
    other suffix, a file that does not exist, and a file that is not
    readable well-formed SVG contribute nothing: the caller falls back to
    the next source, so a malformed document logo cannot hide a working
    operator logo.

    :param logo: The `titlepage-logo` path of the winning setting, already
        resolved against its base directory.
    :returns: Path of an existing, readable SVG file, or None.
    """
    if logo is None:
        return None
    path = Path(logo)
    if path.suffix.lower() == ".pdf":
        path = path.with_suffix(".svg")
    if path.suffix.lower() != ".svg":
        return None
    return path if path.is_file() and _usable_svg(path) else None


def resolve_print_logos(cover: CoverSettings) -> tuple[Path | None, Path | None]:
    """Return the artwork for the running footer and for the cover.

    The chain starts at the winning `titlepage-logo` setting (the
    document's on a CLI render, else the operator preamble's) and falls
    back to the operator footer logo. Both slots share the chain: the
    cover prints the artwork above the date, and the footer reuses it when
    the document's `footer-logo` switch asks for it.

    :param cover: The resolved cover state of the render.
    :returns: Tuple of the footer logo path and the cover logo path. The
        footer path is None when the document suppresses the running logo
        (`footer-logo: false`) or when no artwork is usable.
    """
    cover_logo = resolve_cover_logo(cover.logo_path) or resolve_footer_logo()
    if cover.footer_logo is False:
        return None, cover_logo
    footer_logo = cover_logo if cover.footer_logo else resolve_footer_logo()
    return footer_logo, cover_logo


#: Placeholder values of the logo template variables. The argument builder
#: puts these short tokens on the pandoc command line, and the WeasyPrint
#: renderer swaps them for the data URLs after the pandoc run. A real data
#: URL can exceed the operating system's per-argument length limit (Linux
#: caps one argument at about 128 KiB, and a 110 KiB SVG encodes to more),
#: which aborted the whole render with ``OSError: Argument list too
#: long``. The tokens are renderer-owned names: a document that quotes one
#: in its text prints the artwork as text at worst.
FOOTER_LOGO_PLACEHOLDER = "renderknecht-footer-logo-svg-data"
COVER_LOGO_PLACEHOLDER = "renderknecht-cover-logo-svg-data"


#: The LaTeX engine that pandoc drives for PDF output. XeTeX is Unicode-aware:
#: it reads every character in the document without per-character mapping
#: tables, so characters such as ``e⁻`` render instead of stopping the build
#: with "not set up for use with LaTeX". The `PDF_ENGINE` environment variable
#: overrides the engine, for a document that must go through pdfLaTeX.
DEFAULT_PDF_ENGINE = "xelatex"


def pdf_engine() -> str:
    """Return the LaTeX engine that pandoc drives for PDF output.

    :returns: The engine name, `PDF_ENGINE` from the environment when set, or
        :data:`DEFAULT_PDF_ENGINE`.
    """
    return os.environ.get("PDF_ENGINE", DEFAULT_PDF_ENGINE)


#: The HTML export themes a document can pick with the `theme` front-matter
#: key. Each entry carries (in order): the vendored github-markdown-css
#: variant to inline, and the `color-scheme` declaration for `:root`. The
#: combined stylesheet of the `system` theme switches palettes through
#: `@media (prefers-color-scheme)`; the separate light and dark variants
#: exist because that media query cannot be forced against the operating
#: system preference. Mermaid bakes its colors into the SVG, so the
#: `system` theme needs one diagram per palette. The words of the
#: `color-scheme` field name the palettes for the code-color files and for
#: `MERMAID_LOOKS`, so a new word needs a new file and a new entry in each
#: look.
HTML_THEMES: dict[str, tuple[str, str]] = {
    "light": ("github-markdown-light.css", "light"),
    "dark": ("github-markdown-dark.css", "dark"),
    "system": ("github-markdown.css", "light dark"),
}

#: The Mermaid looks a document can pick with the `mermaid-look` front-matter
#: key. Each key is also the `look` that renderknecht sends to `mmdc`. The
#: inner keys are the words of the `color-scheme` field of :data:`HTML_THEMES`,
#: and each maps to the Mermaid theme that the diagram gets for that palette.
#: Every look must name a theme for every palette word, because
#: `embed_diagrams_html()` looks up one theme per palette.
MERMAID_LOOKS: dict[str, dict[str, str]] = {
    "classic": {"light": "default", "dark": "dark"},
    "neo": {"light": "neo", "dark": "neo-dark"},
}

#: The Mermaid look a document gets when its front matter names none.
DEFAULT_MERMAID_LOOK = "classic"

#: The theme a document gets when its front matter names none.
DEFAULT_HTML_THEME = "system"

#: The CSS `max-width` of the HTML reading column when neither the document
#: nor the preamble sets `content-width`. It is the page container width
#: that GitHub uses.
DEFAULT_CONTENT_WIDTH = "1280px"


def syntax_stylesheet(theme: str) -> str:
    """Return the code-color stylesheet for an HTML export theme.

    The returned CSS overrides the colors that pandoc inlines for its pygments
    token markup with the GitHub code palette of the theme. Each word of the
    theme's `color-scheme` value picks one palette file, `syntax-<word>.css`.
    A second word goes into a `@media (prefers-color-scheme: dark)` block,
    because a stylesheet cannot select on the browser's screen mode otherwise.
    That is the same switch the vendored `github-markdown.css` uses.

    :param theme: One of :data:`HTML_THEMES`.
    :returns: The CSS text for the theme, without trailing newline.
    :raises KeyError: if `theme` is not a key of :data:`HTML_THEMES`.
    """
    _, color_scheme = HTML_THEMES[theme]
    base, *dark_override = (
        (_RESOURCES / f"syntax-{palette}.css").read_text().rstrip("\n") for palette in color_scheme.split()
    )
    if not dark_override:
        return base
    indented = "".join(f"  {line}\n" for line in dark_override[0].splitlines())
    return f"{base}\n@media (prefers-color-scheme: dark) {{\n{indented}}}"


def determine_pandoc_arguments(metadata: YAMLMetadata) -> list[str]:
    pandoc_options: list = (metadata or {}).get("pandoc-options", [])

    pandoc_args = [
        "pandoc",
        "--verbose",
        "-s",
        "-f",
        "markdown+citations+grid_tables+implicit_figures+table_captions+tex_math_dollars",
        "-t",
        "pdf",
        "-s",
        "--template",
        "eisvogel",
        "--syntax-highlighting=idiomatic",
        "--figure-caption-position=below",
        "--table-caption-position=below",
        "--pdf-engine",
        pdf_engine(),
    ]

    if "crossref" in pandoc_options:
        # pandoc-crossref emits lstlisting; -M listings=true makes eisvogel load \usepackage{listings}
        pandoc_args += ["--filter", "pandoc-crossref", "-M", "listings=true"]

    pandoc_args += [
        "--lua-filter",
        str(_RESOURCES / "ascii-code.lua"),
        "--citeproc",
        "--csl",
        str(_RESOURCES / "ieee.csl"),
        "--filter",
        "pandoc-latex-environment",
    ]

    if work_dir := os.environ.get("WORK_DIR"):
        pandoc_args += ["--resource-path", work_dir]

    if "toc" in pandoc_options:
        pandoc_args += [
            "--number-sections",
            "--toc",
        ]

    return pandoc_args


def _common_html_arguments(
    metadata: YAMLMetadata, *, raw_html: bool, document_metadata: bool = True
) -> list[str]:
    """Build the pandoc arguments that every HTML-based output shares.

    The shared part is the Markdown dialect of the PDF path plus task lists,
    the HTML5 writer, the crossref filter, citeproc with the bundled IEEE CSL,
    the `WORK_DIR` resource path and the table of contents. The callers add
    their template and everything their output alone needs.

    :param metadata: Document metadata with the `pandoc-options` entries.
    :param raw_html: Whether the document's own HTML fragments pass through.
        The web render sets this to False, because a pad is untrusted input.
        That also drops `raw_html`, `raw_attribute`, `raw_tex`, `native_divs`
        and `native_spans`: a document must not mark its own text as raw
        HTML or raw TeX, and pandoc's native elements would carry the
        attributes of HTML tags from the document into the output.
    :param document_metadata: Whether pandoc parses YAML metadata blocks in
        the document. The web render turns this off, because pandoc accepts
        YAML blocks anywhere in the text and an untrusted document could
        carry metadata in its body; its approved metadata reaches pandoc
        through `--metadata-file` instead.
    :returns: The shared part of the pandoc argument list.
    """
    pandoc_options: list = (metadata or {}).get("pandoc-options", [])

    pandoc_args = [
        "pandoc",
        "-s",
        "-f",
        # The same dialect as the LaTeX PDF path, plus task lists. GitHub-
        # flavored Markdown alone would reinterpret documents that already
        # render correctly through the PDF path.
        "markdown+citations+grid_tables+implicit_figures+table_captions+tex_math_dollars+task_lists"
        + ("" if raw_html else "-raw_html-raw_attribute-raw_tex-native_divs-native_spans")
        + ("" if document_metadata else "-yaml_metadata_block"),
        "-t",
        "html5",
    ]

    if "crossref" in pandoc_options:
        pandoc_args += ["--filter", "pandoc-crossref"]

    pandoc_args += [
        "--citeproc",
        "--csl",
        str(_RESOURCES / "ieee.csl"),
    ]

    if work_dir := os.environ.get("WORK_DIR"):
        pandoc_args += ["--resource-path", work_dir]

    if "toc" in pandoc_options:
        # Neither HTML output numbers its headings, so both build the table
        # of contents without --number-sections.
        pandoc_args += ["--toc"]

    return pandoc_args


def determine_pandoc_print_arguments(
    metadata: YAMLMetadata,
    *,
    raw_html: bool = True,
    metadata_file: Path | None = None,
    cover: CoverSettings = CoverSettings(),
    brand_palette: dict[str, str] | None = None,
) -> list[str]:
    """Build the pandoc command that produces the input for WeasyPrint.

    The command shares its Markdown dialect, citeproc/CSL setup and filter
    order with the standalone HTML export through
    :func:`_common_html_arguments`, but renders into the bundled print
    template. The stylesheet is not part of the command: the WeasyPrint
    renderer injects it into the template output, so no pandoc variable
    quoting can touch it. Diagrams reach the command as data URLs and the
    rest of the images as paths, so pandoc copies none of them.

    :param metadata: Document metadata with the `pandoc-options` entries and
        the `paragraph-alignment` setting.
    :param raw_html: Whether the document's own HTML fragments pass through.
        The web render sets this to False, because a pad is untrusted input.
    :param metadata_file: YAML file that carries the pandoc metadata, or None
        to read the metadata from the document's front matter. When set, the
        document's YAML metadata blocks are not parsed, so an untrusted
        document cannot carry metadata in its body. The CLI render leaves
        this unset and keeps front-matter metadata.
    :param cover: The resolved cover state of the render. The switch always
        rides as `titlepage` metadata: `true` or `false` for an explicit
        decision (which also adds the `cover-page` variable that the print
        template gates the cover section on), and the defer value
        :data:`COVER_SWITCH_DEFER` otherwise, so the premium filter decides
        from the legacy `::: title-page` blocks. The normalized cover
        colors and the cover logo travel as variables whenever a cover can
        still print; the cover logo falls back to the operator footer logo
        when the cover's own SVG is unavailable.
    :param brand_palette: The operator's body brand colors (`accent`, `link`,
        `tint`) as `#rrggbb` values, or None to keep the shipped palette.
        The values become CSS custom properties that the print stylesheets
        consume; a pad cannot set them.
    :returns: The pandoc argument list for the WeasyPrint print path. The
        `footer-logo-svg` and `cover-logo-svg` variables carry short
        placeholder tokens; the WeasyPrint renderer swaps them for the
        logo data URLs after the pandoc run, because the encoded artwork
        of a real logo can exceed the per-argument length limit of the
        operating system. A web pad cannot choose the logos.
    """
    pandoc_args = _common_html_arguments(metadata, raw_html=raw_html, document_metadata=metadata_file is None)
    if "crossref" in (metadata or {}).get("pandoc-options", []):
        # WeasyPrint turns the filter's HTML fragment links into internal PDF links.
        pandoc_args += ["--metadata", "linkReferences=true", "--metadata", "nameInLink=true"]
    # The variable lands in the body class `paragraph-align-<value>`, so the
    # builder must pass one of the two class names that print.css knows; a
    # raw front-matter value would become an arbitrary class name. Justified
    # text with hyphenation is the default, and only `left` opts out.
    paragraph_alignment = "left" if (metadata or {}).get("paragraph-alignment") == "left" else "justify"
    pandoc_args += ["--variable", f"paragraph-alignment:{paragraph_alignment}"]
    # Pandoc derives date-meta only from the date formats it recognizes,
    # and the dotted format of the examples is not among them, so the PDF
    # carried no creation date for such documents. The normalized value
    # rides as command-line metadata, which wins over the parsed metadata;
    # the displayed date stays the document's own.
    date_meta = normalize_date_meta((metadata or {}).get("date"))
    if date_meta is not None:
        pandoc_args += ["--metadata", f"date-meta:{date_meta}"]
    # The print template puts this into <meta name="generator">, which
    # WeasyPrint carries into the PDF info dictionary as the Creator field.
    # This mirrors the pdfcreator override of the LaTeX path.
    pandoc_args += ["--variable", f"pdf-creator:{PDF_CREATOR}"]
    if metadata_file is not None:
        pandoc_args += ["--metadata-file", str(metadata_file)]
    # The logos travel as short placeholder variables; the renderer swaps
    # them for the data URLs after the pandoc run (see FOOTER_LOGO_PLACEHOLDER).
    # The template embeds the data URL as an img source, so the artwork
    # stays vector and reachable on every route (the web fetcher allows
    # only the upload root and the bundled resources, not the operator's
    # config directory).
    footer_logo, cover_logo = resolve_print_logos(cover)
    if footer_logo is not None:
        pandoc_args += ["--variable", f"footer-logo-svg:{FOOTER_LOGO_PLACEHOLDER}"]
    if cover.switch is True:
        pandoc_args += ["--variable", "cover-page:true"]
    # The switch always rides as command-line metadata: a Boolean for an
    # explicit decision, the defer value otherwise. Pandoc merges
    # command-line metadata into the same map as parsed metadata, and the
    # command-line value wins, so a YAML block in the document body can
    # never hand the filter a switch value of its own.
    pandoc_args += ["--metadata", f"titlepage:{cover_switch_metadata(cover.switch)}"]
    for name, value in (
        ("cover-color", cover.color),
        ("cover-rule-color", cover.rule_color),
        ("cover-text-color", cover.text_color),
    ):
        # The values ride regardless of the switch: the template uses them
        # only inside the cover section, and a cover can still come from a
        # legacy block after this command is built.
        if value is not None:
            pandoc_args += ["--variable", f"{name}:{value}"]
    if cover.switch is not False and cover_logo is not None:
        # A cover can still print (from the switch above or from a legacy
        # block in the filter), so the cover logo rides along. The logo is
        # an operator or local-document asset, never a web pad's: the web
        # render resolves it from the custom preamble alone, so the web
        # asset policy stays intact.
        pandoc_args += ["--variable", f"cover-logo-svg:{COVER_LOGO_PLACEHOLDER}"]
    if brand_palette:
        for key in ("accent", "link", "tint"):
            if value := brand_palette.get(key):
                pandoc_args += ["--variable", f"brand-{key}:{value}"]
    return pandoc_args + [
        "--template",
        str(_RESOURCES / "pdf-template.html"),
        # The premium print components (callouts, columns, KPI grids, ...).
        # The filter also sanitizes the div attributes on the web route; the
        # web renderer signals that route with an environment variable that
        # the filter reads.
        "--lua-filter",
        str(_RESOURCES / "premium.lua"),
        # Plain text for the metadata fields that feed the PDF info
        # dictionary. Pandoc parses metadata values as Markdown, so inline
        # markup would leak HTML tags into the metadata tags of the
        # template and from there into the PDF.
        "--lua-filter",
        str(_RESOURCES / "pdf-meta.lua"),
        # pygments makes pandoc mark up the code tokens with span classes;
        # the print stylesheet colors them. "idiomatic" would leave the
        # markup to a JavaScript highlighter, and the document carries no
        # JavaScript.
        "--syntax-highlighting=pygments",
        "--figure-caption-position=below",
        "--table-caption-position=below",
    ]


def determine_pandoc_html_arguments(
    metadata: YAMLMetadata,
    theme: str = DEFAULT_HTML_THEME,
    content_width: str = DEFAULT_CONTENT_WIDTH,
) -> list[str]:
    """Build the pandoc command for the standalone HTML export.

    The command keeps the PDF path's Markdown dialect (plus task lists), its
    citeproc/CSL setup and its filter order for cross-references and
    citations, but drops everything that only the LaTeX path consumes: the
    Eisvogel template, the pdf engine, the ascii-code lua filter and the
    pandoc-latex-environment filter. The bundled github-markdown-css variant
    for `theme` and the code colors for the theme are inlined through the
    `stylesheet` template variable.

    :param metadata: Document metadata with the `pandoc-options` entries.
    :param theme: One of :data:`HTML_THEMES`. The caller validates the value
        and raises for an unknown one.
    :param content_width: CSS `max-width` of the reading column. The
        template puts the value into the stylesheet without escaping, so it
        must come from :func:`renderknecht.renderers.html.resolve_content_width`.
    :returns: The pandoc argument list for the HTML writer.
    :raises KeyError: if `theme` is not a key of :data:`HTML_THEMES`.
    """
    stylesheet, color_scheme = HTML_THEMES[theme]

    pandoc_args = _common_html_arguments(metadata, raw_html=True) + [
        "--template",
        str(_RESOURCES / "html-template.html"),
        "--metadata",
        "document-css=false",
        "--variable",
        f"color-scheme:{color_scheme}",
        "--variable",
        f"content-width:{content_width}",
        "--variable",
        f"stylesheet:{(_RESOURCES / stylesheet).read_text()}{syntax_stylesheet(theme)}",
        # pygments makes pandoc mark up the code tokens with span classes;
        # syntax_stylesheet() replaces its colors with the GitHub palette of
        # the theme. "idiomatic" would leave the markup to a JavaScript
        # highlighter, and the page carries no JavaScript.
        "--syntax-highlighting=pygments",
        "--figure-caption-position=below",
        "--table-caption-position=below",
    ]

    return pandoc_args
