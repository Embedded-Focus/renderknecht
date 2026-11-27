"""Standalone HTML5 export, beside the PDF renderer in :mod:`renderknecht.renderers.pandoc`.

The HTML path reuses the PDF path's Markdown dialect, diagram fence handling,
citeproc setup and bibliography heading behavior, but none of its LaTeX
preamble: the bundled preamble, the Eisvogel template, LaTeX header includes
and the pandoc-latex-environment filter produce no output for HTML. Diagrams
are embedded as ``data:image/svg+xml;base64`` URLs, so the exported page
survives the end of the process that produced it and renders offline.
"""

import base64
import datetime
import re
import subprocess
from io import FileIO

import yaml
from yaml import SafeLoader

from ..util import yaml as util_yaml
from ..util.pandoc_wrapper import (
    DEFAULT_HTML_THEME,
    HTML_THEMES,
    determine_pandoc_html_arguments,
)
from . import pandoc

#: Matches the document's YAML front matter, same as in the PDF path.
_FRONT_MATTER = re.compile(r"^---\s*(.*?)---", re.DOTALL)

#: Front-matter keys that only the LaTeX/PDF path consumes. The HTML writer
#: ignores them, and passing them through would print LaTeX as document text
#: or hand pandoc settings it cannot act on. Keys with the `titlepage-`
#: prefix (the PDF cover) are dropped by prefix, the rest by name.
LATEX_ONLY_METADATA_KEYS = frozenset(
    {
        "header-includes",
        "include-before",
        "include-after",
        "pandoc-latex-environment",
        "colorlinks",
        "documentclass",
        "fontfamily",
        "fontfamilyoptions",
        "fontsize",
        "links-as-notes",
        "listings",
        "mainfont",
        "monofont",
        "papersize",
        "toc-own-page",
        "toccolor",
    }
)


def resolve_theme(markdown: str) -> str:
    """Return the HTML theme a document picks with its `theme` front-matter key.

    :param markdown: Markdown document with optional YAML front matter.
    :returns: One of the keys of :data:`HTML_THEMES`.
    :raises ValueError: if the document names a theme that does not exist.
    """
    match = _FRONT_MATTER.search(markdown)
    theme = DEFAULT_HTML_THEME
    if match:
        metadata: util_yaml.YAMLMetadata = yaml.load(f"---\n{match.group(1)}", Loader=SafeLoader)
        if metadata and isinstance(metadata.get("theme"), str):
            theme = metadata["theme"]
    if theme not in HTML_THEMES:
        known = ", ".join(sorted(HTML_THEMES))
        raise ValueError(f"Unsupported theme: {theme!r}. Choose one of: {known}")
    return theme


def _load_authors() -> dict:
    """Return the author expansion map, resolved like the PDF path resolves it.

    :returns: Map from the name an author writes in the front matter to the
        expanded name. Empty when no authors file exists.
    """
    if authors_path := pandoc._resolve_resource("AUTHORS_YAML", "authors.yaml"):
        with authors_path.open(mode="r") as fh:
            return yaml.load(fh, Loader=SafeLoader) or {}
    return yaml.safe_load((pandoc._RESOURCES / "authors.yaml").read_text()) or {}


def _prepare_metadata(document_yaml: str) -> dict:
    """Build the pandoc metadata for the HTML export from the document's front matter.

    Expands authors, replaces the `date: today` sentinel, drops the
    LaTeX-only keys, and defaults to linked citations like the bundled PDF
    preamble does. A document that sets `link-citations: false` keeps its
    choice.

    :param document_yaml: The raw YAML between the front-matter fences.
    :returns: The metadata dict that goes back into the document front matter.
    """
    metadata: dict = yaml.load(f"---\n{document_yaml}", Loader=SafeLoader) or {}
    metadata = {
        key: value
        for key, value in metadata.items()
        if key not in LATEX_ONLY_METADATA_KEYS and not key.startswith("titlepage")
    }
    metadata = pandoc.augment_authors(metadata, _load_authors()) or {}
    if isinstance(metadata.get("date"), str) and metadata["date"].lower() == "today":
        metadata["date"] = datetime.date.today().isoformat()
    metadata.setdefault("link-citations", True)
    return metadata


def prepare_markdown_html(markdown: str) -> tuple[str, dict]:
    """Parse the document front matter and rewrite it for the HTML export.

    :param markdown: Markdown document with optional YAML front matter.
    :returns: Tuple of the enriched markdown (front matter replaced with the
        cleaned metadata, or dropped when the document has none) and the
        metadata dict.
    """
    match = _FRONT_MATTER.search(markdown)
    if not match:
        return markdown, {}
    metadata = _prepare_metadata(match.group(1))
    enriched = f"---\n{yaml.dump(metadata, default_flow_style=False, indent=2)}---"
    return markdown[: match.start()] + enriched + markdown[match.end() :], metadata


