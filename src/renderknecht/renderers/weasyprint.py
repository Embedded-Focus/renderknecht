"""PDF backend that renders Pandoc HTML through WeasyPrint.

The backend keeps Pandoc as the Markdown reader and HTML writer and prints
the result with WeasyPrint and the bundled print template and stylesheet
(:data:`renderknecht.resources.pdf-template.html` and ``print.css``). It
shares the front-matter preparation of the standalone HTML export and adds
the print features: A4 pages, a title block, page numbers and a table of
contents with page references.

WeasyPrint is an optional dependency. This module imports it only when a
render starts, so the LaTeX backend and the standalone HTML export work
without the library and its native packages (Pango and friends).

Assets: the diagrams reach the document as data URLs, every other image as a
path that the URL fetcher in :func:`make_url_fetcher` resolves. Mermaid
renders as vector SVG with ``htmlLabels: false``, so the labels leave the
diagram as native SVG text that WeasyPrint draws itself; when the SVG still
carries a ``<foreignObject>`` element, the diagram falls back to the PNG at
print resolution (:data:`MERMAID_PRINT_SCALE`), because WeasyPrint's SVG
renderer drops ``<foreignObject>`` labels. GraphViz and PlantUML keep their
SVG.

Web policy: :func:`render_markdown_weasyprint` carries the settings for
renders of untrusted input (the HedgeDoc web route). It maps HedgeDoc upload
URLs into the mounted upload root, passes only the metadata of
:data:`WEB_METADATA_KEYS` to pandoc (through a metadata file, with YAML
blocks in the document unparsed), runs no diagram tool, and turns off the
document's own HTML fragments. The URL fetcher bounds the local files the
print step may read; the empty diagram allowlist bounds what the
preparation step may run.
"""

import base64
import importlib
import logging
import os
import re
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

import yaml

if TYPE_CHECKING:
    # pydyf is a hard dependency of WeasyPrint, so the type is only
    # available when the optional backend is installed.
    import pydyf

from ..util.pandoc_wrapper import (
    COVER_LOGO_PLACEHOLDER,
    FOOTER_LOGO_PLACEHOLDER,
    CoverSettings,
    determine_pandoc_print_arguments,
    resolve_cover_logo,
    resolve_print_logos,
)
from . import html, pandoc

#: How many times mmdc scales the Mermaid PNG beyond its nominal pixel size.
#: The nominal size of a Mermaid diagram is its size on screen at 96 DPI; a
#: factor of 2 gives roughly 190 DPI on paper, which reads as sharp print
#: text without growing the PDF files unreasonable. The PNG only serves as
#: the fallback for diagrams whose SVG carries HTML labels; supported
#: diagrams print as vector SVG. The LaTeX path prints the same diagrams as
#: vector PDFs from Chromium.
MERMAID_PRINT_SCALE = 2

#: The Mermaid configuration of the vector print output. The top-level
#: ``htmlLabels`` key switches the labels of every diagram type to native
#: SVG text; mermaid 12.4 ignores the per-diagram ``flowchart.htmlLabels`
#: key of the config file. Labels as SVG text are what WeasyPrint can
#: draw, and the font list matches :data:`renderknecht.renderers.pandoc.
#: MERMAID_HTML_FONT_FAMILY`, so Chromium measures the label widths with
#: the same font that WeasyPrint draws them with.
MERMAID_PRINT_SVG_CONFIG: dict = {
    "htmlLabels": False,
    "fontFamily": pandoc.MERMAID_HTML_FONT_FAMILY,
    # Mermaid draws flowchart edges behind a translucent label background.
    # An opaque background hides the edge while keeping the theme's color.
    "themeCSS": ".edgeLabel rect.background { opacity: 1; }",
    "themeVariables": {"fontFamily": pandoc.MERMAID_HTML_FONT_FAMILY},
}

#: The branded variant of :data:`MERMAID_PRINT_SVG_CONFIG`. It rides on the
#: brand palette of :data:`renderknecht.renderers.pandoc.MERMAID_BRAND_CONFIG`,
#: so a diagram matches the print stylesheet's colors. The theme variables
#: merge on their own level, so the font of the SVG config does not drop
#: the palette of the brand config.
MERMAID_PRINT_BRAND_SVG_CONFIG: dict = {
    **pandoc.MERMAID_BRAND_CONFIG,
    **MERMAID_PRINT_SVG_CONFIG,
    "themeVariables": {
        **pandoc.MERMAID_BRAND_CONFIG["themeVariables"],
        **MERMAID_PRINT_SVG_CONFIG["themeVariables"],
    },
}

#: Front-matter key that switches the Mermaid diagrams of a WeasyPrint
#: render to the brand palette of the print stylesheet. The key belongs to
#: the print path: the web render drops it with the rest of the unapproved
#: metadata, and the LaTeX path keeps its own diagram look.
MERMAID_BRAND_KEY = "mermaid-brand"

#: The operator-only preamble mapping with the body brand colors
#: (`accent`, `link`, `tint`). The mapping is read from the operator's
#: custom preamble alone: a document or a web pad cannot recolor the body,
#: so one deployment prints one brand.
BRAND_KEY = "weasyprint-brand"

#: Environment variable that tells the premium pandoc filter to run under
#: the web policy. The web render sets it for its pandoc run; the filter
#: then strips the attributes of untrusted divs and spans.
WEB_POLICY_ENV = "RENDERKNECHT_WEB_POLICY"

