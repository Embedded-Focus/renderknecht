"""Standalone HTML5 export, beside the PDF renderer in :mod:`renderknecht.renderers.pandoc`.

The HTML path reuses the PDF path's Markdown dialect, diagram fence handling,
citeproc setup, preamble and bibliography heading behavior, but none of its
LaTeX parts: the Eisvogel template, the LaTeX-only preamble keys and the
pandoc-latex-environment filter produce no output for HTML. Diagrams
are embedded as ``data:image/svg+xml;base64`` URLs, so the exported page
survives the end of the process that produced it and renders offline.
"""

import base64
import re
import subprocess

import yaml
from yaml import SafeLoader

from ..util.pandoc_wrapper import (
    DEFAULT_CONTENT_WIDTH,
    DEFAULT_HTML_THEME,
    DEFAULT_MERMAID_LOOK,
    HTML_THEMES,
    MERMAID_LOOKS,
    RESERVED_PRINT_VARIABLES,
    determine_pandoc_html_arguments,
)
from . import pandoc

#: Front-matter keys that only the LaTeX/PDF path consumes. The HTML writer
#: ignores them, and passing them through would print LaTeX as document text
#: or hand pandoc settings it cannot act on. Keys with the `titlepage-`
#: prefix (the LaTeX cover colors and logo) are dropped by prefix, the rest
#: by name. The plain `titlepage` key is not in this set: it is the shared
#: cover switch of the WeasyPrint print path, which reads it from the
#: merged metadata and ignores it here.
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


class UnsupportedThemeError(ValueError):
    """The document names a `theme` that :data:`HTML_THEMES` does not have."""


class UnsupportedMermaidLookError(ValueError):
    """The document names a `mermaid-look` that :data:`MERMAID_LOOKS` does not have."""


class UnsupportedContentWidthError(ValueError):
    """The document or the preamble sets a `content-width` that :func:`resolve_content_width` refuses."""


#: A CSS length for `content-width`: one decimal number and one unit, and
#: nothing else. The pattern also matches zero, so the caller rejects that.
#: The template puts the value into the stylesheet without escaping. For this
#: reason, the pattern must not let through a character that ends the CSS
#: rule, for example `;` or `}`.
_CONTENT_WIDTH = re.compile(r"(\d+(?:\.\d+)?|\.\d+)(?:px|em|rem|ch|vw|%)")


def resolve_theme(metadata: dict) -> str:
    """Return the HTML theme that the `theme` metadata key picks.

    Pass the metadata from :func:`prepare_markdown_html`, so that a `theme`
    in the preamble applies and the document's own key wins over it. A
    missing key or a null value means the default theme. Anything else must
    name a theme that exists.

    :param metadata: Merged preamble and document metadata.
    :returns: One of the keys of :data:`HTML_THEMES`.
    :raises UnsupportedThemeError: if the metadata names a theme that does
        not exist, or a value that is not a string.
    """
    theme = metadata.get("theme")
    if theme is None:
        theme = DEFAULT_HTML_THEME
    if not isinstance(theme, str) or theme not in HTML_THEMES:
        known = ", ".join(sorted(HTML_THEMES))
        raise UnsupportedThemeError(f"Unsupported theme: {theme!r}. Choose one of: {known}")
    return theme


def resolve_mermaid_look(metadata: dict) -> str:
    """Return the Mermaid look that the `mermaid-look` metadata key picks.

    Pass the metadata from :func:`prepare_markdown_html`, so that a
    `mermaid-look` in the preamble applies and the document's own key wins
    over it. A missing key or a null value means the default look. Anything
    else must name a look that exists.

    :param metadata: Merged preamble and document metadata.
    :returns: One of the keys of :data:`MERMAID_LOOKS`.
    :raises UnsupportedMermaidLookError: if the metadata names a look that
        does not exist, or a value that is not a string.
    """
    look = metadata.get("mermaid-look")
    if look is None:
        look = DEFAULT_MERMAID_LOOK
    if not isinstance(look, str) or look not in MERMAID_LOOKS:
        known = ", ".join(sorted(MERMAID_LOOKS))
        raise UnsupportedMermaidLookError(f"Unsupported mermaid-look: {look!r}. Choose one of: {known}")
    return look