def _data_url(svg: str) -> str:
    """Encode an SVG document as a `data:image/svg+xml;base64` URL.

    :param svg: SVG document text.
    :returns: The data URL that replaces the diagram's image reference.
    """
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def embed_diagrams_html(markdown: str, theme: str) -> tuple[str, dict[str, str]]:
    """Replace diagram code blocks with image references to data URLs.

    The fence parsing and the caption/attribute handling are the PDF path's
    (through :func:`pandoc.diagram_fence_pattern`), but the diagrams land in
    the markdown as data URLs instead of temporary files, so the exported
    HTML keeps working after the process and its temporary directory are
    gone. GraphViz and PlantUML always render their own SVG palette; Mermaid
    renders one SVG per Mermaid theme that :data:`HTML_THEMES` names for the
    active document theme, with its colors baked in.

    :param markdown: Markdown to process.
    :param theme: One of the keys of :data:`HTML_THEMES`.
    :returns: Tuple of the markdown with diagram blocks replaced by image
        references, and a map from the light Mermaid data URL to its dark
        variant. The map is empty unless the theme is `system`; the HTML
        post-processing in :func:`embed_dark_variants` consumes it.
    :raises subprocess.CalledProcessError: if a diagram command fails.
    """
    _, _, mermaid_themes = HTML_THEMES[theme]
    dark_variants: dict[str, str] = {}

    def replace(match: re.Match) -> str:
        tool = pandoc.TOOLS[match.group(1)]
        block_content = match.group(6)
        caption = match.group(3) if match.group(3) else ""
        attributes = (match.group(5) or "").strip()
        formatting = attributes if attributes.startswith("{") else f"{{ {attributes} }}" if attributes else ""
        if match.group(1) == "mermaid":
            svgs = [
                pandoc.render_mermaid_svg(block_content, mermaid_theme) for mermaid_theme in mermaid_themes
            ]
            url = _data_url(svgs[0])
            for svg in svgs[1:]:
                dark_variants[url] = _data_url(svg)
        else:
            url = _data_url(str(tool.render(block_content)))
        return f"""
![{caption}]({url}){formatting}"""

    return pandoc.diagram_fence_pattern().sub(replace, markdown), dark_variants


def embed_dark_variants(html: str, dark_variants: dict[str, str]) -> str:
    """Wrap Mermaid images in ``<picture>`` elements that pick the dark SVG.

    The browser chooses the ``<source>`` with the dark SVG when the operating
    system asks for a dark color scheme, and falls back to the light image
    otherwise. The figure, caption and identifier that pandoc built around
    the ``<img>`` stay untouched, because only the image element is wrapped.

    :param html: Rendered HTML document.
    :param dark_variants: Map from the light Mermaid data URL to its dark
        variant, as produced by :func:`embed_diagrams_html`.
    :returns: HTML with every mapped ``<img>`` wrapped in a ``<picture>``.
    """
    for light, dark in dark_variants.items():
        pattern = re.compile(f'(<img\\b[^>]*\\bsrc="){re.escape(light)}("[^>]*/?>)')
        html = pattern.sub(
            # The replacement is built in a callback, so the data URLs land in
            # the output verbatim and never read as backreferences.
            lambda m, light=light, dark=dark: (
                f'<picture><source media="(prefers-color-scheme: dark)" srcset="{dark}" />'
                f"{m.group(1)}{light}{m.group(2)}</picture>"
            ),
            html,
        )
    return html


def render_markdown_html(markdown: str, tmp_files: list[FileIO] | None = None) -> bytes:
    """Render a Markdown document to standalone HTML.

    Runs the same pipeline stages as the PDF path where they apply: front
    matter cleanup, diagram embedding, HedgeDoc upload rewriting and the
    bibliography heading. The diagrams leave as data URLs, so nothing here
    collects temporary files; the `tmp_files` parameter exists only to keep
    the call sites symmetric with :func:`pandoc.render_markdown`.

    :param markdown: Markdown document.
    :param tmp_files: Unused; accepted for call-site symmetry.
    :returns: The standalone HTML document as UTF-8 bytes.
    :raises ValueError: if the document names an unsupported `theme`.
    :raises subprocess.CalledProcessError: if pandoc or a diagram command
        fails.
    """
    theme = resolve_theme(markdown)
    markdown, metadata = prepare_markdown_html(markdown)
    markdown, dark_variants = embed_diagrams_html(markdown, theme)
    markdown = pandoc.embed_images(markdown)
    markdown = pandoc.append_references(markdown, metadata)

    command = determine_pandoc_html_arguments(metadata, theme)
    process = subprocess.Popen(  # noqa: S603
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stdout, stderr = process.communicate(input=markdown.encode())
    if process.returncode != 0:
        raise subprocess.CalledProcessError(process.returncode, " ".join(command), stdout, stderr)
    return embed_dark_variants(stdout.decode("utf-8"), dark_variants).encode("utf-8")
