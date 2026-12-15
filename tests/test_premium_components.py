"""Tests for the premium layout components of the WeasyPrint path.

The filter and the stylesheet are data, so these tests pin the contract
that the renderer and the docs rely on: the filter is wired into the print
arguments, every component class the stylesheet styles is also one the
filter knows, and the marker handling and the web policy behave as
documented. The pandoc runs use the real filter through pandoc, like a
render does.
"""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from renderknecht.renderers import weasyprint as weasyprint_backend
from renderknecht.renderers.html import prepare_markdown_html
from renderknecht.util.pandoc_wrapper import determine_pandoc_print_arguments, resolve_print_logos

#: Repository root, for paths into the resources and the examples.
_ROOT = Path(__file__).resolve().parent.parent

_FILTER = _ROOT / "src" / "renderknecht" / "resources" / "premium.lua"
_STYLESHEET = _ROOT / "src" / "renderknecht" / "resources" / "premium.css"


def _run_filter(markdown: str, *, web: bool = False) -> str:
    """Run the premium filter over Markdown and return pandoc's HTML.

    :param markdown: The Markdown source.
    :param web: Whether to run under the web policy, which strips the
        attributes of divs and spans.
    :returns: The HTML5 output of pandoc.
    """
    env = dict(os.environ)
    if web:
        env[weasyprint_backend.WEB_POLICY_ENV] = "1"
    command = [
        "pandoc",
        "-f",
        "markdown+citations+grid_tables+implicit_figures+table_captions+tex_math_dollars+task_lists",
        "-t",
        "html5",
        "--lua-filter",
        str(_FILTER),
    ]
    process = subprocess.run(  # noqa: S603
        command,
        input=markdown.encode(),
        capture_output=True,
        env=env,
    )
    assert process.returncode == 0, process.stderr.decode()
    return process.stdout.decode()


def test_print_arguments_carry_the_premium_filter() -> None:
    """The print path must run the premium filter on every render."""
    args = determine_pandoc_print_arguments({})
    filter_idx = args.index("--lua-filter")
    assert args[filter_idx + 1].endswith("premium.lua")


def test_stylesheet_styles_every_component_class_the_filter_knows() -> None:
    """Filter and stylesheet must name the same component classes."""
    filter_text = _FILTER.read_text()
    css_text = _STYLESHEET.read_text()
    # The classes come from the Lua table; every quoted word on those lines
    # is a component class.
    in_table = False
    filter_classes: set[str] = set()
    for line in filter_text.splitlines():
        if line.startswith("local component_classes"):
            in_table = True
            continue
        if in_table:
            if line.startswith("}"):
                break
            for word in line.replace('"', " ").replace(",", " ").split():
                filter_classes.add(word)
    for name in filter_classes:
        assert name in css_text, f"premium.css does not style {name!r}"


def test_columns_split_on_separator_into_column_divs() -> None:
    """The `///` separator must split a columns block into column divs."""
    html = _run_filter("::: columns\nleft\n\n///\n\nright\n:::\n")
    assert html.count('<div class="column">') == 2
    assert "///" not in html


def test_columns_accept_a_thematic_break_as_separator() -> None:
    """A `---` line separates columns like the `///` line does."""
    html = _run_filter("::: columns\nleft\n\n---\n\nright\n:::\n")
    assert html.count('<div class="column">') == 2


def test_kpi_grid_splits_items_into_value_and_label() -> None:
    """Each bullet item becomes one kpi div with the value and the label."""
    html = _run_filter("::: kpi-grid\n- 12 | Pads\n- 4 | Backends\n:::\n")
    assert html.count('<div class="kpi">') == 2
    # The value and the label are separate paragraphs, so the stylesheet can
    # style them as distinct children of the tile.
    assert '<div class="kpi">\n<p>12</p>\n<p>Pads</p>\n</div>' in html


def test_formula_marks_operator_result_and_open_terms() -> None:
    """Operators, the result term, and the open placeholder get their class."""
    markdown = "::: formula\n- 2 | Tage\n- ×\n- offen | Wert\n- =\n- 10 | Summe\n:::\n"
    html = _run_filter(markdown)
    assert '<div class="term-operator">' in html
    assert '<div class="term term-result">' in html
    assert '<div class="term term-open">' in html