#: The fetcher type that the WeasyPrint Python API accepts as
#: ``url_fetcher``. The real class, ``weasyprint.urls.URLFetcher``, is only
#: importable when the optional dependency is installed, so the type lives
#: behind a string annotation and the lazy import.
UrlFetcher = Callable[..., object]

#: The PDF variants (archiving profiles) that this backend supports. The
#: renderer validates the `pdf_variant` argument against this tuple, so an
#: unknown profile stops with a clear message instead of WeasyPrint's
#: cryptic KeyError. PDF/A-3b embeds an sRGB output intent and XMP
#: metadata and keeps embedded files legal, which the print path may use
#: later for document attachments.
SUPPORTED_PDF_VARIANTS = ("pdf/a-3b",)

#: The variant that renders produce without an explicit choice: PDF/A-3b,
#: the archiving profile that names its own conformance in the file. Pass
#: ``None`` (or ``--pdf-variant none`` on the CLI) for plain PDF 1.7.
DEFAULT_PDF_VARIANT = "pdf/a-3b"

#: Image rendering for the PDF/A variants. PDF/A forbids ``/Interpolate
#: true`` on an image XObject (ISO 19005-2, 6.2.8; veraPDF rule 6.2.8-3),
#: and WeasyPrint writes ``true`` for its default ``image-rendering:
#: auto``. The rule rides with the print stylesheets when a variant is
#: active, so every raster image of the document renders without
#: interpolation, Mermaid diagrams included. A plain PDF 1.7 render keeps
#: the default. The rule states the intent, it does not enforce it: it
#: rides at author origin, so document CSS (an inline ``image-rendering:
#: auto !important``, for example) wins the cascade over it. The
#: enforcement is :func:`_interpolate_finisher`, which pins the flag on
#: the object tree before the file bytes are written.
PDF_A_IMAGE_CSS = (
    "/* PDF/A: an image XObject must carry /Interpolate false"
    " (ISO 19005, 6.2.8). WeasyPrint interpolates under its default"
    " image-rendering: auto, so every raster switches to the"
    " non-interpolated mode. The rule rides on every element, not only"
    " img and object: an element paints a CSS background image with its"
    " own image-rendering, and image-rendering does not inherit. */\n"
    "* { image-rendering: crisp-edges !important; }"
)


def _interpolate_finisher(document: object, pdf: "pydyf.PDF") -> None:
    """Force ``/Interpolate false`` on every image XObject of the PDF.

    PDF/A forbids the flag (ISO 19005, 6.2.8). The stylesheet rule of
    :data:`PDF_A_IMAGE_CSS` states the intent, but it rides at author
    origin: the document's own CSS wins the cascade over it, and an
    inline ``image-rendering: auto !important`` re-enables the flag. (A
    user-origin stylesheet would win the cascade, but pinning the flag on
    the object tree covers every raster WeasyPrint draws without
    depending on cascade rules.) WeasyPrint calls the finisher with the
    finished object tree, before it writes the file bytes, so the
    rewrite lands in the output. It covers background images, ordinary
    images, soft masks, and any future code path that draws a raster.

    :param document: The laid-out document, as WeasyPrint passes it to
        finisher callbacks. Unused.
    :param pdf: The PDF object tree, as WeasyPrint passes it to finisher
        callbacks. Every object whose dictionary names ``/Subtype
        /Image`` gets its ``/Interpolate`` entry set to ``false``.
    """
    for obj in pdf.objects:
        extra = getattr(obj, "extra", None)
        if isinstance(extra, dict) and extra.get("Subtype") == "/Image":
            extra["Interpolate"] = "false"


class MissingBackendError(RuntimeError):
    """WeasyPrint is selected but its optional dependency is not installed."""


def _load_weasyprint() -> ModuleType:
    """Import and return the WeasyPrint module on first use.

    :returns: The ``weasyprint`` module.
    :raises MissingBackendError: if the optional dependency is missing. The
        message names the extra that installs it.
    """
    try:
        return importlib.import_module("weasyprint")
    except ImportError as error:
        raise MissingBackendError(
            "The WeasyPrint PDF backend needs the optional dependency 'weasyprint'. "
            "Install it with: pip install 'renderknecht[weasyprint]' "
            "(or: uv tool install --with weasyprint renderknecht)"
        ) from error


def render_mermaid_png(markup: str, *, brand: bool = False) -> bytes:
    """Render a Mermaid block to a PNG at print resolution with mmdc.

    WeasyPrint renders SVG with its own engine, which drops the text inside
    ``<foreignObject>`` elements. Mermaid writes its labels into such
    elements, so the SVG of a diagram would print without text. The PNG from
    Chromium carries the labels as pixels and survives the print path. The
    render settings match :func:`renderknecht.renderers.pandoc.render_mermaid`,
    so both PDF backends show the same diagram look.

    :param markup: Mermaid source code.
    :param brand: Whether to render with the brand palette of the print
        stylesheet (the `mermaid-brand` front-matter key). The branded
        config sets the Mermaid theme variables and the label font, so a
        diagram matches the print look.
    :returns: The diagram as PNG bytes.
    :raises FileNotFoundError: if ``mmdc`` is not on PATH.
    :raises subprocess.CalledProcessError: if mmdc rejects the input, for
        example on invalid Mermaid syntax.
    """
    return pandoc._run_mmdc(
        markup, ".png", pandoc.MERMAID_BRAND_CONFIG if brand else None, scale=MERMAID_PRINT_SCALE
    )


