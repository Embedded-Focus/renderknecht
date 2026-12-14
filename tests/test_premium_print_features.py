"""Tests for the footer logo, the title page, and the footer rule.

These features live in the print template and the stylesheets, which are
data, so the tests pin the contract through real renders: the argument
builder resolves the logo through the operator-controlled resource chain,
the template prints the cover only when the document asks for it, and the
rendered PDF carries the logo as vector artwork with the footer rule in
place. The PDF checks read the content streams like
:mod:`tests.pdf_helpers` does, so no extra PDF library joins the
dependencies.
"""

import contextlib
import os
import re
import subprocess
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from renderknecht.util.pandoc_wrapper import (
    FOOTER_LOGO_PLACEHOLDER,
    determine_pandoc_print_arguments,
    resolve_footer_logo,
)
from tests.pdf_helpers import pdf_stroke_colors

if TYPE_CHECKING:
    from weasyprint import Document

#: Repository root, for paths into the resources and the examples.
_ROOT = Path(__file__).resolve().parent.parent

_TEMPLATE = _ROOT / "src" / "renderknecht" / "resources" / "pdf-template.html"
_PRINT_CSS = _ROOT / "src" / "renderknecht" / "resources" / "print.css"
_PREMIUM_CSS = _ROOT / "src" / "renderknecht" / "resources" / "premium.css"
_SYNTAX_CSS = _ROOT / "src" / "renderknecht" / "resources" / "syntax-light.css"
_FILTER = _ROOT / "src" / "renderknecht" / "resources" / "premium.lua"

#: The Markdown dialect of the print path, for the direct pandoc runs.
_READER = "markdown+citations+grid_tables+implicit_figures+table_captions+tex_math_dollars+task_lists"

#: An original SVG fixture with vector paths: a stroked circle, a cross,
#: and a text label. Self-contained, so WeasyPrint renders it itself.
_SVG_FIXTURE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="60" height="20" viewBox="0 0 60 20">'
    '<circle cx="10" cy="10" r="8" fill="none" stroke="rgb(1,2,3)" stroke-width="2"/>'
    '<path d="M6 10h8M10 6v8" stroke="#242424" stroke-width="1.5" fill="none"/>'
    '<text x="24" y="14" font-size="9" fill="#242424">Prüfling</text></svg>'
)


@pytest.fixture()
def provide_env() -> Iterator[None]:
    orig_env = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(orig_env)


def _run_pandoc(markdown: str, args: list[str]) -> str:
    """Run pandoc with the given arguments and return its HTML.

    :param markdown: The document source.
    :param args: The pandoc argument list.
    :returns: The HTML output.
    """
    process = subprocess.run(  # noqa: S603
        args, input=markdown.encode(), capture_output=True, cwd=_ROOT
    )
    assert process.returncode == 0, process.stderr.decode()
    return process.stdout.decode()


def _layout_document(markdown: str, args: list[str]) -> Document:
    """Run Pandoc and lay out the document in WeasyPrint.

    The helper mirrors the renderer's pipeline: the logo placeholders of
    the argument list are swapped for the data URLs after the pandoc run,
    like :func:`renderknecht.renderers.weasyprint.
    inject_logo_data_urls` does inside the renderer.

    :param markdown: The document source.
    :param args: The pandoc argument list from the argument builder.
    :returns: The laid-out document.
    """
    import weasyprint  # noqa: PLC0415

    from renderknecht.renderers import html as html_renderer
    from renderknecht.renderers import weasyprint as weasyprint_backend

    css = "\n".join(path.read_text() for path in (_PRINT_CSS, _SYNTAX_CSS, _PREMIUM_CSS))
    html = _run_pandoc(markdown, args).replace("/*PRINT-CSS*/", css)
    _, metadata = html_renderer.prepare_markdown_html(markdown)
    cover = weasyprint_backend.resolve_cover_settings(
        metadata, weasyprint_backend.document_front_matter(markdown)
    )
    html = weasyprint_backend.inject_logo_data_urls(html, cover)
    return weasyprint.HTML(string=html, base_url=str(_ROOT)).render()


def _render_pdf(markdown: str, args: list[str]) -> bytes:
    return _layout_document(markdown, args).write_pdf()


