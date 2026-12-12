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
path that the URL fetcher in :func:`make_url_fetcher` resolves. WeasyPrint
renders SVG with its own engine and drops the text inside
``<foreignObject>`` elements, so the Mermaid diagrams leave ``mmdc`` as PNG
at print resolution, while GraphViz and PlantUML keep their SVG.
"""

import base64
import importlib
import os
import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from ..util.pandoc_wrapper import determine_pandoc_print_arguments
from . import html, pandoc

#: How many times mmdc scales the Mermaid PNG beyond its nominal pixel size.
#: The nominal size of a Mermaid diagram is its size on screen at 96 DPI; a
#: factor of 2 gives roughly 190 DPI on paper, which reads as sharp print
#: text without growing the PDF files unreasonable. The LaTeX path prints the
#: same diagrams as vector PDFs; a higher factor would close part of that
#: gap at the cost of render time and file size.
MERMAID_PRINT_SCALE = 2

#: The fetcher type that the WeasyPrint Python API accepts as
#: ``url_fetcher``. The real class, ``weasyprint.urls.URLFetcher``, is only
#: importable when the optional dependency is installed, so the type lives
#: behind a string annotation and the lazy import.
UrlFetcher = Callable[..., object]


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


def render_mermaid_png(markup: str) -> bytes:
    """Render a Mermaid block to a PNG at print resolution with mmdc.

    WeasyPrint renders SVG with its own engine, which drops the text inside
    ``<foreignObject>`` elements. Mermaid writes its labels into such
    elements, so the SVG of a diagram would print without text. The PNG from
    Chromium carries the labels as pixels and survives the print path. The
    render settings match :func:`renderknecht.renderers.pandoc.render_mermaid`,
    so both PDF backends show the same diagram look.

    :param markup: Mermaid source code.
    :returns: The diagram as PNG bytes.
    :raises FileNotFoundError: if ``mmdc`` is not on PATH.
    :raises subprocess.CalledProcessError: if mmdc rejects the input, for
        example on invalid Mermaid syntax.
    """
    return pandoc._run_mmdc(markup, ".png", None, scale=MERMAID_PRINT_SCALE)


def _data_url(mime_type: str, payload: bytes) -> str:
    """Encode rendered bytes as a data URL of the given MIME type.

    :param mime_type: MIME type of the payload, e.g. ``image/svg+xml``.
    :param payload: Rendered diagram.
    :returns: The data URL that replaces the diagram's image reference.
    """
    return f"data:{mime_type};base64," + base64.b64encode(payload).decode("ascii")


#: The diagram renderers of the print path, keyed by fence language like
#: :data:`renderknecht.renderers.pandoc.TOOLS`. Each renderer returns the URL
#: that the Markdown image reference carries. The fence regex comes from
#: :data:`pandoc.TOOLS`, so every fence listed there is valid here too.
PRINT_DIAGRAM_RENDERERS: dict[str, Callable[[str], str]] = {
    "graphviz": lambda markup: _data_url("image/svg+xml", pandoc.render_graphviz(markup).encode()),
    "mermaid": lambda markup: _data_url("image/png", render_mermaid_png(markup)),
    "plantuml": lambda markup: _data_url("image/svg+xml", pandoc.render_plantuml(markup).encode()),
}


def embed_diagrams_weasyprint(markdown: str) -> str:
    """Replace diagram code blocks with image references to data URLs.

    The fence parsing and the caption/attribute handling are the PDF path's
    (through :func:`renderknecht.renderers.pandoc.diagram_fence_pattern`), but
    every diagram leaves as a data URL, so the renderer collects no temporary
    files. Captions and figure identifiers survive through the same Markdown
    image syntax as in the LaTeX path, so pandoc-crossref keeps working.

    :param markdown: Markdown to process.
    :returns: Markdown with diagram blocks replaced by image references.
    :raises subprocess.CalledProcessError: if a diagram command fails.
    """

    def replace(match: re.Match) -> str:
        tool = match.group(1)
        caption = match.group(3) if match.group(3) else ""
        url = PRINT_DIAGRAM_RENDERERS[tool](match.group(6))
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

    :param allowed_roots: Directories a local file must sit under, or None
        to allow every local file (the CLI render behavior).
    :returns: The fetcher to pass to ``weasyprint.HTML``.
    """
    from weasyprint.urls import URLFetcher  # noqa: PLC0415

    roots = [Path(root).resolve() for root in allowed_roots] if allowed_roots is not None else None
    resources_root = Path(str(pandoc._RESOURCES)).resolve()

    class LocalURLFetcher(URLFetcher):
        """The WeasyPrint fetcher with the local-file policy applied."""

        def fetch(self, url: str, headers: dict | None = None) -> object:  # type: ignore[override]
            scheme = urlparse(url).scheme.lower()
            if scheme != "data":
                if scheme != "file":
                    raise ValueError(f"Blocked non-local asset in a WeasyPrint render: {url}")
                # WeasyPrint resolves a relative URL against the base URL
                # before it calls the fetcher, so a local asset arrives as a
                # file URL. A plain path can still arrive when the document
                # names one absolutely.
                path = Path(unquote(url2pathname(urlparse(url).path)))
                resolved = path.resolve()
                resources_ok = resources_root in resolved.parents
                roots_ok = roots is None or any(
                    root in resolved.parents or root == resolved for root in roots
                )
                if not resources_ok and not roots_ok:
                    raise ValueError(f"Blocked asset outside the allowed directories: {url}")
            return super().fetch(url, headers)

    return LocalURLFetcher(roots)