def test_signature_reads_one_party_per_table_column() -> None:
    """Each table column becomes one signature-party div, head row first."""
    markdown = "::: signature\n| Ada | Bob |\n|---|---|\n| CTO | CEO |\n:::\n"
    html = _run_filter(markdown)
    assert html.count('<div class="signature-party">') == 2
    assert html.index("Ada") < html.index("CTO")


def test_signature_single_party_table_creates_exactly_one_signer() -> None:
    """A one-party table creates one signer, not a second empty one.

    Pandoc sizes a pipe table by its separator line, so a one-party table
    written with a two-segment separator (`|---|---|`) carries an empty
    second column. That artifact must not become a second, empty party.
    """
    markdown = "::: signature\n| Ada |\n|---|---|\n| CTO |\n:::\n"
    html = _run_filter(markdown)
    assert html.count('<div class="signature-party">') == 1
    assert "Ada" in html


def test_signature_party_prints_fields_before_the_data_lines() -> None:
    """Each party draws the fields first and the data lines below them.

    The reference prints the name, role, and company under the signature
    line, and every signer keeps a date/place field and a signature field.
    """
    markdown = "::: signature\n| Ada |\n|---|\n| CTO |\n| Earth Corp |\n:::\n"
    html = _run_filter(markdown)
    assert html.count('<div class="signature-date">') == 1
    assert html.count('<div class="signature-sign">') == 1
    fields_idx = html.index('<div class="signature-fields">')
    data_idx = html.index('<div class="signature-data">')
    assert fields_idx < data_idx
    # The data block is a direct child of the signature column, and only
    # the signature field opens before it inside that column. The column
    # is the layout parent of field and lines, so they share a left edge;
    # the geometry test pins the rendered alignment.
    column_idx = html.index('<div class="signature-sign-column">')
    column_tag_end = html.index(">", column_idx) + 1
    between = html[column_tag_end:data_idx]
    assert '<div class="signature-sign">' in between
    assert between.count("<div") == 1
    # The data lines come out as separate paragraphs, one per table row.
    assert "<p>CTO</p>" in html
    assert "<p>Earth Corp</p>" in html


def test_signature_empty_cells_keep_the_line_positions() -> None:
    """Empty cells contribute nothing; the head row still names the party."""
    markdown = "::: signature\n| Ada | Bob |\n|---|---|\n| CTO | |\n| Earth Corp | |\n:::\n"
    html = _run_filter(markdown)
    assert html.count('<div class="signature-party">') == 2
    ada, bob = html.split('<div class="signature-party">')[1:]
    assert "<p>CTO</p>" in ada
    assert "<p>Earth Corp</p>" in ada
    # Bob's cells are empty below the head row: his block carries the name
    # from the head row and none of Ada's lines.
    assert "<p>Bob</p>" in bob
    assert "<p>CTO</p>" not in bob
    assert "<p>Earth Corp</p>" not in bob


def _walk_boxes(box: Any) -> Iterator[Any]:  # noqa: ANN401 - the box types come from the optional dependency
    """Yield a layout box and, depth first, every descendant box.

    The box types of WeasyPrint are private, so the boxes stay untyped
    here and the layout attributes are accessed as ``Any``.

    :param box: A WeasyPrint layout box, typically the page box.
    :yields: The box itself, then each descendant in document order.
    """
    yield box
    for child in getattr(box, "children", []) or []:
        yield from _walk_boxes(child)


def test_signature_details_render_at_the_signature_field_edge() -> None:
    """The rendered signer name starts at the left edge of the signature field.

    The markup nesting alone cannot prove the layout: the flex column of
    the stylesheet must put the "Unterschrift" caption and the data lines
    on one shared left edge on the printed page, for both signers of the
    two-party layout and for the single-party layout.
    """
    weasyprint = pytest.importorskip("weasyprint")
    markdown = (
        "::: signature\n| Robert Kautzky | Dr. Anna Muster |\n|---|---|\n"
        "| Geschäftsführer | Vorstand |\n| Neue Ufer GmbH | Kunde AG |\n:::\n\n"
        "::: signature\n| Dr. Anna Muster |\n|---|\n| Vorstand |\n| Kunde AG |\n:::\n"
    )
    html = _run_filter(markdown)
    css = (_ROOT / "src" / "renderknecht" / "resources" / "print.css").read_text()
    css += "\n" + (_ROOT / "src" / "renderknecht" / "resources" / "premium.css").read_text()
    document = weasyprint.HTML(
        string=f'<html><head><style>{css}</style></head><body class="markdown-body">{html}</body></html>'
    ).render()
    # The generated captions ("Datum, Ort", "Unterschrift") and the data
    # paragraphs all surface as text boxes; nbsp joins the name parts.
    captions: list[tuple[float, float]] = []
    names: list[tuple[float, float]] = []
    for box in _walk_boxes(document.pages[0]._page_box):
        text = getattr(box, "text", None)
        if not text or not text.strip():
            continue
        if text.strip() == "UNTERSCHRIFT":
            captions.append((box.position_x, box.position_y))
        if text.strip().replace("\xa0", " ") in ("Robert Kautzky", "Dr. Anna Muster"):
            names.append((box.position_x, box.position_y))
    # Three signers: two in the two-party block, one in the single-party
    # block. The name repeats across blocks, so every name must find its
    # own caption: same left edge, below the field's rule.
    assert len(names) == 3
    assert len(captions) == 3
    for name_x, name_y in names:
        assert any(
            caption_x == pytest.approx(name_x, abs=0.5) and caption_y < name_y
            for caption_x, caption_y in captions
        ), f"no signature caption at x={name_x} above y={name_y}"