def resolve_content_width(metadata: dict) -> str:
    """Return the maximum width of the HTML reading column that `content-width` picks.

    Pass the metadata from :func:`prepare_markdown_html`, so that a
    `content-width` in the preamble applies and the document's own key wins
    over it. A missing key or a null value gives the default width. A
    positive number is a width in pixels. A string must be `none` (no
    maximum width) or a positive number with one of the units `px`, `em`,
    `rem`, `ch`, `vw` or `%`. Spaces around the string do not matter.

    :param metadata: Merged preamble and document metadata.
    :returns: A value for the CSS `max-width` property that is safe to put
        into the stylesheet without escaping.
    :raises UnsupportedContentWidthError: if the value is a bool, a list, a
        number that is not positive, or any other string.
    """
    width = metadata.get("content-width")
    if width is None:
        return DEFAULT_CONTENT_WIDTH
    # YAML reads `true` as a bool, and bool is a subclass of int. Without the
    # bool check, `content-width: true` becomes a width of 1px.
    if isinstance(width, int | float) and not isinstance(width, bool) and width > 0:
        return f"{width}px"
    if isinstance(width, str):
        value = width.strip()
        if value == "none":
            return value
        if (match := _CONTENT_WIDTH.fullmatch(value)) and float(match.group(1)) > 0:
            return value
    raise UnsupportedContentWidthError(
        f"Unsupported content-width: {width!r}. Use a number of pixels, a length such as "
        "'60em' or '90%' (units: px, em, rem, ch, vw, %), or 'none'"
    )


def _prepare_metadata(
    document_yaml: str,
    drop_metadata_keys: frozenset[str] = frozenset(),
    allowed_metadata_keys: frozenset[str] | None = None,
) -> dict:
    """Build the pandoc metadata for the HTML export from the document's front matter.

    Merges the preamble under the document, so the document's keys win, then
    filters the merged result: `allowed_metadata_keys` keeps only the named
    keys (the web policy), otherwise the LaTeX-only keys and the keys named
    in `drop_metadata_keys` are dropped. Expands authors and replaces the
    `date: today` sentinel. The bundled preamble sets `link-citations:
    true`; a document that sets `link-citations: false` keeps its choice.

    The plain `titlepage` key is stripped from the preamble before the
    merge. It is the shared cover switch of the WeasyPrint print path: the
    print path consults the preamble's value at the preamble level through
    the preamble lookup, so a preamble value must not enter the merged
    metadata, where it would read as the document's own choice. A
    document-level `titlepage` survives the merge; the print path reads it
    from there. The print template's own variable names
    (:data:`renderknecht.util.pandoc_wrapper.RESERVED_PRINT_VARIABLES`)
    leave the merged metadata as well: pandoc exposes metadata to the
    template under the same names, so a CLI front matter could otherwise
    fake an operator setting such as the cover flag or a brand color.

    :param document_yaml: The raw YAML between the front-matter fences.
    :param drop_metadata_keys: Extra front-matter keys to drop when no
        allowlist is given.
    :param allowed_metadata_keys: The only keys that survive, or None for the
        drop-list behavior. An allowlist is the stricter policy: keys outside
        it never reach pandoc, so an untrusted document cannot carry a
        metadata key the caller did not review.
    :returns: The metadata dict that goes back into the document front matter.
    """
    document: dict = yaml.load(f"---\n{document_yaml}", Loader=SafeLoader) or {}
    preamble = {key: value for key, value in pandoc.load_preamble().items() if key != pandoc.TITLEPAGE_KEY}
    metadata = {**preamble, **document}
    # The template's variable names are renderer outputs, not document
    # settings; drop them before the front matter is rewritten, so pandoc
    # never parses them back into template variables.
    metadata = {key: value for key, value in metadata.items() if key not in RESERVED_PRINT_VARIABLES}
    if allowed_metadata_keys is not None:
        metadata = {key: value for key, value in metadata.items() if key in allowed_metadata_keys}
    else:
        metadata = {
            key: value
            for key, value in metadata.items()
            if key not in LATEX_ONLY_METADATA_KEYS
            and key not in drop_metadata_keys
            and not key.startswith("titlepage-")
        }
    metadata = pandoc.augment_authors(metadata, pandoc.load_authors()) or {}
    pandoc.resolve_today(metadata)
    return metadata


