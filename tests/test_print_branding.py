"""Tests for the shared cover switch and the operator branding of the print path.

The cover switch (`titlepage`) is shared with the LaTeX backend: a document
Boolean wins over the operator's custom preamble Boolean, which wins over
the legacy `::: title-page` block. The two Boolean levels are resolved
before the pandoc run; the premium filter owns the legacy level and reads
it from Pandoc's parsed blocks, so a fence quoted inside a code example
never prints a cover and the bracketed div form counts like the plain
form. The bundled preamble's `titlepage: true` counts as unset on the
print path, so existing renders keep their page count, while the LaTeX
path keeps it as its cover default. The cover colors and the cover logo
are operator settings with a local exception: a local document can set
its own cover formatting, and a local document may also carry the
`weasyprint-brand` body palette (a valid document key wins, per key).
A web pad can request or suppress a cover but cannot rebrand the render,
and the print template's own
variable names leave the CLI metadata before pandoc sees them. The PDF
checks reuse the content-stream helpers of
:mod:`tests.test_premium_print_features`, so no extra PDF library joins
the dependencies.
"""

import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from renderknecht.renderers import html, pandoc
from renderknecht.renderers import weasyprint as weasyprint_backend
from renderknecht.util.pandoc_wrapper import (
    COVER_LOGO_PLACEHOLDER,
    FOOTER_LOGO_PLACEHOLDER,
    CoverSettings,
    determine_pandoc_print_arguments,
    resolve_cover_logo,
    resolve_footer_logo,
)
from tests.pdf_helpers import pdf_stroke_colors
from tests.test_premium_print_features import (
    _ROOT,
    _SVG_FIXTURE,
    _fill_colors,
    _layout_document,
    _page_texts,
    _render_pdf,
)

pytestmark = pytest.mark.usefixtures("provide_env")


@pytest.fixture()
def provide_env() -> Iterator[None]:
    orig_env = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(orig_env)


_BUNDLED_RULE_RGB = (0xF2, 0x5C, 0x05)


def _rgb(rgb: tuple[int, int, int]) -> bytes:
    """Return a color as the `rg` operator text, tolerant of dropped zeros.

    WeasyPrint writes the color components with up to six decimals and
    drops trailing zeros (`1` for 1.000000), so the comparison strips them
    the same way.

    :param rgb: The RGB components, each 0 to 255.
    :returns: The operator text without the trailing `rg`, e.g.
        ``b"1 0.435294 0.392157"`` for ``#ff6f64``.
    """
    return " ".join(f"{part / 255:.6f}".rstrip("0").rstrip(".") for part in rgb).encode()


def _has_fill(fills: set[bytes], rgb: tuple[int, int, int]) -> bool:
    """Whether the fill operators of a PDF contain the given color."""
    return _rgb(rgb) + b" rg" in fills


def _write_preamble(tmp_path: Path, text: str) -> Path:
    """Write a custom preamble and point `PREAMBLE_YAML` at it.

    :param tmp_path: The test's temporary directory.
    :param text: The preamble YAML.
    :returns: The preamble path.
    """
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text(text)
    os.environ["PREAMBLE_YAML"] = str(preamble)
    return preamble


def _bundled_environment(tmp_path: Path) -> None:
    """Point the resource lookup at the bundled preamble.

    Every override is removed and the XDG config directory is emptied, so
    :func:`renderknecht.renderers.pandoc.load_preamble_source` falls through
    to the bundled file, as a deployment without operator configuration does.
    """
    os.environ.pop("PREAMBLE_YAML", None)
    os.environ.pop("RESOURCES_DIR", None)
    os.environ.pop("FOOTER_LOGO_SVG", None)
    xdg = tmp_path / "xdg"
    xdg.mkdir()
    os.environ["XDG_CONFIG_HOME"] = str(xdg)


def _print_args(markdown: str) -> list[str]:
    """Build the print arguments of one CLI render through the real resolution.

    The brand palette rides along like :func:`renderknecht.renderers.
    weasyprint.render_markdown_weasyprint` passes it, so a custom preamble
    with a `weasyprint-brand` mapping recolors the render here too. The
    leading front matter rides along as well, like the CLI route passes it:
    a valid document brand key wins over the preamble's.
    """
    _, metadata = html.prepare_markdown_html(markdown)
    cover = weasyprint_backend.resolve_cover_settings(
        metadata, weasyprint_backend.document_front_matter(markdown)
    )
    preamble, preamble_path = pandoc.load_preamble_source()
    brand = weasyprint_backend.resolve_brand_palette(
        preamble if preamble_path is not None else {},
        weasyprint_backend.document_front_matter(markdown),
    )
    return determine_pandoc_print_arguments(metadata, cover=cover, brand_palette=brand)


def _svg_with_stroke(rgb: tuple[int, int, int]) -> str:
    """Return a self-contained SVG logo that strokes its shape in `rgb`.

    :param rgb: The stroke color components, each 0 to 255.
    :returns: The SVG document text.
    """
    r, g, b = rgb
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="60" height="20" viewBox="0 0 60 20">'
        f'<circle cx="10" cy="10" r="8" fill="none" stroke="rgb({r},{g},{b})" stroke-width="2"/>'
        "</svg>"
    )


#: Stroke colors that tell the logo sources apart in a rendered PDF.
_DOC_LOGO_RGB = (1, 2, 3)  # _SVG_FIXTURE, the document's own logo
_OP_LOGO_RGB = (0, 200, 0)  # the operator preamble's cover logo
_OP_FOOTER_RGB = (0, 0, 200)  # the operator footer logo (FOOTER_LOGO_SVG)


def _render_real(markdown: str) -> bytes:
    """Render through the whole CLI pipeline, preparation included.

    :func:`tests.test_premium_print_features._render_pdf` feeds the raw
    document to pandoc, which is equivalent when the front matter carries
    no reserved names. The renderer prepares the front matter first, and
    the preparation strips the reserved names, so the guard tests render
    through this helper instead.
    """
    pytest.importorskip("weasyprint")
    html_document = weasyprint_backend.render_markdown_weasyprint(markdown)
    # The renderer wrote a full PDF; the helpers below read it back from
    # the bytes, so no temporary file is needed.
    return html_document


def _variables(args: list[str]) -> dict[str, str]:
    """Return the `--variable` settings of a pandoc argument list, keyed by name."""
    variables = {}
    for index, arg in enumerate(args):
        if arg == "--variable":
            name, _, value = args[index + 1].partition(":")
            variables[name] = value
    return variables


# The shared switch, resolved without a render


def test_resolve_cover_switch_decides_the_explicit_levels_only() -> None:
    resolve = pandoc.resolve_cover_switch
    assert resolve(True, False) is True, "the document Boolean wins"
    assert resolve(False, True) is False, "an explicit false wins at its level"
    assert resolve(None, True) is True, "the preamble Boolean decides without a document one"
    assert resolve(None, False) is False, "the preamble false suppresses the cover"
    assert resolve(None, None) is None, "no Boolean leaves the cover to the legacy block"
    assert resolve("yes", True) is True, "a non-Boolean document value counts as unset"
    assert resolve("yes", None) is None, "a non-Boolean document value counts as unset"


def test_explicit_bool_accepts_booleans_only() -> None:
    assert pandoc.explicit_bool(True) is True
    assert pandoc.explicit_bool(False) is False
    assert pandoc.explicit_bool(None) is None
    assert pandoc.explicit_bool("true") is None
    assert pandoc.explicit_bool(1) is None