def svg_needs_png_fallback(svg: str) -> bool:
    """Report whether a Mermaid SVG carries labels WeasyPrint cannot draw.

    WeasyPrint's SVG renderer skips ``<foreignObject>`` subtrees, and
    Mermaid writes HTML labels into such elements when a diagram type or a
    directive in the document's own Mermaid configuration turns HTML
    labels on. A diagram whose SVG still contains one would print without
    its labels, so the caller falls back to the PNG. The check is case
    insensitive, because the element name is XML but the rest of the
    document is free text.

    :param svg: The SVG document that mmdc produced.
    :returns: Whether the SVG contains a ``foreignObject`` element.
    """
    return bool(re.search(r"foreignobject", svg, re.IGNORECASE))


def render_mermaid_print(markup: str, *, brand: bool = False) -> str:
    """Render a Mermaid block for the print path: vector SVG, PNG as fallback.

    The diagram leaves mmdc as SVG with ``htmlLabels: false``, so its
    labels are native SVG text and WeasyPrint draws them as vector glyphs
    into the PDF. When the SVG still carries a ``foreignObject`` element
    (a diagram type or a directive in the document's own Mermaid
    configuration asked for HTML labels), the renderer falls back to the
    print-resolution PNG of :func:`render_mermaid_png`, because WeasyPrint
    would drop the labels. The PNG fallback stays PDF/A-compatible: it is
    an ordinary raster image, and the PDF/A render pins the image
    interpolation off.

    :param markup: Mermaid source code.
    :param brand: Whether to render with the brand palette of the print
        stylesheet (the `mermaid-brand` front-matter key).
    :returns: The diagram as a data URL for a Markdown image reference.
    :raises FileNotFoundError: if ``mmdc`` is not on PATH.
    :raises subprocess.CalledProcessError: if mmdc rejects the input, for
        example on invalid Mermaid syntax.
    """
    config = MERMAID_PRINT_BRAND_SVG_CONFIG if brand else MERMAID_PRINT_SVG_CONFIG
    svg = pandoc._run_mmdc(markup, ".svg", config).decode("utf-8")
    if not svg_needs_png_fallback(svg):
        # Lighten the stock gray after Mermaid resolves the theme, so dark
        # and custom label backgrounds retain their contrast.
        svg = svg.replace(
            ".edgeLabel rect{opacity:0.5;background-color:hsl(-120, 0%, 80%);fill:hsl(-120, 0%, 80%);}",
            ".edgeLabel rect{opacity:0.5;background-color:#f2f2f2;fill:#f2f2f2;}",
        )
        return _data_url("image/svg+xml", svg.encode())
    logging.info("The Mermaid diagram carries HTML labels; falling back to the print-resolution PNG")
    return _data_url("image/png", render_mermaid_png(markup, brand=brand))


def _data_url(mime_type: str, payload: bytes) -> str:
    """Encode rendered bytes as a data URL of the given MIME type.

    :param mime_type: MIME type of the payload, e.g. ``image/svg+xml``.
    :param payload: Rendered diagram.
    :returns: The data URL that replaces the diagram's image reference.
    """
    return f"data:{mime_type};base64," + base64.b64encode(payload).decode("ascii")


def print_diagram_renderers(brand: bool) -> dict[str, Callable[[str], str]]:
    """Build the diagram renderer map for one print render.

    :param brand: Whether the Mermaid renderer uses the brand palette of the
        print stylesheet. GraphViz and PlantUML are unaffected: their colors
        come from the diagram source, not from a theme.
    :returns: The renderer map, in the shape of
        :data:`PRINT_DIAGRAM_RENDERERS`.
    """
    return {
        "graphviz": lambda markup: _data_url("image/svg+xml", pandoc.render_graphviz(markup).encode()),
        "mermaid": lambda markup: render_mermaid_print(markup, brand=brand),
        "plantuml": lambda markup: _data_url("image/svg+xml", pandoc.render_plantuml(markup).encode()),
    }


#: The diagram renderers of the print path, keyed by fence language like
#: :data:`renderknecht.renderers.pandoc.TOOLS`. Each renderer returns the URL
#: that the Markdown image reference carries. The fence regex comes from
#: :data:`pandoc.TOOLS`, so every fence listed there is valid here too.
PRINT_DIAGRAM_RENDERERS: dict[str, Callable[[str], str]] = print_diagram_renderers(brand=False)

#: Diagram tools that the untrusted web render accepts. The set is empty:
#: no diagram tool runs on this route until each one runs under restricted
#: filesystem and network access. GraphViz reads files that the diagram
#: names (`image`, `shapefile`, `fontpath`), Mermaid runs Chromium, which
#: fetches any URL that a node label embeds as an image, and PlantUML hands
#: the pad content to its server, which follows ``!include`` directives.
#: All three would reach files or hosts that the fetcher of the print step
#: never sees, and a text guard for the GraphViz attributes cannot enforce
#: the policy, because valid DOT can spell one attribute many ways.
WEB_DIAGRAM_TOOLS = frozenset()


def _web_unsupported_note(tool: str) -> str:
    """Return the visible note that replaces a diagram block on the web route.

    :param tool: Fence language of the skipped block, e.g. ``mermaid``.
    :returns: A Markdown blockquote that tells the reader why the diagram is
        missing and where the document renders in full.
    """
    return (
        f"> **Unsupported diagram: `{tool}`.** The web PDF route renders no "
        "diagrams. Render this document from the command line to get it."
    )