def prepare_markdown_html(
    markdown: str,
    *,
    drop_metadata_keys: frozenset[str] = frozenset(),
    allowed_metadata_keys: frozenset[str] | None = None,
) -> tuple[str, dict]:
    """Parse the document front matter and rewrite it for the HTML export.

    A document without front matter gets the preamble too, like in the PDF
    path, so a `theme` or `lang` in the preamble applies to it.

    :param markdown: Markdown document with optional YAML front matter.
    :param drop_metadata_keys: Extra front-matter keys to drop, for the
        untrusted-input renders. See :func:`_prepare_metadata`.
    :param allowed_metadata_keys: The only front-matter keys to keep, or None
        for the drop-list behavior. See :func:`_prepare_metadata`.
    :returns: Tuple of the enriched markdown (front matter replaced with the
        cleaned metadata) and the metadata dict.
    """
    markdown = pandoc.with_front_matter(markdown)
    match = pandoc.FRONT_MATTER.match(markdown)
    assert match is not None  # with_front_matter guarantees a block
    metadata = _prepare_metadata(match.group(1), drop_metadata_keys, allowed_metadata_keys)
    enriched = f"---\n{yaml.dump(metadata, default_flow_style=False, indent=2)}---"
    return markdown[: match.start()] + enriched + markdown[match.end() :], metadata


#: The start tag of the root element of an SVG document.
_SVG_ROOT = re.compile(r"<svg\b[^>]*>")