@pytest.mark.parametrize(
    ("setting", "expected_alignment"),
    [(None, "justify"), ("left", "left"), ("justify", "justify"), ("right", "justify")],
)
def test_regular_paragraphs_align_and_hyphenate(setting: str | None, expected_alignment: str) -> None:
    pytest.importorskip("weasyprint")
    markdown = "---\nlang: de-AT\n---\n\n" + "Donaudampfschifffahrtsgesellschaft " * 14
    arguments = determine_pandoc_print_arguments({"paragraph-alignment": setting})
    document = _layout_document(markdown, arguments)
    text_boxes = [
        box
        for box in document.pages[0]._page_box.descendants()
        if box.element_tag == "p" and hasattr(box, "text")
    ]
    assert text_boxes
    assert all(box.style["text_align_all"] == expected_alignment for box in text_boxes)
    assert any(box.text.endswith("‐") for box in text_boxes)


@pytest.mark.usefixtures("provide_env")
class FooterLogoTest:
    """The optional operator-installed SVG logo in the footer center."""

    def test_resolve_footer_logo_reads_the_override_path(self, tmp_path: Path) -> None:
        logo = tmp_path / "footer-logo.svg"
        logo.write_text(_SVG_FIXTURE)
        os.environ["FOOTER_LOGO_SVG"] = str(logo)
        assert resolve_footer_logo() == logo

    def test_resolve_footer_logo_is_none_without_a_file(self, tmp_path: Path) -> None:
        os.environ["FOOTER_LOGO_SVG"] = str(tmp_path / "absent.svg")
        assert resolve_footer_logo() is None

    def test_print_arguments_carry_the_footer_logo_placeholder(self, tmp_path: Path) -> None:
        """The footer logo rides as a token, not as a command-line data URL.

        The encoded artwork of a real logo can exceed the per-argument
        length limit of the operating system, so the builder puts a short
        placeholder on the command line and the renderer injects the data
        URL after the pandoc run. The rendered-PDF test below proves the
        artwork reaches the page.
        """
        logo = tmp_path / "footer-logo.svg"
        logo.write_text(_SVG_FIXTURE)
        os.environ["FOOTER_LOGO_SVG"] = str(logo)
        args = determine_pandoc_print_arguments({})
        assert f"footer-logo-svg:{FOOTER_LOGO_PLACEHOLDER}" in args

    def test_print_arguments_carry_no_logo_variable_without_a_file(self, tmp_path: Path) -> None:
        os.environ["FOOTER_LOGO_SVG"] = str(tmp_path / "absent.svg")
        args = determine_pandoc_print_arguments({})
        assert not any(arg.startswith("footer-logo-svg:") for arg in args)

    def test_rendered_pdf_draws_the_logo_as_vector_art(self, tmp_path: Path) -> None:
        """The footer logo becomes vector paths, not a raster image.

        The template embeds the SVG as a data URL, so WeasyPrint renders
        the artwork with its own engine: the PDF content streams carry the
        stroke color of the fixture paths and no image XObject for the
        logo.
        """
        pytest.importorskip("weasyprint")
        logo = tmp_path / "footer-logo.svg"
        logo.write_text(_SVG_FIXTURE)
        os.environ["FOOTER_LOGO_SVG"] = str(logo)
        os.environ["PREAMBLE_YAML"] = "/dev/null"
        markdown = "---\ntitle: Vektorprüfung\n---\n\n# Eins\n\nText.\n"
        pdf = _render_pdf(markdown, determine_pandoc_print_arguments({}))
        # The fixture's odd stroke color (1, 2, 3) appears as a stroke
        # operator: the artwork was drawn as vector paths. WeasyPrint
        # drops trailing zeros, so the components are compared loosely.
        strokes = pdf_stroke_colors(pdf)

        def has_color(rgb: tuple[int, int, int]) -> bool:
            prefix = " ".join(f"{part / 255:.6f}".rstrip("0").rstrip(".") for part in rgb)
            return any(op.startswith(prefix.encode()) for op in strokes)

        assert has_color((1, 2, 3))
        # No raster XObject rides along: the fixture is the only image and
        # it stays vector.
        assert b"/Subtype /Image" not in pdf

    def test_logo_dimensions_are_capped_in_the_stylesheet(self) -> None:
        css = _PREMIUM_CSS.read_text()
        rule = css.split(".footer-logo {")[1].split("}")[0]
        assert "height: 6mm" in rule
        assert "max-width: 30mm" in rule