def test_signature_gives_every_party_date_and_signature_fields() -> None:
    """Every party carries the narrow date field and the wider signature field.

    The reference draws one rule per signer with a date/place field beside
    it; the party data alone would leave the date field out.
    """
    markdown = "::: signature\n| Ada | Bob |\n|---|---|\n| CTO | CEO |\n:::\n"
    html = _run_filter(markdown)
    assert html.count('<div class="signature-fields">') == 2
    assert html.count('<div class="signature-date">') == 2
    assert html.count('<div class="signature-sign">') == 2


def test_task_item_keeps_its_block_structure() -> None:
    """A task item keeps nested lists and paragraphs; only the box char goes.

    The filter rebuilt each item from flattened inline text, which dropped
    nested lists and glued the next paragraph onto the label.
    """
    markdown = "- [ ] offene Aufgabe\n  - Unterpunkt A\n  - Unterpunkt B\n\nNachspann\n"
    html = _run_filter(markdown)
    assert '<div class="task-open">' in html
    # The nested list survives inside the item div, and the paragraph after
    # the list stays outside of it.
    assert html.index("<ul>") < html.index("Unterpunkt A")
    assert "Nachspann" in html
    assert html.index("Nachspann") > html.index("Unterpunkt B")
    assert "<input" not in html


def test_cover_bottom_emits_a_pagebreak_companion() -> None:
    """The anchored block gets a page-break sibling in the normal flow.

    The break is not on the block itself: an absolutely positioned block
    sits out of the page flow, so WeasyPrint ignores its break-after.
    """
    markdown = "::: cover-bottom\ntext\n:::\n\nnext\n"
    html = _run_filter(markdown)
    assert '<div class="cover-bottom">' in html
    assert '<div class="pagebreak">' in html
    assert html.index('<div class="pagebreak">') > html.index("cover-bottom")
    assert html.index("<p>next</p>") > html.index('<div class="pagebreak">')


def test_removed_profile_component_prints_ordinary_content() -> None:
    """An old kandidat block shows its content as ordinary Markdown.

    The component set dropped the profile cards: the filter does not know
    the class anymore, so the div passes untouched and the content stays
    visible in every output.
    """
    markdown = "::: kandidat\nIntro\n\n///\n\n**Name**\n\nRolle\n:::\n"
    html = _run_filter(markdown)
    assert "Intro" in html
    assert "Rolle" in html
    assert '<div class="profile">' not in html


def test_nested_cover_bottom_keeps_inner_columns() -> None:
    """A cover-bottom block splits its columns and keeps the fineprint."""
    markdown = (
        "::: cover-bottom\n"
        "::: columns\n**Für**\n\nKunde\n\n---\n\n**Von**\n\nBerater\n:::\n\n"
        "::: fineprint\nVertraulich\n:::\n"
        ":::\n"
    )
    html = _run_filter(markdown)
    assert '<div class="cover-bottom">' in html
    assert '<div class="columns">' in html
    assert '<div class="fineprint">' in html


def test_pagebreak_marker_becomes_a_pagebreak_div() -> None:
    """The comment marker turns into the div that print.css breaks on."""
    html = _run_filter("a\n\n<!-- pagebreak -->\n\nb\n")
    assert '<div class="pagebreak">' in html