# The legacy block, decided by the premium filter on Pandoc's parsed blocks


class LegacyCoverTest:
    """The legacy `::: title-page` block against real renders.

    The filter reads Pandoc's parsed blocks, so the detection covers every
    fence form the Markdown reader accepts and skips everything that is
    not a div. Each render runs through the real argument builder with no
    Boolean on either level, so the filter alone decides.
    """

    def _pages(self, tmp_path: Path, body: str) -> list[str]:
        _bundled_environment(tmp_path)
        markdown = f"---\ntitle: Altformprobe\n---\n\n{body}\n\n# Körper\n"
        return _page_texts(_render_pdf(markdown, _print_args(markdown)))

    def test_plain_block_prints_the_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        pages = self._pages(tmp_path, "::: title-page\n:::")
        assert len(pages) == 2
        assert "Altformprobe" in pages[0]

    def test_bracketed_attribute_block_prints_the_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        assert len(self._pages(tmp_path, "::: {.title-page}\n:::")) == 2

    def test_longer_fence_prints_the_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        assert len(self._pages(tmp_path, ":::: title-page\n:::\n::::")) == 2

    def test_quoted_fence_inside_a_code_block_prints_no_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        pages = self._pages(tmp_path, "```text\n::: title-page\n:::\n```")
        assert len(pages) == 1, "the code example is not a div"

    def test_multiple_blocks_produce_one_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        pages = self._pages(tmp_path, "::: title-page\n:::\n\n::: title-page\n:::")
        assert len(pages) == 2, "the second block leaves no second cover"

    def test_operator_false_beats_the_block(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "titlepage: false\n")
        markdown = "---\ntitle: Betreiberverneinung\n---\n\n::: title-page\n:::\n\n# Körper\n"
        pages = _page_texts(_render_pdf(markdown, _print_args(markdown)))
        assert len(pages) == 1
        assert "Betreiberverneinung" in pages[0]


# Cover precedence with real renders