#: One attribute of an SVG start tag. Group 1 is the name. Group 2 holds a
#: value in double quotes, group 3 a value in single quotes.
_SVG_ATTRIBUTE = re.compile(r"""\s([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def fix_mermaid_svg_size(svg: str) -> str:
    """Give a Mermaid SVG the size at which Mermaid drew it.

    Mermaid sets `width="100%"` on the root element and no height. Inside an
    ``<img>``, such an SVG has an aspect ratio but no size of its own, so the
    browser stretches it to the full width of the column. A diagram then
    grows with the window, and its labels get much larger than the text
    around it. This function replaces a missing or relative width with the
    width of the `viewBox`, in pixels, and sets the matching height. The
    browser then shows the diagram at its drawn size, where its labels match
    the page text. The `max-width: 100%` rule of github-markdown-css still
    makes it narrower in a narrow column.

    :param svg: SVG document from Mermaid.
    :returns: The SVG with a fixed width and height on its root element. The
        SVG comes back unchanged if its root element already has a fixed
        width, or has no `viewBox` with four numbers and a positive size.
    """
    root = _SVG_ROOT.search(svg)
    if root is None:
        return svg
    tag = root.group(0)
    attributes = {
        m.group(1): m.group(2) if m.group(2) is not None else m.group(3) for m in _SVG_ATTRIBUTE.finditer(tag)
    }
    width = attributes.get("width")
    if width is not None and not width.strip().endswith("%"):
        return svg
    # The viewBox is "min-x min-y width height", with spaces or commas.
    box = re.split(r"[\s,]+", attributes.get("viewBox", "").strip())
    try:
        if len(box) != 4 or float(box[2]) <= 0 or float(box[3]) <= 0:
            return svg
    except ValueError:
        return svg

    # Drop the old size attributes, then add the fixed size behind `<svg`.
    sized = _SVG_ATTRIBUTE.sub(lambda m: "" if m.group(1) in ("width", "height") else m.group(0), tag)
    sized = f'<svg width="{box[2]}" height="{box[3]}"{sized[len("<svg") :]}'
    return svg[: root.start()] + sized + svg[root.end() :]


def _data_url(svg: str) -> str:
    """Encode an SVG document as a `data:image/svg+xml;base64` URL.

    :param svg: SVG document text.
    :returns: The data URL that replaces the diagram's image reference.
    """
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def embed_diagrams_html(markdown: str, theme: str, look: str) -> tuple[str, dict[str, str]]:
    """Replace diagram code blocks with image references to data URLs.

    The fence parsing and the caption/attribute handling are the PDF path's
    (through :func:`pandoc.diagram_fence_pattern`), but the diagrams land in
    the markdown as data URLs instead of temporary files, so the exported
    HTML keeps working after the process and its temporary directory are
    gone. GraphViz and PlantUML always render their own SVG palette; Mermaid
    renders one SVG per Mermaid theme that :data:`MERMAID_LOOKS` names for
    the palettes of the active document theme, with its colors baked in.
    Each Mermaid SVG gets its drawn size through
    :func:`fix_mermaid_svg_size`, so it does not grow with the column.

    :param markdown: Markdown to process.
    :param theme: One of the keys of :data:`HTML_THEMES`.
    :param look: One of the keys of :data:`MERMAID_LOOKS`, from
        :func:`resolve_mermaid_look`.
    :returns: Tuple of the markdown with diagram blocks replaced by image
        references, and a map from the light Mermaid data URL to its dark
        variant. The map is empty unless the theme is `system`; the HTML
        post-processing in :func:`embed_dark_variants` consumes it.
    :raises subprocess.CalledProcessError: if a diagram command fails.
    """
    _, color_scheme = HTML_THEMES[theme]
    mermaid_themes = [MERMAID_LOOKS[look][palette] for palette in color_scheme.split()]
    dark_variants: dict[str, str] = {}

    def replace(match: re.Match) -> str:
        tool = pandoc.TOOLS[match.group(1)]
        block_content = match.group(6)
        caption = match.group(3) if match.group(3) else ""
        if match.group(1) == "mermaid":
            svgs = [
                fix_mermaid_svg_size(pandoc.render_mermaid_svg(block_content, mermaid_theme, look=look))
                for mermaid_theme in mermaid_themes
            ]
            url = _data_url(svgs[0])
            for svg in svgs[1:]:
                dark_variants[url] = _data_url(svg)
        else:
            url = _data_url(str(tool.render(block_content)))
        return pandoc.diagram_image(caption, url, match.group(5) or "")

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


def render_markdown_html(markdown: str) -> bytes:
    """Render a Markdown document to standalone HTML.

    Runs the same pipeline stages as the PDF path where they apply: front
    matter cleanup, diagram embedding and the bibliography heading. The
    diagrams leave as data URLs, so nothing here collects temporary files.

    :param markdown: Markdown document.
    :returns: The standalone HTML document as UTF-8 bytes.
    :raises UnsupportedThemeError: if the document or the preamble names an
        unsupported `theme`.
    :raises UnsupportedMermaidLookError: if the document or the preamble names
        an unsupported `mermaid-look`.
    :raises UnsupportedContentWidthError: if the document or the preamble
        names an unsupported `content-width`.
    :raises subprocess.CalledProcessError: if pandoc or a diagram command
        fails.
    """
    markdown, metadata = prepare_markdown_html(markdown)
    theme = resolve_theme(metadata)
    look = resolve_mermaid_look(metadata)
    content_width = resolve_content_width(metadata)
    markdown, dark_variants = embed_diagrams_html(markdown, theme, look)
    markdown = pandoc.append_references(markdown, metadata)

    command = determine_pandoc_html_arguments(metadata, theme, content_width)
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