def embed_upload_images(markdown: str, uploads_root: Path) -> str:
    """Rewrite HedgeDoc upload URLs to paths under the mounted upload root.

    HedgeDoc serves an uploaded file as ``https://<host>/uploads/<name>`` or
    ``/uploads/<name>``. The print step loads local files only, so both URL
    forms are rewritten to a path under `uploads_root`, the directory the
    uploads volume is mounted at. A rewritten name may not leave the root:
    the path is resolved (symlinks included), and a reference that resolves
    outside the root stays untouched, so the URL fetcher blocks it later and
    the render continues without the image.

    :param markdown: Markdown to process.
    :param uploads_root: Directory the uploads volume is mounted at. The
        caller only passes a root that exists; when the volume is not
        mounted, the caller passes None and the URLs stay untouched.
    :returns: Markdown with the upload URLs replaced by local paths.
    """
    root = uploads_root.resolve()

    def upload_path(name: str) -> Path | None:
        path = (uploads_root / unquote(name)).resolve()
        # A reference that escapes the root (via .. or a symlink) stays a URL
        # and is rejected by the fetcher with the rest of the blocked assets.
        return path if path.is_relative_to(root) else None

    def replace(match: re.Match) -> str:
        path = upload_path(match.group(2))
        return str(path) if path else match.group(0)

    # HedgeDoc emits absolute URLs with the pad's host, and pads can carry
    # the host-relative form. The URL starts after the opening parenthesis
    # of the Markdown image syntax, a quote of an HTML attribute, or
    # whitespace, so a `/uploads/` inside a longer path never matches. The
    # URL ends at the first whitespace, quote, angle bracket or closing
    # parenthesis.
    return re.sub(r"(?<=[\"'(<\s])(?:https?://[^/\s)\"<>]+)?(/uploads/)([^\s)\"<>]+)", replace, markdown)


def embed_diagrams_weasyprint(
    markdown: str,
    *,
    allowed_tools: frozenset[str] | None = None,
    brand: bool = False,
) -> str:
    """Replace diagram code blocks with image references to data URLs.

    The fence parsing and the caption/attribute handling are the PDF path's
    (through :func:`renderknecht.renderers.pandoc.diagram_fence_pattern`), but
    every diagram leaves as a data URL, so the renderer collects no temporary
    files. Captions and figure identifiers survive through the same Markdown
    image syntax as in the LaTeX path, so pandoc-crossref keeps working.

    With `allowed_tools`, the render is for untrusted input: a block whose
    fence names a tool outside the set is not rendered. The block becomes a
    visible note in the document, and the skip is logged, so the pad author
    can see why the diagram is missing. The web route passes an empty set,
    so every diagram block becomes a note.

    :param markdown: Markdown to process.
    :param allowed_tools: Fence languages this render may run, or None to run
        every tool in :data:`PRINT_DIAGRAM_RENDERERS` (the CLI behavior).
    :param brand: Whether the Mermaid diagrams render with the brand palette
        of the print stylesheet (the `mermaid-brand` front-matter key).
    :returns: Markdown with diagram blocks replaced by image references or
        notes.
    :raises subprocess.CalledProcessError: if a diagram command fails.
    """
    renderers = print_diagram_renderers(brand) if brand else PRINT_DIAGRAM_RENDERERS

    def replace(match: re.Match) -> str:
        tool = match.group(1)
        if allowed_tools is not None and tool not in allowed_tools:
            logging.warning("Skipped a %s diagram: not supported on this render route", tool)
            return _web_unsupported_note(tool)
        caption = match.group(3) if match.group(3) else ""
        url = renderers[tool](match.group(6))
        return pandoc.diagram_image(caption, url, match.group(5) or "")

    return pandoc.diagram_fence_pattern().sub(replace, markdown)


def make_url_fetcher(allowed_roots: Sequence[Path] | None) -> UrlFetcher:
    """Build a WeasyPrint URL fetcher that only loads local files.

    The fetcher denies every remote scheme. The LaTeX backend cannot fetch
    remote images either, so a document that names an ``https://`` image
    keeps its behavior across backends. When `allowed_roots` is not None,
    the fetcher also rejects local files outside these directories, after
    resolving symlinks, so a link inside an allowed directory cannot point
    out of it. Data URLs, which carry the renderer-generated diagrams, and
    files under the bundled resources always pass. A rejected asset makes
    WeasyPrint print a warning and leave the image out; the render itself
    continues.

    For an allowed local file the fetcher opens the file it checked, through
    one decode and one resolution. Handing the URL back to urllib's file
    handler would let it interpret the same URL a second time, and a path
    with a literal ``%`` or a percent-encoded name could then open a file
    other than the one the check validated.

    :param allowed_roots: Directories a local file must sit under, or None
        to allow every local file (the CLI render behavior).
    :returns: The fetcher to pass to ``weasyprint.HTML``.
    """
    from weasyprint.urls import URLFetcher, URLFetcherResponse  # noqa: PLC0415

    roots = [Path(root).resolve() for root in allowed_roots] if allowed_roots is not None else None
    resources_root = Path(str(pandoc._RESOURCES)).resolve()

    class LocalURLFetcher(URLFetcher):
        """The WeasyPrint fetcher with the local-file policy applied."""

        def fetch(self, url: str, headers: dict | None = None) -> object:  # type: ignore[override]
            match = re.match(r"[a-zA-Z][a-zA-Z\d+\-.]*:", url)
            scheme = match.group(0)[:-1].lower() if match else ""
            if scheme != "data":
                if scheme != "file":
                    raise ValueError(f"Blocked non-local asset in a WeasyPrint render: {url}")
                # WeasyPrint resolves a relative URL against the base URL
                # before it calls the fetcher, so a local asset arrives as a
                # file URL. A plain path can still arrive when the document
                # names one absolutely.
                # One decode for one URL: url2pathname percent-decodes once,
                # so the path here is the file that gets opened below. A
                # second decode would turn a literal `%` in a filename into
                # an escape and validate a different file than this fetch.
                path = Path(url2pathname(urlparse(url).path))
                resolved = path.resolve()
                resources_ok = resources_root in resolved.parents
                roots_ok = roots is None or any(
                    root in resolved.parents or root == resolved for root in roots
                )
                if not resources_ok and not roots_ok:
                    raise ValueError(f"Blocked asset outside the allowed directories: {url}")
                # Open the checked path, not the URL: a policy check on one
                # representation of a path is worthless when the consumer
                # opens another one.
                with resolved.open("rb") as file_obj:
                    body = file_obj.read()
                return URLFetcherResponse(url, body, {"Content-Type": "application/octet-stream"}, 200)
            return super().fetch(url, headers)

    return LocalURLFetcher(roots)