class CoverPrecedenceTest:
    """The switch levels against the WeasyPrint print path."""

    def test_bundled_titlepage_true_prints_no_cover(self, tmp_path: Path) -> None:
        """The bundled preamble's cover default stays a LaTeX default.

        The bundled preamble carries `titlepage: true` for the LaTeX
        backend. The print path treats the value as unset, so a document
        without a cover request keeps the inline title block and its page
        count.
        """
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = "---\ntitle: Standardprobe\n---\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        pages = _page_texts(pdf)
        assert len(pages) == 1
        assert "Standardprobe" in pages[0]

    def test_document_true_prints_the_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = "---\ntitle: Schalterprobe\ntitlepage: true\n---\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        cover_text, body_text = _page_texts(pdf)[:2]
        assert "Schalterprobe" in cover_text
        assert "Körper" in body_text
        assert len(_page_texts(pdf)) == 2

    def test_document_false_beats_the_legacy_block(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = "---\ntitle: Unterdrückung\ntitlepage: false\n---\n\n::: title-page\n:::\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        pages = _page_texts(pdf)
        assert len(pages) == 1, "the explicit false suppresses the cover"
        assert "Unterdrückung" in pages[0]

    def test_document_false_beats_a_preamble_true(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "titlepage: true\n")
        markdown = "---\ntitle: Voreinstellung\ntitlepage: false\n---\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        assert len(_page_texts(pdf)) == 1

    def test_document_true_beats_a_preamble_false(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "titlepage: false\n")
        markdown = "---\ntitle: Gegenprobe\ntitlepage: true\n---\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        assert len(_page_texts(pdf)) == 2

    def test_preamble_true_prints_the_cover_when_the_document_is_silent(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "titlepage: true\n")
        markdown = "---\ntitle: Betreibervoreinstellung\n---\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        pages = _page_texts(pdf)
        assert len(pages) == 2
        assert "Betreibervoreinstellung" in pages[0]

    def test_preamble_false_beats_the_legacy_block(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "titlepage: false\n")
        markdown = "---\ntitle: Betreiberverneinung\n---\n\n::: title-page\n:::\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        assert len(_page_texts(pdf)) == 1

    def test_non_boolean_switch_falls_through_to_the_legacy_block(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        silent = '---\ntitle: Textwert\ntitlepage: "yes"\n---\n\n# Körper\n'
        assert len(_page_texts(_render_pdf(silent, _print_args(silent)))) == 1
        with_block = '---\ntitle: Textwert\ntitlepage: "yes"\n---\n\n::: title-page\n:::\n\n# Körper\n'
        assert len(_page_texts(_render_pdf(with_block, _print_args(with_block)))) == 2

    def test_switch_and_legacy_block_produce_one_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = "---\ntitle: Coverprobe\ntitlepage: true\n---\n\n::: title-page\n:::\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        pages = _page_texts(pdf)
        assert len(pages) == 2, "the legacy block leaves no second cover"
        assert "Körper" in pages[1], "the body starts on the page after the cover"
        assert "Coverprobe" in pages[0]

    def test_latex_path_keeps_the_bundled_cover_default(self) -> None:
        """The LaTeX path still reads the bundled `titlepage: true`."""
        os.environ.pop("PREAMBLE_YAML", None)
        os.environ.pop("RESOURCES_DIR", None)
        _, metadata = pandoc.augment_yaml_preamble("---\ntitle: x\n---\n")
        assert metadata is not None
        assert metadata["titlepage"] is True


# Cover colors


class CoverColorsTest:
    """The LaTeX cover color keys, read from the operator's custom preamble."""

    _PREAMBLE = (
        "titlepage: true\n"
        'titlepage-color: "0a1a2f"\n'
        'titlepage-rule-color: "00b4d8"\n'
        'titlepage-text-color: "ffffff"\n'
    )
    _MARKDOWN = "---\ntitle: Farbprobe\n---\n\n# Körper\n"

    def _render(self, tmp_path: Path, preamble: str) -> bytes:
        _write_preamble(tmp_path, preamble)
        markdown = self._MARKDOWN
        return _render_pdf(markdown, _print_args(markdown))

    def test_branded_cover_uses_the_operator_colors(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        pdf = self._render(tmp_path, self._PREAMBLE)
        fills = _fill_colors(pdf)
        assert _has_fill(fills, (0x0A, 0x1A, 0x2F)), "the cover background"
        assert _has_fill(fills, (0x00, 0xB4, 0xD8)), "the cover rule"
        assert _has_fill(fills, (0xFF, 0xFF, 0xFF)), "the cover text"

    def test_partial_palette_keeps_the_shipped_colors_for_the_rest(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        pdf = self._render(tmp_path, 'titlepage: true\ntitlepage-rule-color: "00b4d8"\n')
        fills = _fill_colors(pdf)
        assert _has_fill(fills, (0x00, 0xB4, 0xD8))
        assert not _has_fill(fills, (0x0A, 0x1A, 0x2F))

    def test_invalid_colors_keep_the_shipped_colors(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        preamble = (
            "titlepage: true\n"
            "titlepage-color: dunkel\n"
            'titlepage-rule-color: "12345"\n'
            'titlepage-text-color: "#1234567"\n'
        )
        pdf = self._render(tmp_path, preamble)
        fills = _fill_colors(pdf)
        assert _has_fill(fills, (0xFF, 0x6F, 0x64)), "the shipped cover rule"
        assert not _has_fill(fills, (0x0A, 0x1A, 0x2F))

    def test_bundled_preamble_colors_do_not_reach_the_cover(self, tmp_path: Path) -> None:
        """The bundled cover colors stay LaTeX-only.

        The bundled preamble carries `titlepage-rule-color: f25c05` for the
        LaTeX cover. The print path ignores it, so a deployment without a
        custom preamble keeps the shipped coral.
        """
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = "---\ntitle: Bundprobe\ntitlepage: true\n---\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        fills = _fill_colors(pdf)
        assert _has_fill(fills, (0xFF, 0x6F, 0x64))
        assert not _has_fill(fills, _BUNDLED_RULE_RGB)


# Cover logo


class CoverLogoTest:
    """The operator's `titlepage-logo` on the cover, with the footer fallback."""

    def test_resolve_cover_logo_maps_a_pdf_to_the_sibling_svg(self, tmp_path: Path) -> None:
        (tmp_path / "logo.pdf").write_bytes(b"%PDF-1.4\n")
        (tmp_path / "logo.svg").write_text(_SVG_FIXTURE)
        assert resolve_cover_logo(tmp_path / "logo.pdf") == tmp_path / "logo.svg"

    def test_resolve_cover_logo_accepts_an_svg_path_directly(self, tmp_path: Path) -> None:
        logo = tmp_path / "logo.svg"
        logo.write_text(_SVG_FIXTURE)
        assert resolve_cover_logo(logo) == logo

    def test_resolve_cover_logo_rejects_missing_and_foreign_files(self, tmp_path: Path) -> None:
        (tmp_path / "logo.pdf").write_bytes(b"%PDF-1.4\n")
        assert resolve_cover_logo(tmp_path / "logo.pdf") is None, "no sibling SVG"
        assert resolve_cover_logo(tmp_path / "logo.svg") is None, "file does not exist"
        (tmp_path / "art.png").write_bytes(b"PNG")
        assert resolve_cover_logo(tmp_path / "art.png") is None, "not a vector format"
        assert resolve_cover_logo(None) is None

    def test_resolve_cover_logo_rejects_a_malformed_svg(self, tmp_path: Path) -> None:
        """An existing `.svg` file counts only when it parses as SVG."""
        broken = tmp_path / "broken.svg"
        broken.write_text("<svg><unclosed>")
        assert resolve_cover_logo(broken) is None
        (tmp_path / "logo.pdf").write_bytes(b"%PDF-1.4\n")
        assert resolve_cover_logo(tmp_path / "logo.pdf") is None, "broken sibling SVG"

    def test_resolve_footer_logo_rejects_a_malformed_svg(self, tmp_path: Path) -> None:
        broken = tmp_path / "footer-logo.svg"
        broken.write_text("not svg at all")
        os.environ["FOOTER_LOGO_SVG"] = str(broken)
        assert resolve_footer_logo() is None

    def test_cover_arguments_carry_the_placeholder_token(self, tmp_path: Path) -> None:
        logo = tmp_path / "logo.svg"
        logo.write_text(_SVG_FIXTURE)
        _bundled_environment(tmp_path)
        args = _print_args("---\ntitle: T\n---\n\n# Körper\n")
        # No operator preamble: no cover logo source, and no footer logo to
        # fall back to.
        assert "cover-logo-svg" not in _variables(args)

        _write_preamble(tmp_path, "titlepage: true\ntitlepage-logo: logo.svg\n")
        args = _print_args("---\ntitle: T\n---\n\n# Körper\n")
        variables = _variables(args)
        # The builder carries a token; the renderer injects the data URL
        # after the pandoc run (see the rendered-cover test below).
        assert variables["cover-logo-svg"] == COVER_LOGO_PLACEHOLDER

    def test_cover_logo_falls_back_to_the_footer_logo(self, tmp_path: Path) -> None:
        footer = tmp_path / "footer-logo.svg"
        footer.write_text(_SVG_FIXTURE)
        os.environ["FOOTER_LOGO_SVG"] = str(footer)
        # A preamble logo without a usable SVG contributes nothing.
        _write_preamble(tmp_path, "titlepage: true\ntitlepage-logo: logo.pdf\n")
        markdown = "---\ntitle: T\n---\n\n# Körper\n"
        variables = _variables(_print_args(markdown))
        # Both slots resolve the same fallback artwork.
        assert variables["cover-logo-svg"] == COVER_LOGO_PLACEHOLDER
        assert variables["footer-logo-svg"] == FOOTER_LOGO_PLACEHOLDER
        # The footer logo keeps its own control.
        assert resolve_footer_logo() == footer

    def test_cover_without_a_logo_source_prints_no_logo_variable(self, tmp_path: Path) -> None:
        _write_preamble(tmp_path, "titlepage: true\n")
        args = _print_args("---\ntitle: T\n---\n\n# Körper\n")
        assert "cover-logo-svg" not in _variables(args)
        assert "footer-logo-svg" not in _variables(args)

    def test_document_logo_override_on_the_cli_route(self, tmp_path: Path) -> None:
        """A local document can name its own cover logo.

        The web route is the counter-case below: it resolves the logo from
        the operator's custom preamble alone.
        """
        _write_preamble(tmp_path, "titlepage: true\n")
        os.environ["WORK_DIR"] = str(tmp_path)
        logo = tmp_path / "cover.svg"
        logo.write_text(_SVG_FIXTURE)
        markdown = "---\ntitle: T\ntitlepage: true\ntitlepage-logo: cover.svg\n---\n\n# Körper\n"
        assert _variables(_print_args(markdown))["cover-logo-svg"] == COVER_LOGO_PLACEHOLDER

    def test_rendered_cover_carries_the_logo_as_vector_art(self, tmp_path: Path) -> None:
        """The cover logo becomes vector paths, like the footer logo."""
        pytest.importorskip("weasyprint")
        logo = tmp_path / "logo.svg"
        logo.write_text(_SVG_FIXTURE)
        _write_preamble(tmp_path, "titlepage: true\ntitlepage-logo: logo.svg\n")
        markdown = "---\ntitle: Logoprobe\n---\n\n# Körper\n"
        pdf = _render_pdf(markdown, _print_args(markdown))
        cover_text = _page_texts(pdf)[0]
        assert "Logoprobe" in cover_text
        # The fixture's odd stroke color (1, 2, 3) proves the artwork was
        # drawn as vector paths, not embedded as a raster image.
        strokes = pdf_stroke_colors(pdf)
        assert _rgb((1, 2, 3)) + b" RG" in strokes
        assert b"/Subtype /Image" not in pdf


# Body brand palette


class BrandPaletteTest:
    """The `weasyprint-brand` mapping for the body colors.

    The mapping is an operator setting in the custom preamble. A CLI
    render may also set it in the document's leading front matter, where a
    valid document key wins over the preamble's, per key. The web render
    passes no document, so a pad cannot rebrand the body.
    """

    _PREAMBLE = 'weasyprint-brand:\n  accent: "0055ff"\n  link: "0077aa"\n  tint: "eef7ff"\n'
    _MARKDOWN = (
        "---\ntitle: Markenprobe\n---\n\n# Erster Abschnitt\n\n"
        "Text mit [einem Link](https://example.org).\n\n> Ein Zitat.\n"
    )

    def test_resolve_brand_palette_reads_the_full_mapping(self) -> None:
        palette = weasyprint_backend.resolve_brand_palette(
            {"weasyprint-brand": {"accent": "#0055FF", "link": "0077aa", "tint": "eef7ff"}}
        )
        assert palette == {"accent": "#0055ff", "link": "#0077aa", "tint": "#eef7ff"}

    def test_resolve_brand_palette_keeps_valid_keys_of_a_partial_mapping(self) -> None:
        palette = weasyprint_backend.resolve_brand_palette(
            {"weasyprint-brand": {"accent": "0055ff", "link": "zzzzzz", "tint": 7}}
        )
        assert palette == {"accent": "#0055ff"}

    def test_resolve_brand_palette_ignores_a_broken_mapping(self) -> None:
        assert weasyprint_backend.resolve_brand_palette({}) == {}
        assert weasyprint_backend.resolve_brand_palette({"weasyprint-brand": None}) == {}
        assert weasyprint_backend.resolve_brand_palette({"weasyprint-brand": "blau"}) == {}

    def test_brand_recolors_accent_links_and_tint(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, self._PREAMBLE)
        markdown = self._MARKDOWN
        pdf = _render_pdf(markdown, _print_args(markdown))
        fills = _fill_colors(pdf)
        assert _has_fill(fills, (0x00, 0x55, 0xFF)), "the accent marks"
        assert _has_fill(fills, (0x00, 0x77, 0xAA)), "the links"
        assert _has_fill(fills, (0xEE, 0xF7, 0xFF)), "the tinted backgrounds"
        assert not _has_fill(fills, (0xFF, 0x6F, 0x64)), "the shipped accent is fully replaced"
        assert not _has_fill(fills, (0xFF, 0xFA, 0xF8)), "the shipped tint"

    def test_partial_palette_recolors_only_its_keys(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, 'weasyprint-brand:\n  link: "0077aa"\n')
        markdown = self._MARKDOWN
        pdf = _render_pdf(markdown, _print_args(markdown))
        fills = _fill_colors(pdf)
        assert _has_fill(fills, (0x00, 0x77, 0xAA))
        assert _has_fill(fills, (0xFF, 0x6F, 0x64)), "the accent keeps the shipped color"

    def test_invalid_palette_keeps_every_shipped_color(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "weasyprint-brand:\n  accent: korall\n  tint: 12345\n")
        markdown = self._MARKDOWN
        pdf = _render_pdf(markdown, _print_args(markdown))
        fills = _fill_colors(pdf)
        assert _has_fill(fills, (0xFF, 0x6F, 0x64))
        assert _has_fill(fills, (0xFF, 0xFA, 0xF8))

    def test_document_brand_mapping_overrides_the_operator(self, tmp_path: Path) -> None:
        """A valid document key wins over the preamble's, like the cover colors."""
        _write_preamble(tmp_path, 'weasyprint-brand:\n  accent: "0055ff"\n')
        markdown = '---\ntitle: T\nweasyprint-brand:\n  accent: "000000"\n---\n\n# Körper\n'
        args = _print_args(markdown)
        assert _variables(args)["brand-accent"] == "#000000"

    def test_document_brand_mapping_falls_back_per_key(self, tmp_path: Path) -> None:
        """A document key the document leaves out keeps the preamble's color."""
        _write_preamble(tmp_path, 'weasyprint-brand:\n  accent: "0055ff"\n  link: "0077aa"\n')
        markdown = '---\ntitle: T\nweasyprint-brand:\n  accent: "000000"\n---\n\n# Körper\n'
        args = _print_args(markdown)
        variables = _variables(args)
        assert variables["brand-accent"] == "#000000"
        assert variables["brand-link"] == "#0077aa"

    def test_document_brand_mapping_ignores_invalid_keys(self, tmp_path: Path) -> None:
        """An invalid document key falls back to the preamble's color."""
        _write_preamble(tmp_path, 'weasyprint-brand:\n  accent: "0055ff"\n')
        markdown = "---\ntitle: T\nweasyprint-brand:\n  accent: schwarz\n---\n\n# Körper\n"
        args = _print_args(markdown)
        assert _variables(args)["brand-accent"] == "#0055ff"

    def test_document_brand_mapping_works_without_a_custom_preamble(self) -> None:
        """A self-contained CLI render brands the body without an operator preamble."""
        assert weasyprint_backend.resolve_brand_palette({}, {"weasyprint-brand": {"accent": "000000"}}) == {
            "accent": "#000000"
        }
        # The web render passes no document, so a pad keeps the shipped look.
        assert weasyprint_backend.resolve_brand_palette({}) == {}


# Branding through the renderer


def _record_pandoc_command(markdown: str, *, web: bool = False) -> list[str]:
    """Render with :func:`render_markdown_weasyprint` and a fake pandoc.

    The fake records the command line the renderer builds and returns a
    minimal HTML document; the fake WeasyPrint library turns it into stub
    PDF bytes. The fetcher builder is patched as well, because it imports
    the real library to subclass its fetcher class. No `importorskip`
    guards this helper on purpose: the stubs replace the library, so the
    test also runs where WeasyPrint (or its system libraries) is missing.

    :param markdown: The document to render.
    :param web: Render with the web policy (`raw_html`, the metadata key
        allowlist and the web diagram tools) like the worker does.
    :returns: The single pandoc command line the renderer built.
    """
    commands: list[list[str]] = []

    class FakePandoc:
        returncode = 0

        def __init__(self, command: list[str], **process_kwargs: object) -> None:
            commands.append(list(command))

        def communicate(self, input: bytes) -> tuple[bytes, bytes]:  # noqa: A002
            return b"<html><head><title>T</title></head><body><p>Text</p></body></html>", b""

    class FakeDocument:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def write_pdf(self, *args: object, **kwargs: object) -> bytes:
            return b"%PDF-1.7\n"

    def fake_fetcher(allowed_roots: object) -> object:
        return lambda url, headers=None: None

    stub = SimpleNamespace(HTML=FakeDocument)
    with (
        patch("renderknecht.renderers.pandoc.subprocess.Popen", FakePandoc),
        patch.object(weasyprint_backend, "_load_weasyprint", return_value=stub),
        patch.object(weasyprint_backend, "make_url_fetcher", fake_fetcher),
    ):
        if web:
            weasyprint_backend.render_markdown_weasyprint(
                markdown,
                raw_html=False,
                metadata_keys=weasyprint_backend.WEB_METADATA_KEYS,
                allowed_tools=weasyprint_backend.WEB_DIAGRAM_TOOLS,
            )
        else:
            weasyprint_backend.render_markdown_weasyprint(markdown)
    assert len(commands) == 1, "the render must start pandoc exactly once"
    return commands[0]


def test_render_cli_uses_the_document_brand_and_web_keeps_the_operator(tmp_path: Path) -> None:
    """The renderer resolves the brand palette itself, for both modes.

    The BrandPaletteTest tests call a helper that repeats the palette
    setup, so dropping the document front matter from the production call
    would leave them green while silently disabling the CLI document
    branding. This test goes through the real renderer and reads the
    pandoc command for the same Markdown in both modes: the CLI path
    carries the document accent, and the web policy keeps the operator's.
    """
    _write_preamble(tmp_path, 'weasyprint-brand:\n  accent: "0055ff"\n')
    markdown = '---\ntitle: Markenprobe\nweasyprint-brand:\n  accent: "000000"\n---\n\n# Körper\n'

    cli_command = _record_pandoc_command(markdown)
    assert _variables(cli_command)["brand-accent"] == "#000000", "the CLI render must use the document accent"

    web_command = _record_pandoc_command(markdown, web=True)
    assert _variables(web_command)["brand-accent"] == "#0055ff", (
        "the web policy must keep the operator accent"
    )


# The print template's own variable names against the CLI metadata


class CliMetadataGuardTest:
    """A CLI front matter cannot fake the renderer's own template variables.

    Pandoc exposes document metadata to the template under the same names
    as the renderer's variables, so `cover-page: true` in a front matter
    would print a cover the switch suppressed, and `brand-accent` would
    recolor the body. The preparation strips those names before the front
    matter reaches pandoc. Each render runs through
    :func:`renderknecht.renderers.weasyprint.render_markdown_weasyprint`,
    the whole CLI pipeline.
    """

    def test_front_matter_cannot_print_a_suppressed_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = "---\ntitle: Falschdeckblatt\ntitlepage: false\ncover-page: true\n---\n\n# Körper\n"
        pages = _page_texts(_render_real(markdown))
        assert len(pages) == 1, "the fake cover-page variable must not print a cover"
        assert "Falschdeckblatt" in pages[0]

    def test_front_matter_cannot_set_the_body_brand_colors(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, 'weasyprint-brand:\n  accent: "0055ff"\n')
        markdown = (
            '---\ntitle: Farbschutz\nbrand-accent: "123456"\nbrand-link: "123456"\n'
            'brand-tint: "123456"\n---\n\n# Erster Abschnitt\n\nText.\n'
        )
        fills = _fill_colors(_render_real(markdown))
        assert _has_fill(fills, (0x00, 0x55, 0xFF)), "the operator accent"
        assert not _has_fill(fills, (0x12, 0x34, 0x56)), "no document color reached the render"

    def test_front_matter_cannot_set_the_cover_colors(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, 'titlepage: true\ntitlepage-color: "0a1a2f"\n')
        markdown = (
            "---\ntitle: Deckfarbschutz\n"
            'cover-color: "123456"\n'
            'cover-rule-color: "123456"\n'
            'cover-text-color: "123456"\n'
            "---\n\n# Körper\n"
        )
        pdf = _render_real(markdown)
        pages = _page_texts(pdf)
        assert len(pages) == 2
        fills = _fill_colors(pdf)
        assert _has_fill(fills, (0x0A, 0x1A, 0x2F)), "the operator cover color"
        assert not _has_fill(fills, (0x12, 0x34, 0x56))

    def test_preparation_strips_the_reserved_names(self) -> None:
        from renderknecht.util.pandoc_wrapper import RESERVED_PRINT_VARIABLES

        markdown = (
            "---\ntitle: T\n"
            "cover-page: true\n"
            'cover-color: "123456"\n'
            "cover-rule-color: x\n"
            "cover-text-color: x\n"
            "cover-logo-svg: x\n"
            "footer-logo-svg: x\n"
            'brand-accent: "123456"\n'
            "brand-link: x\n"
            "brand-tint: x\n"
            "has-title-page: true\n"
            "---\n\n# x\n"
        )
        _, metadata = html.prepare_markdown_html(markdown)
        assert not set(metadata) & RESERVED_PRINT_VARIABLES
        assert metadata["title"] == "T"


class BodyMetadataTest:
    """A YAML block in the document body cannot fake the print variables.

    Pandoc parses body YAML blocks into the same metadata map as the front
    matter and hands the map to the template under the renderer's variable
    names, so `cover-page: true` in the body would print a cover the front
    matter suppressed, and `brand-accent` would recolor the body. The
    premium filter clears those names from the parsed metadata before it
    decides the legacy cover. Every render here runs through
    :func:`renderknecht.renderers.weasyprint.render_markdown_weasyprint`;
    one case runs through the raw pandoc path as well, to show the filter
    guards both routes on its own.
    """

    _BODY_BLOCK = "---\ncover-page: true\nbrand-accent: '#00ff00'\n---\n"

    def test_body_block_cannot_print_a_suppressed_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = (
            "---\ntitle: Umgehung\ntitlepage: false\n---\n\n# Körper\n\n"
            f"{self._BODY_BLOCK}\n\nWeiterer Text.\n"
        )
        pdf = _render_real(markdown)
        pages = _page_texts(pdf)
        assert len(pages) == 1, "the fake body cover flag must not print a cover"
        assert "Umgehung" in pages[0]
        # The body block must not swallow the body text either. The text
        # extraction of the helper can clip a glyph, so the check stays on
        # the leading word.
        assert "Weiterer" in pages[0]

    def test_body_block_cannot_set_the_body_brand_colors(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, 'weasyprint-brand:\n  accent: "0055ff"\n')
        markdown = (
            f"---\ntitle: Körperschutz\n---\n\n# Erster Abschnitt\n\n{self._BODY_BLOCK}\n\nWeiterer Text.\n"
        )
        fills = _fill_colors(_render_real(markdown))
        assert _has_fill(fills, (0x00, 0x55, 0xFF)), "the operator accent"
        assert not _has_fill(fills, (0x00, 0xFF, 0x00)), "the fake green never renders"

    def test_body_block_cannot_override_a_decided_switch(self, tmp_path: Path) -> None:
        """The switch itself is protected by the metadata override.

        Pandoc merges body YAML into the metadata map, but the renderer's
        `--metadata titlepage:<bool>` overrides every parsed value when an
        explicit Boolean decided. A body `titlepage: true` therefore cannot
        resurrect a cover that the front matter suppressed. When no Boolean
        decided, a body Boolean counts as the document's metadata, like a
        body `title` does.
        """
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        fake = (
            "---\ntitle: Vortäuschung\ntitlepage: false\n---\n\n::: title-page\n:::\n\n"
            "---\ntitlepage: true\n---\n\n# Körper\n"
        )
        pages = _page_texts(_render_real(fake))
        assert len(pages) == 1
        assert "Vortäuschung" in pages[0]

    def test_filter_guards_the_raw_pandoc_path_too(self, tmp_path: Path) -> None:
        """The clearing happens in the filter, so it needs no preparation."""
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = (
            "---\ntitle: Rohtable\ntitlepage: false\n---\n\n# Körper\n\n"
            f"{self._BODY_BLOCK}\n\nWeiterer Text.\n"
        )
        pages = _page_texts(_render_pdf(markdown, _print_args(markdown)))
        assert len(pages) == 1

    def test_body_switch_does_not_reach_the_undecided_filter(self, tmp_path: Path) -> None:
        """The defer value, not body YAML, decides the legacy level.

        When neither the front matter nor the custom preamble carries a
        Boolean, the builder sends the non-Boolean defer value as
        `--metadata titlepage`, which overrides every parsed value. A body
        `titlepage: false` therefore cannot suppress a legacy cover, and a
        body `titlepage: true` cannot request a cover on its own.
        """
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        suppressor = (
            "---\ntitle: Nachsatzverneinung\n---\n\n::: title-page\n:::\n\n"
            "---\ntitlepage: false\n---\n\n# Körper\n"
        )
        pages = _page_texts(_render_real(suppressor))
        assert len(pages) == 2, "the body false cannot suppress the legacy cover"
        # The helper's text extraction clips glyphs, so the check stays on
        # the extractable prefix of the cover title.
        assert "Nachsat" in pages[0]

        requester = (
            "---\ntitle: Nachsatzforderung\n---\n\n# Körper\n\n---\ntitlepage: true\n---\n\nWeiterer Text.\n"
        )
        pages = _page_texts(_render_real(requester))
        assert len(pages) == 1, "the body true cannot request a cover"
        assert "Nachsat" in pages[0]

    def test_decided_switches_still_override_body_yaml(self, tmp_path: Path) -> None:
        """A Boolean rides as `--metadata` and beats body YAML both ways."""
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        suppressed = (
            "---\ntitle: Vorsatzverneinung\ntitlepage: false\n---\n\n::: title-page\n:::\n\n"
            "---\ntitlepage: true\n---\n\n# Körper\n"
        )
        pages = _page_texts(_render_real(suppressed))
        assert len(pages) == 1
        assert "Vorsat" in pages[0], "the front-matter false beats the body true"

        requested = (
            "---\ntitle: Vorsatzforderung\ntitlepage: true\n---\n\n---\ntitlepage: false\n---\n\n# Körper\n"
        )
        pages = _page_texts(_render_real(requested))
        assert len(pages) == 2
        assert "Vorsat" in pages[0], "the front-matter true beats the body false"

    def test_other_body_metadata_still_reaches_pandoc(self, tmp_path: Path) -> None:
        """The clearing keeps the keys the print path does not own."""
        pytest.importorskip("weasyprint")
        _bundled_environment(tmp_path)
        markdown = "---\ntitle: Vordergrund\n---\n\n---\ntitle: Aus dem Textkörper\n---\n\n# Körper\n"
        pages = _page_texts(_render_real(markdown))
        assert any("Aus dem Textkörper" in page for page in pages), "body YAML still merges"

    def test_filter_clears_every_reserved_name(self) -> None:
        """The Lua list mirrors the Python set exactly."""
        from renderknecht.util.pandoc_wrapper import RESERVED_PRINT_VARIABLES

        lua = (_ROOT / "src" / "renderknecht" / "resources" / "premium.lua").read_text()
        table = lua.split("local reserved_metadata = {")[1].split("}")[0]
        names = set(re.findall(r'"([^"]+)"', table))
        assert names == set(RESERVED_PRINT_VARIABLES)


# Document-level cover formatting on the CLI path


class DocumentCoverFormattingTest:
    """The document's own cover colors and logo against the operator preamble.

    Each key is resolved on its own: a usable document value wins, a
    missing or invalid one falls back to the operator's custom preamble,
    and the shipped look is the last resort. A relative document logo
    resolves against the working directory (`WORK_DIR`, mounted at
    ``/work`` by the wrapper), so the render must run from the Markdown
    file's directory.
    """

    _OP_COLORS = (
        "titlepage: true\n"
        'titlepage-color: "0a1a2f"\n'
        'titlepage-rule-color: "00b4d8"\n'
        'titlepage-text-color: "ffffff"\n'
    )

    def _render(self, tmp_path: Path, preamble: str, front_matter: str) -> bytes:
        """Render a document with the given preamble and leading front matter."""
        _write_preamble(tmp_path, preamble)
        os.environ["WORK_DIR"] = str(tmp_path)
        markdown = f"---\ntitle: Formprobe\n{front_matter}---\n\n# Körper\n\nWeiterer Text.\n"
        return _render_real(markdown)

    def test_document_colors_override_the_operator_preamble(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        front = 'titlepage: true\ntitlepage-color: "112233"\ntitlepage-rule-color: "445566"\n'
        fills = _fill_colors(self._render(tmp_path, self._OP_COLORS, front))
        assert _has_fill(fills, (0x11, 0x22, 0x33)), "the document background"
        assert _has_fill(fills, (0x44, 0x55, 0x66)), "the document rule"
        assert not _has_fill(fills, (0x0A, 0x1A, 0x2F)), "the operator background"
        assert not _has_fill(fills, (0x00, 0xB4, 0xD8)), "the operator rule"

    def test_missing_document_colors_fall_back_per_setting(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        front = 'titlepage: true\ntitlepage-rule-color: "445566"\n'
        fills = _fill_colors(self._render(tmp_path, self._OP_COLORS, front))
        assert _has_fill(fills, (0x44, 0x55, 0x66)), "the document rule"
        assert _has_fill(fills, (0x0A, 0x1A, 0x2F)), "the operator background"
        assert _has_fill(fills, (0xFF, 0xFF, 0xFF)), "the operator text color"

    def test_invalid_document_color_falls_back_to_the_operator(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        front = "titlepage: true\ntitlepage-color: dunkel\n"
        fills = _fill_colors(self._render(tmp_path, self._OP_COLORS, front))
        assert _has_fill(fills, (0x0A, 0x1A, 0x2F)), "the operator background"
        assert not _has_fill(fills, (0x11, 0x22, 0x33))

    def test_document_logo_pdf_maps_to_the_sibling_svg(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        (tmp_path / "cover.pdf").write_bytes(b"%PDF-1.4\n")
        (tmp_path / "cover.svg").write_text(_SVG_FIXTURE)
        front = "titlepage: true\ntitlepage-logo: cover.pdf\n"
        strokes = pdf_stroke_colors(self._render(tmp_path, "titlepage: true\n", front))
        assert _rgb(_DOC_LOGO_RGB) + b" RG" in strokes

    def test_document_logo_beats_the_operator_logo(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        (tmp_path / "operator.svg").write_text(_svg_with_stroke(_OP_LOGO_RGB))
        (tmp_path / "cover.svg").write_text(_SVG_FIXTURE)
        preamble = "titlepage: true\ntitlepage-logo: operator.svg\n"
        front = "titlepage: true\ntitlepage-logo: cover.svg\n"
        strokes = pdf_stroke_colors(self._render(tmp_path, preamble, front))
        assert _rgb(_DOC_LOGO_RGB) + b" RG" in strokes
        assert _rgb(_OP_LOGO_RGB) + b" RG" not in strokes

    def test_unusable_document_logo_falls_back_to_the_operator(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        (tmp_path / "operator.svg").write_text(_svg_with_stroke(_OP_LOGO_RGB))
        preamble = "titlepage: true\ntitlepage-logo: operator.svg\n"
        front = "titlepage: true\ntitlepage-logo: missing.pdf\n"
        strokes = pdf_stroke_colors(self._render(tmp_path, preamble, front))
        assert _rgb(_OP_LOGO_RGB) + b" RG" in strokes
        assert _rgb(_DOC_LOGO_RGB) + b" RG" not in strokes

    def test_malformed_document_svg_falls_back_to_the_operator(self, tmp_path: Path) -> None:
        """A broken document SVG cannot hide the configured fallback.

        The resolver accepts an existing `.svg` file only when it parses
        as SVG, so a malformed document logo falls through to the
        operator's cover logo.
        """
        pytest.importorskip("weasyprint")
        (tmp_path / "operator.svg").write_text(_svg_with_stroke(_OP_LOGO_RGB))
        preamble = "titlepage: true\ntitlepage-logo: operator.svg\n"
        front = "titlepage: true\ntitlepage-logo: broken.svg\n"
        (tmp_path / "broken.svg").write_text("<svg><unclosed>")
        strokes = pdf_stroke_colors(self._render(tmp_path, preamble, front))
        assert _rgb(_OP_LOGO_RGB) + b" RG" in strokes, "the operator logo prints"
        assert _rgb(_DOC_LOGO_RGB) + b" RG" not in strokes
        # The render itself succeeds; no blank box aborts it.
        assert _page_texts(self._render(tmp_path, preamble, front))

    def test_malformed_document_logo_without_a_fallback_renders_without_logo(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "titlepage: true\n")
        os.environ["WORK_DIR"] = str(tmp_path)
        (tmp_path / "broken.svg").write_text("<not svg")
        markdown = "---\ntitle: Ohnelogo\ntitlepage: true\ntitlepage-logo: broken.svg\n---\n\n# Körper\n"
        pdf = _render_real(markdown)
        assert pdf.startswith(b"%PDF")
        assert b"/Subtype /Image" not in pdf

    def test_large_document_logo_does_not_abort_the_render(self, tmp_path: Path) -> None:
        """A big SVG rides after the pandoc run, not on the command line.

        Linux caps one process argument at about 128 KiB, and a 110 KiB
        SVG encodes to more than that. The builder therefore puts only a
        short placeholder on the pandoc command line, and the renderer
        injects the data URL afterwards.
        """
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "titlepage: true\n")
        os.environ["WORK_DIR"] = str(tmp_path)
        # The filler rides in an XML comment (no `--` inside), so the file
        # stays a valid, well-formed SVG far past the argument limit.
        filler = "x" * 200_000
        (tmp_path / "big.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="60" height="20">'
            f"<!-- {filler} -->"
            '<circle cx="10" cy="10" r="8" fill="none" stroke="rgb(1,2,3)" stroke-width="2"/></svg>'
        )
        markdown = "---\ntitle: Riesigelogo\ntitlepage: true\ntitlepage-logo: big.svg\n---\n\n# Körper\n"
        pdf = _render_real(markdown)
        assert pdf.startswith(b"%PDF")
        assert _rgb(_DOC_LOGO_RGB) + b" RG" in pdf_stroke_colors(pdf), "the artwork reaches the page"

    def test_document_logo_respects_the_renderer_base_dir(self, tmp_path: Path) -> None:
        """A relative document logo follows the renderer's `base_dir`.

        The renderer resolves one base directory for the document's assets
        and passes it to the cover resolution, so the logo follows the
        same base as the images of the document.
        """
        pytest.importorskip("weasyprint")
        _write_preamble(tmp_path, "titlepage: true\n")
        (tmp_path / "relative.svg").write_text(_SVG_FIXTURE)
        # No WORK_DIR: without the base_dir pass-through, the resolver
        # would fall back to the current directory and miss the file.
        pdf = weasyprint_backend.render_markdown_weasyprint(
            "---\ntitle: Basisprobe\ntitlepage: true\ntitlepage-logo: relative.svg\n---\n\n# Körper\n",
            base_dir=tmp_path,
        )
        assert _rgb(_DOC_LOGO_RGB) + b" RG" in pdf_stroke_colors(pdf)


class FooterSwitchTest:
    """The document's `footer-logo` switch for the running footer.

    `true` reuses the resolved cover artwork, `false` suppresses the
    running logo while the cover keeps its own fallback, and an absent or
    non-Boolean value keeps the current behavior. The operator's
    `FOOTER_LOGO_SVG` override serves as the configured footer logo here;
    its stroke color tells it apart from the document's artwork.
    """

    def _footer_logo(self, tmp_path: Path) -> Path:
        footer = tmp_path / "op-footer.svg"
        footer.write_text(_svg_with_stroke(_OP_FOOTER_RGB))
        os.environ["FOOTER_LOGO_SVG"] = str(footer)
        return footer

    def _render(self, tmp_path: Path, front_matter: str) -> bytes:
        self._footer_logo(tmp_path)
        os.environ["WORK_DIR"] = str(tmp_path)
        markdown = f"---\ntitle: Footerprobe\n{front_matter}---\n\n# Körper\n\nWeiterer Text.\n"
        return _render_real(markdown)

    def test_true_reuses_the_document_logo_without_a_cover(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        (tmp_path / "cover.svg").write_text(_SVG_FIXTURE)
        front = "titlepage-logo: cover.svg\nfooter-logo: true\n"
        pdf = self._render(tmp_path, front)
        assert len(_page_texts(pdf)) == 1, "no cover is requested"
        strokes = pdf_stroke_colors(pdf)
        assert _rgb(_DOC_LOGO_RGB) + b" RG" in strokes, "the cover artwork runs in the footer"
        assert _rgb(_OP_FOOTER_RGB) + b" RG" not in strokes, "the operator footer logo stays out"

    def test_false_suppresses_the_running_footer_logo(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        strokes = pdf_stroke_colors(self._render(tmp_path, "footer-logo: false\n"))
        assert _rgb(_OP_FOOTER_RGB) + b" RG" not in strokes
        assert _rgb(_DOC_LOGO_RGB) + b" RG" not in strokes

    def test_omitted_switch_keeps_the_operator_footer_logo(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        strokes = pdf_stroke_colors(self._render(tmp_path, ""))
        assert _rgb(_OP_FOOTER_RGB) + b" RG" in strokes

    def test_non_boolean_switch_keeps_the_operator_footer_logo(self, tmp_path: Path) -> None:
        pytest.importorskip("weasyprint")
        strokes = pdf_stroke_colors(self._render(tmp_path, 'footer-logo: "yes"\n'))
        assert _rgb(_OP_FOOTER_RGB) + b" RG" in strokes

    def test_false_keeps_the_cover_fallback(self, tmp_path: Path) -> None:
        """The suppressed footer leaves the cover's fallback logo alone."""
        pytest.importorskip("weasyprint")
        self._footer_logo(tmp_path)
        os.environ["WORK_DIR"] = str(tmp_path)
        markdown = (
            "---\ntitle: Fallbackprobe\ntitlepage: true\nfooter-logo: false\n---\n\n# Körper\n\nText.\n"
        )
        document = _layout_document(markdown, _print_args(markdown))
        cover, body = document.pages[0], document.pages[1]
        (cover_logo,) = [b for b in cover._page_box.descendants() if b.element_tag == "img"]
        assert cover_logo.element.get("class") == "cover-logo"
        assert not [b for b in body._page_box.descendants() if b.element_tag == "img"]

    def test_true_prints_the_logo_on_portrait_and_landscape_pages(self, tmp_path: Path) -> None:
        """The reused artwork keeps the centered footer slot on every page."""
        pytest.importorskip("weasyprint")
        self._footer_logo(tmp_path)
        os.environ["WORK_DIR"] = str(tmp_path)
        (tmp_path / "cover.svg").write_text(_SVG_FIXTURE)
        markdown = (
            "---\ntitle: Querprobe\ntitlepage-logo: cover.svg\nfooter-logo: true\n---\n\n"
            "::: title-page\n:::\n\n# Erster Abschnitt\n\nText.\n\n<!-- landscape -->\n\n"
            "Quertext.\n"
        )
        document = _layout_document(markdown, _print_args(markdown))
        classes = [
            [b.element.get("class") for b in page._page_box.descendants() if b.element_tag == "img"]
            for page in document.pages
        ]
        assert classes == [["cover-logo"], ["footer-logo"], ["footer-logo"]]


def test_later_yaml_block_cannot_set_the_document_options(tmp_path: Path) -> None:
    """Only the leading front matter carries the new document settings."""
    pytest.importorskip("weasyprint")
    _write_preamble(tmp_path, "titlepage: true\n")
    os.environ["WORK_DIR"] = str(tmp_path)
    (tmp_path / "cover.svg").write_text(_SVG_FIXTURE)
    (tmp_path / "evil.svg").write_text(_svg_with_stroke((255, 0, 255)))
    footer = tmp_path / "op-footer.svg"
    footer.write_text(_svg_with_stroke(_OP_FOOTER_RGB))
    os.environ["FOOTER_LOGO_SVG"] = str(footer)
    markdown = (
        "---\ntitle: Textkörperprobe\ntitlepage: true\n"
        'titlepage-color: "0a1a2f"\ntitlepage-logo: cover.svg\n---\n\n# Erster Abschnitt\n\n'
        "---\n"
        'titlepage-color: "00ff00"\n'
        'titlepage-rule-color: "00ff00"\n'
        'titlepage-text-color: "00ff00"\n'
        "titlepage-logo: evil.svg\n"
        "footer-logo: false\n"
        "---\n\nWeiterer Text.\n"
    )
    fills = _fill_colors(_render_real(markdown))
    assert _has_fill(fills, (0x0A, 0x1A, 0x2F)), "the leading front matter's color"
    assert not _has_fill(fills, (0, 255, 0)), "the body block's color"
    strokes = pdf_stroke_colors(_render_real(markdown))
    assert _rgb(_DOC_LOGO_RGB) + b" RG" in strokes, "the leading front matter's logo"
    assert _rgb((255, 0, 255)) + b" RG" not in strokes, "the body block's logo"
    assert _rgb(_OP_FOOTER_RGB) + b" RG" in strokes, "the body block cannot suppress the footer"


# Operator branding on the web route


def test_web_metadata_allowlist_carries_the_cover_switch() -> None:
    assert "titlepage" in weasyprint_backend.WEB_METADATA_KEYS


def test_web_render_ignores_document_branding_values(tmp_path: Path) -> None:
    """A pad can switch the cover, but it cannot rebrand the render.

    The branding keys of the pad front matter are not on the metadata
    allowlist, so they never reach pandoc, and the resolver reads the
    operator's custom preamble alone. The footer switch is a document
    setting of the CLI path; the pad's value cannot suppress the operator
    footer logo either.
    """
    pytest.importorskip("weasyprint")
    _write_preamble(tmp_path, 'weasyprint-brand:\n  accent: "0055ff"\n')
    footer = tmp_path / "op-footer.svg"
    footer.write_text(_svg_with_stroke(_OP_FOOTER_RGB))
    os.environ["FOOTER_LOGO_SVG"] = str(footer)
    markdown = (
        "---\ntitle: Padprobe\n"
        "titlepage: true\n"
        "titlepage-color: 123456\n"
        "titlepage-rule-color: 123456\n"
        "titlepage-logo: /etc/passwd\n"
        "footer-logo: false\n"
        "weasyprint-brand:\n"
        '  accent: "123456"\n'
        '  link: "123456"\n'
        '  tint: "123456"\n'
        "---\n\n# Körper\n"
    )
    pdf = weasyprint_backend.render_markdown_weasyprint(
        markdown,
        allowed_roots=[],
        raw_html=False,
        metadata_keys=weasyprint_backend.WEB_METADATA_KEYS,
        allowed_tools=weasyprint_backend.WEB_DIAGRAM_TOOLS,
    )
    fills = _fill_colors(pdf)
    assert _has_fill(fills, (0x00, 0x55, 0xFF)), "the operator accent"
    assert not _has_fill(fills, (0x12, 0x34, 0x56)), "no pad color reached the render"
    strokes = pdf_stroke_colors(pdf)
    assert _rgb(_OP_FOOTER_RGB) + b" RG" in strokes, "the operator footer logo"
    assert _rgb(_DOC_LOGO_RGB) + b" RG" not in strokes, "the pad named no logo"


def test_web_worker_prints_the_operator_branding(tmp_path: Path) -> None:
    """The worker resolves the operator preamble for every pad."""
    pytest.importorskip("weasyprint")
    logo = tmp_path / "logo.svg"
    logo.write_text(_SVG_FIXTURE)
    _write_preamble(
        tmp_path,
        "titlepage: true\n"
        'titlepage-color: "0a1a2f"\n'
        'titlepage-rule-color: "00b4d8"\n'
        'titlepage-text-color: "ffffff"\n'
        f"titlepage-logo: {logo}\n"
        "weasyprint-brand:\n"
        '  accent: "0055ff"\n',
    )
    process = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "renderknecht.web.weasyprint_worker"],
        # The cover section needs a title; the pad carries one like any
        # HedgeDoc pad with front matter would.
        input=b"---\ntitle: Betriebsdeckblatt\n---\n\n# Pad\n\nHello.\n",
        capture_output=True,
        cwd=Path(__file__).resolve().parent.parent,
        timeout=120,
    )
    assert process.returncode == 0, process.stderr.decode()
    pdf = process.stdout
    assert pdf.startswith(b"%PDF")
    fills = _fill_colors(pdf)
    assert _has_fill(fills, (0x0A, 0x1A, 0x2F)), "the cover background"
    assert _has_fill(fills, (0x00, 0xB4, 0xD8)), "the cover rule"
    assert _has_fill(fills, (0x00, 0x55, 0xFF)), "the body accent"
    # The cover logo rides along as vector art; the pad named no logo. The
    # fixture's circle carries the odd stroke color (1, 2, 3).
    assert _rgb((1, 2, 3)) + b" RG" in _stroke_colors(pdf)


def _stroke_colors(pdf: bytes) -> set[bytes]:
    """Return the `RG` stroke operators of the decompressed content streams."""
    import zlib

    colors: set[bytes] = set()
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            content = zlib.decompress(match.group(1))
        except zlib.error:
            continue
        colors.update(re.findall(rb"[-.\d]+ [-.\d]+ [-.\d]+ RG", content))
    return colors


def test_web_worker_honors_a_pad_cover_request_and_suppression(tmp_path: Path) -> None:
    """The pad's `titlepage` switch wins over the operator's default."""
    pytest.importorskip("weasyprint")
    _write_preamble(tmp_path, "titlepage: true\n")
    root = Path(__file__).resolve().parent.parent

    def run(pad: bytes) -> list[str]:
        process = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "renderknecht.web.weasyprint_worker"],
            input=pad,
            capture_output=True,
            cwd=root,
            timeout=120,
        )
        assert process.returncode == 0, process.stderr.decode()
        return _page_texts(process.stdout)

    assert len(run(b"---\ntitle: Betriebstitel\n---\n\n# Pad\n")) == 2
    pages = run(b"---\ntitle: Betriebstitel\ntitlepage: false\n---\n\n# Pad\n")
    assert len(pages) == 1
    assert "Betriebstitel" in pages[0]


def test_cover_settings_defaults_send_the_defer_value() -> None:
    """An undecided switch rides as the defer value, never as body YAML.

    The builder always sends `--metadata titlepage`, so a YAML block in the
    document body cannot hand the filter a switch value of its own: a
    Boolean for a decision, the defer value otherwise.
    """
    from renderknecht.util.pandoc_wrapper import COVER_SWITCH_DEFER, cover_switch_metadata

    assert CoverSettings() == CoverSettings(switch=None)
    args = determine_pandoc_print_arguments({}, cover=CoverSettings())
    assert args[args.index("--metadata") + 1] == f"titlepage:{COVER_SWITCH_DEFER}"
    assert "cover-page" not in _variables(args)

    assert cover_switch_metadata(True) == "true"
    assert cover_switch_metadata(False) == "false"
    assert cover_switch_metadata(None) == COVER_SWITCH_DEFER