def test_landscape_marker_wraps_the_next_block() -> None:
    """The single landscape marker wraps exactly the following block."""
    markdown = "a\n\n<!-- landscape -->\n\n| x |\n|---|\n| 1 |\n\nb\n"
    html = _run_filter(markdown)
    assert html.count('<div class="landscape">') == 1
    # The table sits inside the landscape div; the trailing text follows
    # after the div closes.
    assert html.index("<table") > html.index('<div class="landscape">')
    assert html.index("<p>b</p>") > html.index("</table>")


def test_stylesheet_drops_the_landscape_page_after_the_section() -> None:
    """The landscape rules force the page break that returns to portrait.

    WeasyPrint keeps a named page running for the content after the
    section, so the portrait text would continue on landscape pages
    without the forced break.
    """
    css_text = _STYLESHEET.read_text()
    landscape_rule = css_text.split(".landscape {")[1].split("}")[0]
    assert "break-after: page" in landscape_rule


def test_landscape_pair_wraps_every_block_between() -> None:
    """The start/end pair wraps all blocks between the markers."""
    markdown = "a\n\n<!-- landscape-start -->\n\nfirst\n\nsecond\n\n<!-- landscape-end -->\n\nb\n"
    html = _run_filter(markdown)
    assert html.count('<div class="landscape">') == 1
    assert html.index("first") < html.index("second")
    assert html.index("first") > html.index('<div class="landscape">')


def test_web_policy_strips_div_and_span_attributes() -> None:
    """On the web route, a pad cannot carry attributes into the document."""
    markdown = '::: {.x onclick="steal()"}\nhi\n:::\n\n[mark]{.mark onclick="x()"}\n'
    html = _run_filter(markdown, web=True)
    assert "onclick" not in html
    assert '<div class="x">' in html
    # Classes survive, so the component styling keeps working.
    assert "mark" in html


def test_cli_route_keeps_div_and_span_attributes() -> None:
    """Without the web policy, attributes pass through untouched."""
    markdown = '[mark]{.mark onclick="x()"}\n'
    html = _run_filter(markdown)
    assert "onclick" in html


def test_task_list_swaps_checkbox_characters_for_classes() -> None:
    """Task items become divs whose classes the print stylesheet draws."""
    markdown = "- [ ] offen\n- [x] fertig\n"
    html = _run_filter(markdown)
    assert '<div class="task-open">' in html
    assert '<div class="task-done">' in html
    assert "<input" not in html


def test_render_markdown_weasyprint_renders_premium_components(tmp_path: Path) -> None:
    """A real render carries the component markup through to the PDF."""
    pytest.importorskip("weasyprint")
    markdown = (
        "---\ntitle: Components\n---\n\n"
        "::: tip\n**Tipp**\n\nEin Tipp.\n:::\n\n"
        "::: kpi-grid\n- 12 | Pads\n- 4 | Backends\n:::\n\n"
        "- [ ] offen\n- [x] fertig\n"
    )
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown)
    assert pdf.startswith(b"%PDF")


def test_premium_example_resolves_both_logos() -> None:
    """The documented render of the premium example carries both logos.

    The README runs the command from `examples/`, because a relative
    `titlepage-logo` resolves against the working directory of the
    render. The example's front matter must therefore resolve its logo
    from that directory, and the resolved artwork must serve both slots:
    the cover and the running footer (`footer-logo: true`).
    """
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown = (_ROOT / "examples" / "premium-components.md").read_text()
    examples_dir = _ROOT / "examples"
    document_front = weasyprint_backend.document_front_matter(markdown)
    assert document_front.get("footer-logo") is True
    _, metadata = prepare_markdown_html(markdown)
    cover = weasyprint_backend.resolve_cover_settings(metadata, document_front, base_dir=examples_dir)
    footer_logo, cover_logo = resolve_print_logos(cover)
    assert cover_logo is not None, "the cover logo must resolve from examples/"
    assert footer_logo is not None, "footer-logo: true must reuse the cover artwork"


def test_print_stylesheet_bounds_every_image_to_the_type_area() -> None:
    """Uncaptained images scale to the type area like figure images do.

    A diagram image wider than the type area ran past the page edge and
    lost content; the rule must keep its height scaling, so the image
    keeps its aspect ratio.
    """
    css_text = (_ROOT / "src" / "renderknecht" / "resources" / "print.css").read_text()
    rule = css_text.split(".markdown-body img {")[1].split("}")[0]
    assert "max-width: 100%" in rule
    assert "height: auto" in rule