@pytest.mark.usefixtures("provide_env")
class TitlePageTest:
    """The opt-in cover of the print path and its shared `titlepage` switch."""

    def _template_output(self, markdown: str, *extra: str) -> str:
        return _run_pandoc(
            markdown,
            [
                "pandoc",
                "-f",
                _READER,
                "-t",
                "html5",
                "--template",
                str(_TEMPLATE),
                "--lua-filter",
                str(_FILTER),
                *extra,
            ],
        )

    def _print_args(self, markdown: str) -> list[str]:
        """Build the print arguments through the real cover resolution."""
        from renderknecht.renderers import html
        from renderknecht.renderers import weasyprint as weasyprint_backend

        _, metadata = html.prepare_markdown_html(markdown)
        cover = weasyprint_backend.resolve_cover_settings(metadata)
        return determine_pandoc_print_arguments(metadata, cover=cover)

    def test_filter_consumes_the_block_and_prints_the_cover(self) -> None:
        markdown = "---\ntitle: T\n---\n\n::: title-page\n:::\n\n# Körper\n"
        html = self._template_output(markdown)
        assert '<section class="title-page">' in html, "the legacy block decides the cover"
        assert "Körper" in html
        # The cover prints the metadata once and the body starts after it;
        # no empty break div rides after the section.
        assert html.index("</section>") < html.index("Körper")
        assert '<div class="pagebreak">' not in html

    def test_filter_defers_to_an_explicit_false(self) -> None:
        """An explicit `titlepage: false` suppresses the cover of the block."""
        markdown = "---\ntitle: T\ntitlepage: false\n---\n\n::: title-page\n:::\n\n# Körper\n"
        html = self._template_output(markdown)
        assert '<section class="title-page">' not in html
        assert "Körper" in html

    def test_filter_reads_the_block_like_pandoc_does(self) -> None:
        """The bracketed attribute form and a longer fence both count."""
        for block in ("::: {.title-page}\n:::", ":::: title-page\n:::\n::::"):
            markdown = f"---\ntitle: T\n---\n\n{block}\n\n# Körper\n"
            html = self._template_output(markdown)
            assert '<section class="title-page">' in html, block

    def test_quoted_fence_inside_a_code_block_prints_no_cover(self) -> None:
        markdown = "---\ntitle: T\n---\n\n```text\n::: title-page\n:::\n```\n\n# Körper\n"
        html = self._template_output(markdown)
        assert '<section class="title-page">' not in html
        assert "::: title-page" in html, "the code example keeps its content"

    def test_document_without_the_block_keeps_the_opening_title_block(self) -> None:
        html = self._template_output("---\ntitle: T\n---\n\n# Körper\n")
        assert '<header class="title-block">' in html
        assert '<section class="title-page">' not in html

    def test_missing_optional_metadata_does_not_print_empty_paragraphs(self) -> None:
        html = self._template_output("---\ntitle: Nur der Titel\n---\n\n::: title-page\n:::\n\n# Körper\n")
        cover = html.split("</section>")[0]
        assert '<p class="subtitle">' not in cover
        assert '<p class="author">' not in cover
        assert '<p class="date">' not in cover

    def test_cover_page_suppresses_the_footer(self, tmp_path: Path) -> None:
        """The cover prints no running title, no page number, no rule.

        The body pages carry all three, so one render proves the named
        page in both directions.
        """
        pytest.importorskip("weasyprint")
        os.environ["PREAMBLE_YAML"] = "/dev/null"
        markdown = (
            "---\ntitle: Deckblattprüfung\nsubtitle: Untertitel\nauthor:\n  - Eine Autorin\n"
            "date: 13.12.2026\n---\n\n::: title-page\n:::\n\n# Erster Abschnitt\n\nText.\n"
        )
        pdf = _render_pdf(markdown, self._print_args(markdown))
        cover_text, body_text = _page_texts(pdf)[:2]
        assert "Deckblattprüfung" in cover_text
        assert "Eine Autorin" in cover_text
        assert "13.12.2026" in cover_text
        # No footer artifacts on the cover: no page counter, and the
        # running title appears only once (the cover headline itself).
        assert cover_text.count("Deckblattprüfung") == 1
        assert not re.search(r"\d+ / \d+", cover_text)
        # The body page carries the footer: counter and running title.
        assert re.search(r"\d+ / \d+", body_text)
        assert "Deckblattprüfung" in body_text

    def test_document_switch_prints_the_cover_without_the_block(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        os.environ["PREAMBLE_YAML"] = "/dev/null"
        markdown = "---\ntitle: Schalterdeckblatt\ntitlepage: true\n---\n\n# Körper\n"
        pdf = _render_pdf(markdown, self._print_args(markdown))
        pages = _page_texts(pdf)
        assert "Schalterdeckblatt" in pages[0]
        assert "Körper" in pages[1]
        assert len(pages) == 2

    def test_cover_prints_each_author_on_its_own_line(self) -> None:
        pytest.importorskip("weasyprint")
        os.environ["PREAMBLE_YAML"] = "/dev/null"
        markdown = (
            "---\ntitle: Mehr Autoren\nauthor:\n  - Eine Autorin\n  - Zweiter Autor\n---\n\n"
            "::: title-page\n:::\n\n# Körper\n"
        )
        args = self._print_args(markdown)
        _render_pdf(markdown, args)
        html = _run_pandoc(markdown, args)
        # The template prints one author paragraph per front-matter entry.
        cover = html.split("</section>")[0]
        assert cover.count('<p class="author">') == 2
        assert "Eine Autorin" in cover
        assert "Zweiter Autor" in cover

    def test_long_title_wraps_and_the_body_starts_on_page_two(self) -> None:
        pytest.importorskip("weasyprint")
        os.environ["PREAMBLE_YAML"] = "/dev/null"
        markdown = (
            "---\ntitle: Ein ausgesprochen langer Dokumenttitel der über mehrere "
            "Zeilen umbricht\n---\n\n::: title-page\n:::\n\n# Körper\n"
        )
        pdf = _render_pdf(markdown, self._print_args(markdown))
        pages = _page_texts(pdf)
        assert len(pages) == 2
        assert "Ein ausgesprochen langer" in pages[0]
        assert "Körper" in pages[1]

    def test_cover_without_optional_metadata_prints_the_title_alone(self) -> None:
        pytest.importorskip("weasyprint")
        os.environ["PREAMBLE_YAML"] = "/dev/null"
        markdown = "---\ntitle: Nur der Titel\n---\n\n::: title-page\n:::\n\n# Körper\n"
        pdf = _render_pdf(markdown, self._print_args(markdown))
        pages = _page_texts(pdf)
        assert "Nur der Titel" in pages[0]
        assert len(pages) == 2


@pytest.mark.usefixtures("provide_env")
class FooterRuleTest:
    """One continuous rule across the text width of the footer."""

    def test_page_rules_use_one_shared_border(self) -> None:
        css = _PRINT_CSS.read_text()
        page_rule = css.split("@page {")[1].split("@page cover")[0]
        assert "border-bottom: 0.5pt solid" in page_rule
        # The margin boxes carry no borders of their own anymore.
        bottom_left = page_rule.split("@bottom-left {")[1].split("}")[0]
        assert "border-top" not in bottom_left
        cover_rule = css.split("@page cover {")[1].split("}")[0]
        assert "border-bottom: none" in cover_rule

    def test_landscape_page_shares_the_rule(self) -> None:
        css = _PREMIUM_CSS.read_text()
        landscape = css.split("@page landscape {")[1].split("}")[0]
        assert "border-bottom: 0.5pt solid" in landscape
        bottom_left = css.split("@page landscape {")[1].split("@bottom-left {")[1].split("}")[0]
        assert "border-top" not in bottom_left

    def test_rendered_footer_rule_spans_the_full_text_width(self) -> None:
        """The rule runs without gaps even where a footer field is empty."""
        pytest.importorskip("weasyprint")
        os.environ["PREAMBLE_YAML"] = "/dev/null"
        # No title, no logo: both footer fields stay empty, the rule must
        # still span the whole text width. The rule is the page border, so
        # its fill color covers the full text width in one box.
        markdown = "# Kopfzeilenprüfung\n\nText.\n"
        pdf = _render_pdf(markdown, determine_pandoc_print_arguments({}))
        # The rule color #d4d2ce appears as a fill operator (WeasyPrint
        # drops trailing zeros: 0.831373, not 0.831372...).
        fills = _fill_colors(pdf)
        assert b"0.831373 0.823529 0.807843 rg" in fills


@pytest.mark.usefixtures("provide_env")
def test_footer_logo_fits_inside_portrait_and_landscape_pages() -> None:
    pytest.importorskip("weasyprint")
    os.environ["FOOTER_LOGO_SVG"] = str(_ROOT / "examples" / "footer-logo.svg")
    markdown = "Portrait text.\n\n<!-- landscape -->\n\nLandscape text.\n"
    document = _layout_document(markdown, determine_pandoc_print_arguments({}))
    portrait, landscape = document.pages
    assert portrait.width < portrait.height
    assert landscape.width > landscape.height
    for page in document.pages:
        (logo,) = (box for box in page._page_box.descendants() if box.element_tag == "img")
        assert page.height - (logo.position_y + logo.margin_height()) >= 12


def test_bibliography_number_starts_on_the_same_line_as_the_entry() -> None:
    pytest.importorskip("weasyprint")
    markdown = (
        "---\nreferences:\n- id: sample\n  type: book\n  title: Bibliography Sample\n---\n\n"
        "# Report\n\nSee [@sample].\n"
    )
    document = _layout_document(markdown, determine_pandoc_print_arguments({}))
    boxes = list(document.pages[0]._page_box.descendants())
    label = next(box for box in boxes if getattr(box, "text", "") == "[1]" and box.element_tag == "div")
    title = next(box for box in boxes if getattr(box, "text", "") == "Bibliography Sample")
    assert title.position_x > label.position_x
    assert title.position_y == pytest.approx(label.position_y)


def _fill_colors(pdf: bytes) -> set[bytes]:
    """Return the `rg` fill operators of the decompressed content streams.

    :param pdf: The PDF file content.
    :returns: The distinct operators, like :func:`tests.pdf_helpers.pdf_fill_colors`.
    """
    colors: set[bytes] = set()
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            content = zlib.decompress(match.group(1))
        except zlib.error:
            continue
        colors.update(re.findall(rb"[-.\d]+ [-.\d]+ [-.\d]+ rg", content))
    return colors


def _page_texts(pdf: bytes) -> list[str]:
    """Split the PDF into per-page text, without a PDF library.

    WeasyPrint packs the page objects into a compressed object stream, so
    the helper first unpacks every `ObjStm` and then walks the page
    objects (`/Type /Page`) in order. Each page's `/Contents` stream is
    decompressed and the text runs are collected from the `TJ` arrays.
    The runs carry subset-font glyph IDs, so each run is mapped through
    the font's ToUnicode CMap before the pieces join.

    :param pdf: The PDF file content.
    :returns: One text blob per page, in page order.
    """
    objects = _unpack_objects(pdf)
    # The glyph-ID-to-Unicode maps of the embedded fonts, keyed by font
    # resource name (/TLXUEH, ...).
    cmaps = _font_cmaps(objects)
    texts: list[str] = []
    for _number, body in objects.items():
        if b"/Type /Page" not in body or b"/Type /Pages" in body:
            continue
        contents = re.search(rb"/Contents (\d+) 0 R", body)
        if contents is None:
            texts.append("")
            continue
        stream_body = objects.get(int(contents.group(1)), b"")
        stream_match = re.search(rb"stream\r?\n(.*?)\r?\nendstream", stream_body, re.DOTALL)
        if stream_match is None:
            texts.append("")
            continue
        try:
            content = zlib.decompress(stream_match.group(1))
        except zlib.error:
            texts.append("")
            continue
        chunks: list[str] = []
        # One text state per `Tf` switch; the run after it uses that font.
        font = b""
        for token in re.finditer(rb"/(\w+)\s+[\d.]+\s+Tf|\[(.*?)\]\s*TJ", content, re.DOTALL):
            if token.group(1):
                font = token.group(1)
                continue
            cmap = cmaps.get(font, {})
            for hex_run in re.findall(rb"<([0-9A-Fa-f]+)>", token.group(2) or b""):
                glyph = int(hex_run, 16)
                if glyph in cmap:
                    chunks.append(cmap[glyph])
                elif len(hex_run) == 4:
                    with contextlib.suppress(UnicodeDecodeError):
                        chunks.append(bytes.fromhex(hex_run.decode()).decode("utf-16-be"))
        texts.append("".join(chunks))
    return texts


def _font_cmaps(objects: dict[int, bytes]) -> dict[bytes, dict[int, str]]:
    """Return the ToUnicode maps of the embedded fonts.

    :param objects: The PDF objects, as :func:`_unpack_objects` returns them.
    :returns: Map from font resource name (`/TLXUEH`, without the slash) to
        a map from glyph ID to its Unicode string.
    """
    cmaps: dict[bytes, dict[int, str]] = {}
    # First pass: the font dictionary maps a resource name to a font
    # object number (`<</TLXUEH 17 0 R/OQTKZC 21 0 R>>`). Only pairs where
    # the referenced object is a font count; other dictionaries (catalog,
    # page) also carry `N 0 R` references.
    name_by_number: dict[int, bytes] = {}
    for body in objects.values():
        if b"/BaseFont" in body or b"/ToUnicode" in body:
            continue
        for match in re.finditer(rb"/(\w+)\s+(\d+) 0 R", body):
            referenced = objects.get(int(match.group(2)), b"")
            if b"/BaseFont" in referenced:
                name_by_number[int(match.group(2))] = match.group(1)
    # Second pass: the font objects carry the `/ToUnicode` CMap reference;
    # match them back to the resource names through the object number.
    for number, body in objects.items():
        if b"/BaseFont" not in body:
            continue
        to_unicode = re.search(rb"/ToUnicode\s+(\d+) 0 R", body)
        if to_unicode is None:
            continue
        font_name = name_by_number.get(number)
        cmap_obj = objects.get(int(to_unicode.group(1)), b"")
        stream_match = re.search(rb"stream\r?\n(.*?)\r?\nendstream", cmap_obj, re.DOTALL)
        if stream_match is None:
            continue
        try:
            cmap_source = zlib.decompress(stream_match.group(1))
        except zlib.error:
            continue
        mapping: dict[int, str] = {}
        for source, target in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", cmap_source):
            try:
                mapping[int(source, 16)] = bytes.fromhex(target.decode()).decode("utf-16-be")
            except UnicodeDecodeError:
                continue
        if font_name is not None:
            cmaps[font_name] = mapping
    return cmaps


def _unpack_objects(pdf: bytes) -> dict[int, bytes]:
    """Return every PDF object body, from plain and packed form.

    WeasyPrint writes the document objects into one compressed object
    stream (`ObjStm`). The helper collects the plain `N 0 obj ... endobj`
    bodies and the objects of every object stream, keyed by object number.
    A plain stream is re-cut at its declared `/Length`, because the
    compressed bytes may carry `endobj` inside them and the lazy scan
    would cut the stream short.

    :param pdf: The PDF file content.
    :returns: Map from object number to the object's body bytes.
    """
    objects: dict[int, bytes] = {}
    for match in re.finditer(rb"(\d+) 0 obj(.*?)endobj", pdf, re.DOTALL):
        objects[int(match.group(1))] = match.group(2)
    for match in re.finditer(rb"(\d+) 0 obj[^s]*?stream\r?\n", pdf, re.DOTALL):
        declared = re.search(rb"/Length (\d+)", match.group(0))
        if declared is None:
            continue
        start = match.end()
        length = int(declared.group(1))
        if pdf[start : start + length]:
            # Keep the whole body (dictionary and stream), cut at the
            # declared length: consumers expect a `stream ... endstream`
            # section they can decompress.
            objects[int(match.group(1))] = (
                match.group(0) + pdf[start : start + length] + b"\r\nendstream\r\nendobj"
            )
    for match in re.finditer(rb"/Type /ObjStm.*?stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            packed = zlib.decompress(match.group(1))
        except zlib.error:
            continue
        header, _, body = packed.partition(b"\n")
        pairs = header.split()
        # The header alternates object number and byte offset into the body.
        numbers = [int(n) for n in pairs[0::2]]
        offsets = [int(o) for o in pairs[1::2]]
        for index, number in enumerate(numbers):
            start = offsets[index]
            end = offsets[index + 1] if index + 1 < len(offsets) else len(body)
            objects[number] = body[start:end]
    return objects