def base_url() -> Path:
    """Return the directory that relative CLI image paths resolve against.

    :returns: `WORK_DIR` from the environment when set, else the current
        working directory.
    """
    return Path(os.environ["WORK_DIR"]) if "WORK_DIR" in os.environ else Path.cwd()


#: Front-matter keys that make pandoc or citeproc read a file from disk.
#: The web render drops them, so an untrusted pad cannot make the render
#: print the content of a file on the container. Inline `references`
#: metadata stays supported; a bibliography file must go through the CLI.
EXTERNAL_FILE_METADATA_KEYS = frozenset({"bibliography", "csl"})


def render_markdown_weasyprint(
    markdown: str,
    *,
    allowed_roots: Sequence[Path] | None = None,
    base_dir: Path | None = None,
    raw_html: bool = True,
    allow_external_bibliography: bool = True,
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

    :param markdown: Markdown document.
    :param allowed_roots: Directories a local image may sit under, or None
        to allow every local file. The web render restricts this to the
        HedgeDoc upload root; the CLI render allows all local files.
    :param base_dir: Directory that relative image paths resolve against.
        Defaults to :func:`base_url`.
    :param raw_html: Whether the document's own HTML fragments pass through.
        The web render sets this to False, because a pad is untrusted input.
    :param allow_external_bibliography: Whether `bibliography` and `csl`
        front-matter keys survive. The web render sets this to False, so a
        pad cannot make the render read a file from the container.
    :returns: The PDF as bytes.
    :raises MissingBackendError: if the optional WeasyPrint dependency is
        not installed.
    :raises subprocess.CalledProcessError: if pandoc or a diagram command
        fails.
    :raises ValueError: if the URL fetcher rejects an asset.
    """
    weasyprint_module = _load_weasyprint()
    if base_dir is None:
        base_dir = base_url()

    drop_keys = frozenset() if allow_external_bibliography else EXTERNAL_FILE_METADATA_KEYS
    markdown, metadata = html.prepare_markdown_html(markdown, drop_metadata_keys=drop_keys)
    markdown = embed_diagrams_weasyprint(markdown)
    markdown = pandoc.append_references(markdown, metadata)

    command = determine_pandoc_print_arguments(metadata, raw_html=raw_html)
    process = pandoc.subprocess.Popen(  # noqa: S603
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stdout, stderr = process.communicate(input=markdown.encode())
    if process.returncode != 0:
        raise subprocess.CalledProcessError(process.returncode, " ".join(command), stdout, stderr)

    html_document = stdout.decode("utf-8").replace(
        "/*PRINT-CSS*/", (pandoc._RESOURCES / "print.css").read_text()
    )
    document = weasyprint_module.HTML(
        string=html_document,
        base_url=str(base_dir),
        url_fetcher=make_url_fetcher(allowed_roots),
    )
    return document.write_pdf()