def inject_logo_data_urls(html_document: str, cover: CoverSettings) -> str:
    """Replace the logo placeholders in the pandoc output with data URLs.

    The argument builder puts only short tokens on the pandoc command line
    (:data:`~renderknecht.util.pandoc_wrapper.FOOTER_LOGO_PLACEHOLDER` and
    :data:`~renderknecht.util.pandoc_wrapper.COVER_LOGO_PLACEHOLDER`), because
    the encoded artwork of a real logo can exceed the operating system's
    per-argument length limit. This function swaps each token for the data
    URL of its artwork, resolved through the same chain the builder used
    (:func:`renderknecht.util.pandoc_wrapper.resolve_print_logos`). The
    template embeds the data URL as an img source, so the artwork stays
    vector and reachable on every route: the web fetcher allows only the
    upload root and the bundled resources, not the operator's config
    directory.

    :param html_document: The pandoc output, stylesheets already injected.
    :param cover: The resolved cover state of the render.
    :returns: The HTML with the placeholders replaced. A token without a
        usable artwork stays in the output, which cannot happen through
        the builder: it emits a token only when the artwork exists.
    """
    for token, logo_path in zip(
        (FOOTER_LOGO_PLACEHOLDER, COVER_LOGO_PLACEHOLDER), resolve_print_logos(cover), strict=True
    ):
        if logo_path is not None:
            encoded = base64.b64encode(logo_path.read_bytes()).decode("ascii")
            html_document = html_document.replace(token, f"data:image/svg+xml;base64,{encoded}")
    return html_document


def base_url() -> Path:
    """Return the directory that relative CLI image paths resolve against.

    :returns: `WORK_DIR` from the environment when set, else the current
        working directory.
    """
    return Path(os.environ["WORK_DIR"]) if "WORK_DIR" in os.environ else Path.cwd()


#: Front-matter key that reuses the resolved cover artwork in the running
#: footer, or suppresses the footer logo. The key is a document setting of
#: the local CLI path; the web allowlist does not carry it, so a pad
#: cannot touch the footer logo.
FOOTER_LOGO_KEY = "footer-logo"

#: The cover formatting keys that a document may set in its leading front
#: matter on the CLI path. Each one is resolved on its own: a usable
#: document value wins over the operator's custom preamble, and a missing
#: or invalid one falls back to it. The web route reads none of them.
DOCUMENT_COVER_KEYS = ("titlepage-color", "titlepage-rule-color", "titlepage-text-color")


def document_front_matter(markdown: str) -> dict:
    """Return the leading YAML front matter of a document as a mapping.

    Only the block at the very start of the document counts. Pandoc parses
    later YAML blocks in the body into the same metadata map, so the
    document settings of the print path must come from this function and
    never from prepared metadata, or a body block could fake them.

    :param markdown: The raw document, before front-matter preparation.
    :returns: The parsed mapping, empty when the document starts without
        front matter or the block parses to a non-mapping value.
    """
    match = pandoc.FRONT_MATTER.match(markdown)
    if match is None:
        return {}
    data = yaml.load(f"---\n{match.group(1)}", Loader=yaml.SafeLoader)
    return data if isinstance(data, dict) else {}


def _document_logo_path(value: object, base_dir: Path) -> Path | None:
    """Return the logo file that a document setting names, or None.

    A relative path resolves against `base_dir`, the working directory of
    the CLI render (`WORK_DIR` in the container, else the current
    directory). The wrapper mounts that directory read-only at ``/work``,
    so a logo next to the Markdown file resolves when the render runs from
    the file's directory.

    :param value: The raw `titlepage-logo` value of the document.
    :param base_dir: Directory that relative paths resolve against.
    :returns: The path, or None when the value is missing or not a string.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value)
    return path if path.is_absolute() else base_dir / path


def resolve_cover_settings(
    metadata: dict, document: dict | None = None, *, base_dir: Path | None = None
) -> CoverSettings:
    """Resolve the cover switch and the cover branding of one print render.

    The switch follows the order of :func:`renderknecht.renderers.pandoc.
    resolve_cover_switch`: this function decides the document's explicit
    Boolean and the custom preamble's. When neither applies, the switch
    stays None and the premium filter decides from the legacy
    `::: title-page` blocks during the pandoc run, on Pandoc's parsed
    blocks. The argument builder always carries the switch into the
    `titlepage` metadata, a Boolean for a decision and the defer value
    otherwise, so a YAML block in the document body cannot reach the
    filter through that key.

    The cover formatting comes from the document and the operator's custom
    preamble. Each key of :data:`DOCUMENT_COVER_KEYS` is resolved on its
    own: a usable document value wins, a missing or invalid one falls back
    to the preamble, and the shipped look is the last resort. The document
    settings are read from the leading front matter alone, so only a local
    CLI render passes `document`; the web render leaves it unset and a pad
    keeps the operator branding. A document `titlepage-logo` resolves
    against the working directory of the CLI render and must be an SVG
    file, or a PDF file with a sibling SVG; an unusable document value
    falls back to the preamble's logo.

    The `footer-logo` switch is a document setting of the CLI path as
    well: `True` reuses the resolved cover artwork in the running footer,
    `False` suppresses the footer logo, and an absent or non-Boolean value
    keeps the current behavior. It rides in :attr:`CoverSettings.footer_logo`;
    the argument builder turns it into template variables.

    :param metadata: The prepared metadata of the render; its `titlepage`
        value is the document's own switch value.
    :param document: The leading front matter of the document, or None
        when the route does not accept document branding (the web route).
    :param base_dir: Directory that a relative document logo resolves
        against, or None for the working directory of the CLI render
        (:func:`base_url`). The renderer passes the directory it already
        resolved for the document's assets, so the logo follows the same
        base as the images of the document.
    :returns: The cover state for :func:`determine_pandoc_print_arguments`.
    """
    preamble, preamble_path = pandoc.load_preamble_source()
    is_custom = preamble_path is not None
    document = document or {}
    if base_dir is None:
        base_dir = base_url()
    document_switch = pandoc.explicit_bool(metadata.get(pandoc.TITLEPAGE_KEY))
    preamble_switch = pandoc.explicit_bool(preamble.get(pandoc.TITLEPAGE_KEY)) if is_custom else None
    switch = pandoc.resolve_cover_switch(document_switch, preamble_switch)

    def cover_color(key: str) -> str | None:
        """Resolve one cover color: document value first, then the preamble."""
        return pandoc.normalize_hex_color(document.get(key)) or (
            pandoc.normalize_hex_color(preamble.get(key)) if is_custom else None
        )

    color = cover_color("titlepage-color")
    rule_color = cover_color("titlepage-rule-color")
    text_color = cover_color("titlepage-text-color")

    document_logo = _document_logo_path(document.get("titlepage-logo"), base_dir)
    if document_logo is not None and resolve_cover_logo(document_logo) is not None:
        logo_path: Path | None = document_logo
    else:
        logo = preamble.get("titlepage-logo") if is_custom else None
        logo_path = Path(logo) if isinstance(logo, str) and logo else None
    footer_logo = pandoc.explicit_bool(document.get(FOOTER_LOGO_KEY))
    return CoverSettings(
        switch=switch,
        color=color,
        rule_color=rule_color,
        text_color=text_color,
        logo_path=logo_path,
        footer_logo=footer_logo,
    )


def resolve_brand_palette(preamble: dict, document: dict | None = None) -> dict[str, str]:
    """Read the body brand colors of one print render.

    The `weasyprint-brand` mapping carries the three body colors: `accent`
    for the accent marks (heading rules, quote bars, KPI edges), `link` for
    the body links, and `tint` for the tinted backgrounds (code panels,
    quotes, zebra rows). Each color goes through the same validation as the
    cover colors; an omitted or invalid key is left out, and the caller
    keeps the shipped color for it.

    The mapping is an operator setting in the custom preamble. A CLI render
    may also set it in the document's leading front matter: like the keys
    of :data:`DOCUMENT_COVER_KEYS`, a valid document key wins over the
    preamble's, per key. The web render passes no document, so a pad keeps
    the operator branding.

    :param preamble: The operator's custom preamble. The caller must not
        pass the bundled preamble: its defaults belong to the shipped look,
        and the bundled file carries no `weasyprint-brand` mapping.
    :param document: The leading front matter of the document, or None
        when the route does not accept document branding (the web route).
    :returns: Map with the valid keys of the mapping, each normalized to
        `#rrggbb`. Empty when no source sets a valid color.
    """
    palette: dict[str, str] = {}
    for source in (preamble, document or {}):
        brand = source.get(BRAND_KEY)
        if not isinstance(brand, dict):
            continue
        for key in ("accent", "link", "tint"):
            if color := pandoc.normalize_hex_color(brand.get(key)):
                palette[key] = color
    return palette


#: Front-matter keys that the untrusted web render passes to pandoc. The
#: web route hands a pad to pandoc, and pandoc or citeproc would read any
#: file that a metadata key names (`bibliography`, `csl`) or print any LaTeX
#: a key carries (`header-includes`). The web render therefore passes only
#: the keys the print path supports: the title block, the language, inline
#: citation data and the `pandoc-options` switches (`toc`, `crossref`).
#: `titlepage` joins them as the one cover setting a pad may make: the pad
#: can request or suppress a cover, but the cover colors and the logo stay
#: with the operator's custom preamble. Metadata outside this list never
#: reaches pandoc. A CLI render passes everything, because its input comes
#: from the local user.
WEB_METADATA_KEYS = frozenset(
    {
        "title",
        "subtitle",
        "author",
        "date",
        "lang",
        "paragraph-alignment",
        "titlepage",
        "references",
        "link-citations",
        "reference-section-title",
        "pandoc-options",
    }
)


def _approved_metadata_file(metadata: dict, directory: Path | None = None) -> Path:
    """Write the approved web metadata to a YAML file for `--metadata-file`.

    :param metadata: The filtered metadata of the web render.
    :param directory: Directory for the file, or None for the system
        temporary directory. The web worker passes the per-job directory of
        the Flask parent, which deletes it even when the worker is killed.
    :returns: Path of the file. Without `directory`, the caller deletes it
        after the pandoc run; with `directory`, the caller of the render
        owns the directory and cleans it up.
    """
    with tempfile.NamedTemporaryFile(
        "w",
        suffix=".yaml",
        prefix="renderknecht-metadata-",
        encoding="utf-8",
        delete=False,
        dir=directory,
    ) as metadata_file:
        yaml.dump(metadata, metadata_file, default_flow_style=False, indent=2, sort_keys=False)
        return Path(metadata_file.name)


def render_markdown_weasyprint(
    markdown: str,
    *,
    allowed_roots: Sequence[Path] | None = None,
    base_dir: Path | None = None,
    raw_html: bool = True,
    metadata_keys: frozenset[str] | None = None,
    allowed_tools: frozenset[str] | None = None,
    upload_root: Path | None = None,
    metadata_dir: Path | None = None,
    pdf_variant: str | None = DEFAULT_PDF_VARIANT,
) -> bytes:
    """Render a Markdown document to a PDF with the WeasyPrint backend.

    Runs the pipeline stages that the standalone HTML export runs where they
    apply: front matter cleanup through
    :func:`renderknecht.renderers.html.prepare_markdown_html`, diagram
    embedding as data URLs and the bibliography heading. Pandoc then renders
    the print template and WeasyPrint prints it on A4 pages.

    LaTeX-only features have no equivalent here: raw TeX, the Eisvogel cover
    and watermark options, custom LaTeX environments and PDF-only image
    assets are outside the compatibility contract of this backend. Math
    leaves pandoc as MathML, which WeasyPrint does not lay out; render such
    documents with the LaTeX backend.

    The cover follows the shared `titlepage` switch: the document's explicit
    Boolean wins over the operator's custom preamble, which wins over the
    legacy `::: title-page` block. The bundled preamble's `titlepage: true`
    counts as unset here, so existing renders keep their page count. A
    local CLI render may set the cover colors, the cover logo, and the
    footer switch in its leading front matter; the web render takes those
    settings from the operator's custom preamble alone, and the body brand
    colors (`weasyprint-brand`) are an operator setting on both routes. The
    render strips the print template's own variable names from the metadata,
    so a CLI front matter cannot fake an operator setting.

    :param markdown: Markdown document.
    :param allowed_roots: Directories a local image may sit under, or None
        to allow every local file. The web render restricts this to the
        HedgeDoc upload root; the CLI render allows all local files.
    :param base_dir: Directory that relative image paths resolve against.
        Defaults to :func:`base_url`.
    :param raw_html: Whether the document's own HTML fragments pass through.
        The web render sets this to False, because a pad is untrusted input.
    :param metadata_keys: The front-matter keys that reach pandoc, or None to
        pass everything. The web render passes :data:`WEB_METADATA_KEYS`.
        With this policy, the approved metadata travels to pandoc through a
        metadata file of the renderer's own, the document goes to pandoc
        without its front matter, and YAML metadata blocks are not parsed
        out of the document. Pandoc's Markdown reader accepts YAML blocks
        anywhere in the text, so a pad could otherwise carry metadata in its
        body that no filter had seen.
    :param allowed_tools: Diagram tools this render may run. The web render
        passes :data:`WEB_DIAGRAM_TOOLS`; see
        :func:`embed_diagrams_weasyprint` for what happens to the rest.
    :param upload_root: Directory to rewrite HedgeDoc upload URLs into, or
        None to leave the URLs alone (the CLI behavior). The web render
        passes the mounted upload root; see :func:`embed_upload_images`.
    :param metadata_dir: Directory for the approved-metadata file, or None
        for the system temporary directory. The web render passes the
        per-job directory of the web route, which the Flask parent deletes
        even after it killed a timed-out worker; the worker cannot run its
        own cleanup under SIGKILL.
    :param pdf_variant: PDF archiving profile to produce, or None for
        plain PDF 1.7. The default is :data:`DEFAULT_PDF_VARIANT`
        (PDF/A-3b); the CLI passes the ``--pdf-variant`` flag, whose
        ``none`` choice maps to None. A variant embeds an sRGB output
        intent and XMP metadata alongside the info dictionary of the
        previous section.
    :returns: The PDF as bytes.
    :raises MissingBackendError: if the optional WeasyPrint dependency is
        not installed.
    :raises ValueError: if the URL fetcher rejects an asset, or if
        `pdf_variant` names a profile outside
        :data:`SUPPORTED_PDF_VARIANTS`.
    :raises subprocess.CalledProcessError: if pandoc or a diagram command
        fails.
    :raises ValueError: if the URL fetcher rejects an asset.
    """
    weasyprint_module = _load_weasyprint()
    if base_dir is None:
        base_dir = base_url()
    if pdf_variant is not None and pdf_variant not in SUPPORTED_PDF_VARIANTS:
        raise ValueError(
            f"Unsupported PDF variant {pdf_variant!r}. "
            f"Supported variants: {', '.join(SUPPORTED_PDF_VARIANTS)}."
        )

    if upload_root is not None:
        markdown = embed_upload_images(markdown, upload_root)
    # The cover switch and the cover branding are resolved before the
    # diagrams are embedded. The metadata preparation strips the plain
    # `titlepage` key from the preamble, so the merged metadata carries the
    # document's switch value alone; the preamble's own value is consulted
    # at the preamble level in resolve_cover_settings. The bundled
    # `titlepage: true` therefore counts as unset on this path, and existing
    # renders without a cover request keep their page count. When no
    # Boolean decides, the premium filter raises the cover flag for the
    # legacy `::: title-page` blocks it consumes from the parsed document.
    preamble, preamble_path = pandoc.load_preamble_source()
    # The leading front matter carries the document's cover formatting and
    # the footer switch on the CLI path. It is read from the raw document,
    # before the preparation rewrites the front matter, and only here: the
    # web render leaves the document settings unset, so a pad keeps the
    # operator branding even when its front matter carries the keys.
    document_front: dict | None = None
    if metadata_keys is None:
        document_front = document_front_matter(markdown)
    metadata_file: Path | None = None
    if metadata_keys is None:
        markdown, metadata = html.prepare_markdown_html(markdown)
    else:
        markdown, metadata = html.prepare_markdown_html(markdown, allowed_metadata_keys=metadata_keys)
        # The approved metadata replaces the document's front matter. The
        # body alone goes to pandoc, and the reader drops yaml_metadata_block
        # (see determine_pandoc_print_arguments), so no YAML block in the pad
        # reaches pandoc's metadata either.
        match = pandoc.FRONT_MATTER.match(markdown)
        assert match is not None  # prepare_markdown_html guarantees a block
        markdown = markdown[match.end() :]
        metadata_file = _approved_metadata_file(metadata, metadata_dir)
    cover = resolve_cover_settings(metadata, document_front, base_dir=base_dir)
    # The body brand colors come from the operator's custom preamble and,
    # on the CLI path, from the document's leading front matter (a valid
    # document key wins, like the cover colors of DOCUMENT_COVER_KEYS). The
    # bundled preamble contributes nothing, and the web render passes no
    # document, so a pad keeps the operator branding.
    brand_palette = resolve_brand_palette(preamble if preamble_path is not None else {}, document_front)
    markdown = embed_diagrams_weasyprint(
        markdown, allowed_tools=allowed_tools, brand=bool(metadata.get(MERMAID_BRAND_KEY))
    )
    markdown = pandoc.append_references(markdown, metadata)

    try:
        command = determine_pandoc_print_arguments(
            metadata,
            raw_html=raw_html,
            metadata_file=metadata_file,
            cover=cover,
            brand_palette=brand_palette,
        )
        # The web policy flag tells the premium filter to strip the
        # attributes of untrusted divs and spans. The CLI render keeps them.
        env = dict(os.environ)
        if metadata_keys is not None:
            env[WEB_POLICY_ENV] = "1"
        process = pandoc.subprocess.Popen(  # noqa: S603
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        stdout, stderr = process.communicate(input=markdown.encode())
        if process.returncode != 0:
            raise subprocess.CalledProcessError(process.returncode, " ".join(command), stdout, stderr)
    finally:
        if metadata_file is not None:
            metadata_file.unlink(missing_ok=True)

    html_document = stdout.decode("utf-8").replace(
        "/*PRINT-CSS*/",
        # The token colors come from the repository's own stylesheet for the
        # pandoc token classes (same file as the HTML export uses), so every
        # class pandoc emits is colored and the palette matches the HTML
        # export. It rides after print.css here, and its selectors carry the
        # `markdown-body` class of the print template, so they win over the
        # default pygments colors that pandoc inlines. premium.css rides
        # last: its rules position the premium layout components and must
        # win over the base print rules they extend.
        (pandoc._RESOURCES / "print.css").read_text()
        + "\n"
        + (pandoc._RESOURCES / "syntax-light.css").read_text()
        + "\n"
        + (pandoc._RESOURCES / "premium.css").read_text()
        # PDF/A forbids the /Interpolate flag on image XObjects; the rule
        # rides last so it wins over the stylesheets before it.
        + ("\n" + PDF_A_IMAGE_CSS if pdf_variant is not None else ""),
    )
    html_document = inject_logo_data_urls(html_document, cover)
    document = weasyprint_module.HTML(
        string=html_document,
        base_url=str(base_dir),
        url_fetcher=make_url_fetcher(allowed_roots),
    )
    # The PDF/A variants forbid the interpolation flag on image XObjects.
    # The finisher enforces it on the object tree before the file bytes
    # are written, because document CSS (an inline !important, for
    # example) can override the author-origin stylesheet rule. A plain
    # PDF 1.7 render keeps the images as WeasyPrint drew them.
    finisher = _interpolate_finisher if pdf_variant is not None else None
    return document.write_pdf(pdf_variant=pdf_variant, finisher=finisher)
