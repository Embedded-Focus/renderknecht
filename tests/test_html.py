import importlib.resources
import json
import os
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from renderknecht.cli import main as cli_main
from renderknecht.renderers import html, pandoc
from renderknecht.renderers.weasyprint import DEFAULT_PDF_VARIANT
from renderknecht.util import pandoc_wrapper


@pytest.fixture()
def provide_env() -> Iterator[None]:
    orig_env = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(orig_env)


def _fake_mmdc_svg(run: MagicMock, configs: list[dict] | None = None) -> None:
    """Act like mmdc and write an SVG to the path after `-o`.

    :param run: The patched `subprocess.run`.
    :param configs: If not None, receives the parsed `-c` config of each
        call. The config file is in a temporary directory that is gone when
        `_run_mmdc` returns, so the fake reads it during the call.
    """

    def write_svg(command: list[str], **kwargs: object) -> MagicMock:
        if configs is not None:
            configs.append(json.loads(Path(command[command.index("-c") + 1]).read_text()))
        Path(command[command.index("-o") + 1]).write_bytes(b"<svg>diagram</svg>")
        return MagicMock(returncode=0, stdout=b"", stderr=b"")

    run.side_effect = write_svg


pytestmark = pytest.mark.usefixtures("provide_env")


DOCUMENT = """---
title: Test document
lang: de-AT
header-includes:
- |
  ```{=latex}
  \\usepackage{pdflscape}
  ```
fontfamily: sourcesanspro
titlepage: true
titlepage-logo: logo.pdf
---

# Hello, World!
"""


def _theme(document: str) -> str:
    """Resolve the theme the way the renderer does: from the merged metadata."""
    _, metadata = html.prepare_markdown_html(document)
    return html.resolve_theme(metadata)


def _mermaid_look(document: str) -> str:
    """Resolve the Mermaid look the way the renderer does: from the merged metadata."""
    _, metadata = html.prepare_markdown_html(document)
    return html.resolve_mermaid_look(metadata)


def test_resolve_theme_defaults_to_system() -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    assert _theme("# Hello\n") == "system"
    assert _theme("---\ntitle: x\n---\n# Hello\n") == "system"


@pytest.mark.parametrize("theme", ["light", "dark", "system"])
def test_resolve_theme_reads_front_matter_key(theme: str) -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    assert _theme(f"---\ntheme: {theme}\n---\n# Hello\n") == theme


def test_resolve_theme_rejects_non_string_theme() -> None:
    """A theme value that is not a string must fail the render."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    for value in ("[dark]", "1"):
        with pytest.raises(html.UnsupportedThemeError, match="Unsupported theme"):
            _theme(f"---\ntheme: {value}\n---\n# Hello\n")


def test_resolve_theme_treats_null_as_default() -> None:
    """A missing key and an explicit null both mean the default theme."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    assert _theme("# Hello\n") == "system"
    assert _theme("---\ntheme: null\n---\n# Hello\n") == "system"


def test_resolve_theme_rejects_unknown_theme() -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    with pytest.raises(ValueError, match="banana"):
        _theme("---\ntheme: banana\n---\n# Hello\n")


def test_resolve_theme_reads_preamble_theme(tmp_path: Path) -> None:
    """A `theme` in the user preamble applies when the document sets none."""
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text("theme: dark\n")
    os.environ["PREAMBLE_YAML"] = str(preamble)
    assert _theme("---\ntitle: x\n---\n# Hello\n") == "dark"


def test_resolve_theme_document_overrides_preamble_theme(tmp_path: Path) -> None:
    """The document's `theme` wins over the preamble's."""
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text("theme: dark\n")
    os.environ["PREAMBLE_YAML"] = str(preamble)
    assert _theme("---\ntheme: light\n---\n# Hello\n") == "light"


def test_resolve_mermaid_look_defaults_to_classic() -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    assert _mermaid_look("# Hello\n") == "classic"
    assert _mermaid_look("---\ntitle: x\n---\n# Hello\n") == "classic"


@pytest.mark.parametrize("look", ["neo", "classic"])
def test_resolve_mermaid_look_reads_front_matter_key(look: str) -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    assert _mermaid_look(f"---\nmermaid-look: {look}\n---\n# Hello\n") == look


def test_resolve_mermaid_look_treats_null_as_default() -> None:
    """A missing key and an explicit null both mean the default look."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    assert _mermaid_look("# Hello\n") == "classic"
    assert _mermaid_look("---\nmermaid-look: null\n---\n# Hello\n") == "classic"


def test_resolve_mermaid_look_rejects_unknown_look() -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    with pytest.raises(html.UnsupportedMermaidLookError, match="Unsupported mermaid-look"):
        _mermaid_look("---\nmermaid-look: sketchy\n---\n# Hello\n")


def test_resolve_mermaid_look_rejects_non_string_look() -> None:
    """A look value that is not a string must fail the render."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    with pytest.raises(html.UnsupportedMermaidLookError, match="Unsupported mermaid-look"):
        _mermaid_look("---\nmermaid-look: [neo]\n---\n# Hello\n")


def test_resolve_mermaid_look_document_overrides_preamble_look(tmp_path: Path) -> None:
    """The document's `mermaid-look` wins over the preamble's."""
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text("mermaid-look: classic\n")
    os.environ["PREAMBLE_YAML"] = str(preamble)
    assert _mermaid_look("---\nmermaid-look: neo\n---\n# Hello\n") == "neo"


def test_prepare_markdown_html_drops_latex_metadata() -> None:
    """LaTeX-only front matter must not reach the HTML reader as metadata."""
    markdown, metadata = html.prepare_markdown_html(DOCUMENT)

    assert "usepackage" not in markdown
    assert "titlepage-logo" not in markdown
    assert "fontfamily" not in markdown
    assert metadata["title"] == "Test document"
    assert metadata["lang"] == "de-AT"
    assert "header-includes" not in metadata
    assert "pandoc-latex-environment" not in metadata
    # The plain `titlepage` key is not LaTeX-only: it is the shared cover
    # switch of the WeasyPrint print path, which reads the document's own
    # value from the merged metadata. The HTML export carries it unused.
    assert metadata["titlepage"] is True


def test_prepare_markdown_html_keeps_body_intact_without_front_matter() -> None:
    markdown = "# Hello, World!\n\n---\n\ntext\n"
    enriched, _ = html.prepare_markdown_html(markdown)
    assert enriched.startswith("---\n")
    assert enriched.endswith("---\n" + markdown)


def test_prepare_markdown_html_reads_preamble_without_front_matter(tmp_path: Path) -> None:
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text("theme: dark\nlang: de-AT\n")
    os.environ["PREAMBLE_YAML"] = str(preamble)
    _, metadata = html.prepare_markdown_html("# Hello\n")
    assert metadata["lang"] == "de-AT"
    assert html.resolve_theme(metadata) == "dark"


def test_prepare_markdown_html_expands_authors_and_today_date() -> None:
    markdown, metadata = html.prepare_markdown_html(
        "---\nauthor:\n  - First Name\ndate: today\n---\n\ntext\n"
    )
    assert "First Name" in markdown
    assert metadata["author"] == ["First Name"]
    assert metadata["date"] != "today"


def test_prepare_markdown_html_applies_preamble_lang(tmp_path: Path) -> None:
    """A `lang` in the user preamble reaches the HTML export."""
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text("lang: de\n")
    os.environ["PREAMBLE_YAML"] = str(preamble)

    _, metadata = html.prepare_markdown_html("---\ntitle: x\n---\n")

    assert metadata["lang"] == "de"


def test_prepare_markdown_html_document_overrides_preamble(tmp_path: Path) -> None:
    """The document's front matter wins over the preamble."""
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text("lang: de\n")
    os.environ["PREAMBLE_YAML"] = str(preamble)

    _, metadata = html.prepare_markdown_html("---\nlang: en\n---\n")

    assert metadata["lang"] == "en"


def test_prepare_markdown_html_drops_preamble_latex_keys() -> None:
    """The bundled preamble's LaTeX keys must not reach the HTML export."""
    _, metadata = html.prepare_markdown_html("---\ntitle: x\n---\n")

    assert "header-includes" not in metadata
    assert "fontfamily" not in metadata
    # The preamble's own `titlepage` value is stripped from the merge: it is
    # the cover switch, and a preamble default must not read as the
    # document's choice.
    assert not any(key.startswith("titlepage") for key in metadata)


def test_prepare_markdown_html_keeps_the_document_cover_switch(
    tmp_path: Path,
) -> None:
    """A document-level `titlepage` survives the merge; a preamble-level one does not."""
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text("titlepage: true\n")
    os.environ["PREAMBLE_YAML"] = str(preamble)

    _, metadata = html.prepare_markdown_html("---\ntitle: x\ntitlepage: false\n---\n")
    assert metadata["titlepage"] is False

    _, metadata = html.prepare_markdown_html("---\ntitle: x\n---\n")
    assert "titlepage" not in metadata


def test_prepare_markdown_html_defaults_to_linked_citations() -> None:
    """The HTML export mirrors the bundled PDF preamble's linked citations."""
    _, metadata = html.prepare_markdown_html("---\ntitle: x\n---\n\nSee [@source].\n")
    assert metadata["link-citations"] is True

    _, metadata = html.prepare_markdown_html("---\nlink-citations: false\n---\n\nSee [@source].\n")
    assert metadata["link-citations"] is False


def test_html_arguments_use_the_html5_writer_and_bundled_template() -> None:
    args = pandoc_wrapper.determine_pandoc_html_arguments({})

    assert "-t" in args and args[args.index("-t") + 1] == "html5"
    template = Path(args[args.index("--template") + 1])
    assert template.is_file()
    assert template.name == "html-template.html"
    # The LaTeX-only pieces of the PDF path stay out.
    joined = " ".join(args)
    assert "eisvogel" not in joined
    assert "ascii-code" not in joined
    assert "pandoc-latex-environment" not in joined
    assert "--pdf-engine" not in joined


def test_html_arguments_enable_task_lists_on_the_pdf_dialect() -> None:
    args = pandoc_wrapper.determine_pandoc_html_arguments({})

    reader = args[args.index("-f") + 1]
    assert reader.startswith("markdown+")
    assert "+task_lists" in reader
    assert "+grid_tables" in reader
    assert "+tex_math_dollars" in reader


def test_html_arguments_disable_pandoc_document_css() -> None:
    """Pandoc's default document CSS must not narrow the page to 36em."""
    args = pandoc_wrapper.determine_pandoc_html_arguments({}, "light")
    index = args.index("--metadata")
    assert args[index + 1] == "document-css=false"


def test_html_arguments_inline_the_theme_stylesheet() -> None:
    """The stylesheet rides in a template variable, not as a file reference."""
    args = pandoc_wrapper.determine_pandoc_html_arguments({}, "system")
    stylesheet = next(arg for arg in args if arg.startswith("stylesheet:"))
    assert ".markdown-body" in stylesheet
    assert "@media (prefers-color-scheme: dark)" in stylesheet

    args = pandoc_wrapper.determine_pandoc_html_arguments({}, "light")
    stylesheet = next(arg for arg in args if arg.startswith("stylesheet:"))
    assert "@media (prefers-color-scheme)" not in stylesheet


def test_html_arguments_declare_the_root_color_scheme() -> None:
    args = pandoc_wrapper.determine_pandoc_html_arguments({}, "system")
    assert "color-scheme:light dark" in args
    assert "color-scheme:light" in pandoc_wrapper.determine_pandoc_html_arguments({}, "light")
    assert "color-scheme:dark" in pandoc_wrapper.determine_pandoc_html_arguments({}, "dark")


def test_html_arguments_request_pandoc_token_markup() -> None:
    """pandoc must wrap the code tokens in spans, because the page carries no JavaScript highlighter."""
    args = pandoc_wrapper.determine_pandoc_html_arguments({}, "light")
    assert "--syntax-highlighting=pygments" in args


def test_pdf_arguments_keep_idiomatic_highlighting() -> None:
    """The PDF path needs no token markup: idiomatic keeps its own LaTeX highlighting setup."""
    args = pandoc_wrapper.determine_pandoc_arguments({})
    assert "--syntax-highlighting=idiomatic" in args
    assert "--syntax-highlighting=pygments" not in args


# Every token class that the pandoc highlighting CSS names, taken from the
# per-class comments ("/* Keyword */" and so on) in the CSS that pandoc
# 3.12.1 inlines for the pygments style.
PANDOC_TOKEN_CLASSES = frozenset(
    [
        "al",
        "an",
        "at",
        "bn",
        "bu",
        "cf",
        "ch",
        "cn",
        "co",
        "cv",
        "do",
        "dt",
        "dv",
        "er",
        "ex",
        "fl",
        "fu",
        "im",
        "in",
        "kw",
        "op",
        "ot",
        "pp",
        "sc",
        "ss",
        "st",
        "va",
        "vs",
        "wa",
    ]
)


def _strip_comments(css: str) -> str:
    """Return the CSS without its comments.

    The header comment of each code-color file names classes such as
    `code span.kw`. A test that searches the raw text counts them as rules.
    """
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_syntax_stylesheets_color_every_token_class() -> None:
    """Each file must name every class, so no pygments color leaks onto a dark page."""
    resources = importlib.resources.files("renderknecht") / "resources"
    for name in ("syntax-light.css", "syntax-dark.css"):
        css = _strip_comments((resources / name).read_text())
        classes = set(re.findall(r"span\.([a-z]{2})\b", css))
        assert classes == PANDOC_TOKEN_CLASSES, name


@pytest.mark.parametrize("palette", ["light", "dark"])
def test_syntax_stylesheets_reset_weight_and_style_for_every_class(palette: str) -> None:
    """The pygments rules make some tokens bold or italic, and GitHub shows none of them that way."""
    resources = importlib.resources.files("renderknecht") / "resources"
    css = _strip_comments((resources / f"syntax-{palette}.css").read_text())
    reset: set[str] = set()
    for selector, body in re.findall(r"([^{}]+)\{([^}]*)\}", css):
        if "font-weight: normal" in body and "font-style: normal" in body:
            reset |= set(re.findall(r"span\.([a-z]{2})\b", selector))
    assert reset == PANDOC_TOKEN_CLASSES


@pytest.mark.parametrize("palette", ["light", "dark"])
def test_syntax_stylesheets_use_the_vendored_code_colors(palette: str) -> None:
    """The colors come from the .pl-* rules of the vendored file, so a stale or swapped color must fail."""
    resources = importlib.resources.files("renderknecht") / "resources"
    syntax = (resources / f"syntax-{palette}.css").read_text()
    vendored = (resources / f"github-markdown-{palette}.css").read_text()
    colors = set(re.findall(r"#[0-9a-f]{6}\b", syntax))
    assert colors
    assert colors <= set(re.findall(r"#[0-9a-f]{6}\b", vendored))


@pytest.mark.parametrize(
    ("theme", "light_color", "dark_color", "media_blocks"),
    [
        ("light", True, False, 0),
        ("dark", False, True, 0),
        ("system", True, True, 1),
    ],
)
def test_syntax_stylesheet_follows_theme(
    theme: str, light_color: bool, dark_color: bool, media_blocks: int
) -> None:
    css = pandoc_wrapper.syntax_stylesheet(theme)
    assert ("#cf222e" in css) is light_color
    assert ("#ff7b72" in css) is dark_color
    assert css.count("@media (prefers-color-scheme: dark)") == media_blocks
    if media_blocks:
        # The dark palette must sit inside the media query, not before it.
        assert css.index("#ff7b72") > css.index("@media (prefers-color-scheme: dark)")


def test_syntax_stylesheet_rejects_unknown_theme() -> None:
    with pytest.raises(KeyError):
        pandoc_wrapper.syntax_stylesheet("sepia")


def test_mermaid_looks_cover_every_palette() -> None:
    """embed_diagrams_html() looks up one Mermaid theme per palette word, and a missing word stops the render."""
    palettes = {
        word for _, color_scheme in pandoc_wrapper.HTML_THEMES.values() for word in color_scheme.split()
    }
    for look, themes in pandoc_wrapper.MERMAID_LOOKS.items():
        assert set(themes) == palettes, look


def test_html_arguments_inline_the_syntax_stylesheet() -> None:
    """The code colors must ride in the same template variable as the theme stylesheet."""
    args = pandoc_wrapper.determine_pandoc_html_arguments({}, "dark")
    stylesheet = next(arg for arg in args if arg.startswith("stylesheet:"))
    assert stylesheet.endswith(pandoc_wrapper.syntax_stylesheet("dark"))


def test_html_arguments_support_toc_and_crossref_options() -> None:
    metadata = {"pandoc-options": ["toc", "crossref"]}
    args = pandoc_wrapper.determine_pandoc_html_arguments(metadata)

    assert "--toc" in args
    crossref_index = args.index("pandoc-crossref")
    assert args[crossref_index - 1] == "--filter"
    # Citeproc runs after the crossref filter, like in the PDF path.
    assert args.index("--citeproc") > crossref_index


def test_html_arguments_pass_resource_path_from_work_dir() -> None:
    os.environ["WORK_DIR"] = "/work"
    args = pandoc_wrapper.determine_pandoc_html_arguments({})
    assert args[args.index("--resource-path") + 1] == "/work"


def test_html_arguments_citeproc_setup_matches_pdf_path() -> None:
    args = pandoc_wrapper.determine_pandoc_html_arguments({})
    assert "--citeproc" in args
    csl = Path(args[args.index("--csl") + 1])
    assert csl.name == "ieee.csl"
    assert csl.is_file()


def test_embed_diagrams_html_encodes_graphviz_as_data_url() -> None:
    rendered = MagicMock(return_value="<svg>graph</svg>")
    with patch.dict(pandoc.TOOLS, {"graphviz": pandoc.Tool(rendered, ".svg")}):
        markdown, dark_variants = html.embed_diagrams_html(
            "```graphviz [A figure|{#fig:x}]\ndigraph { a -> b }\n```\n", "system", "classic"
        )

    assert dark_variants == {}
    assert markdown.startswith("\n![A figure](data:image/svg+xml;base64,")
    assert "{#fig:x}" in markdown
    rendered.assert_called_once_with("digraph { a -> b }\n")


def test_embed_diagrams_html_renders_one_mermaid_svg_for_fixed_themes() -> None:
    with patch.object(pandoc, "render_mermaid_svg", return_value="<svg>m</svg>") as render:
        markdown, dark_variants = html.embed_diagrams_html(
            "```mermaid\ngraph TD\n  A-->B\n```\n", "dark", "classic"
        )

    render.assert_called_once_with("graph TD\n  A-->B\n", "dark", look="classic")
    # The fence regex leaves the newline behind the closing fence in place.
    assert markdown == f"\n![]({html._data_url('<svg>m</svg>')})\n"
    assert dark_variants == {}


def test_embed_diagrams_html_renders_both_mermaid_variants_for_system() -> None:
    svgs = {"default": "<svg>light</svg>", "dark": "<svg>dark</svg>"}
    with patch.object(pandoc, "render_mermaid_svg", side_effect=lambda markup, theme, look: svgs[theme]):
        _, dark_variants = html.embed_diagrams_html(
            "```mermaid\ngraph TD\n  A-->B\n```\n", "system", "classic"
        )

    light_url = html._data_url("<svg>light</svg>")
    assert dark_variants == {light_url: html._data_url("<svg>dark</svg>")}


def test_embed_diagrams_html_uses_neo_themes_for_system() -> None:
    calls: list[tuple[str, str]] = []

    def fake_svg(markup: str, theme: str, look: str) -> str:
        calls.append((theme, look))
        return f"<svg>{theme}</svg>"

    with patch.object(pandoc, "render_mermaid_svg", side_effect=fake_svg):
        _, dark_variants = html.embed_diagrams_html("```mermaid\ngraph TD\n  A-->B\n```\n", "system", "neo")

    assert calls == [("neo", "neo"), ("neo-dark", "neo")]
    light_url = html._data_url("<svg>neo</svg>")
    assert dark_variants == {light_url: html._data_url("<svg>neo-dark</svg>")}


MERMAID_ROOT = (
    '<svg id="my-svg" width="100%" xmlns="http://www.w3.org/2000/svg" class="flowchart" '
    'style="max-width: 154.5px;" viewBox="-8 -8 154.5 278" role="graphics-document document">'
)


def test_fix_mermaid_svg_size_replaces_relative_width_with_viewbox_size() -> None:
    svg = f'{MERMAID_ROOT}<g><text width="100%">A</text></g></svg>'

    result = html.fix_mermaid_svg_size(svg)

    assert result == (
        '<svg width="154.5" height="278" id="my-svg" xmlns="http://www.w3.org/2000/svg" '
        'class="flowchart" style="max-width: 154.5px;" viewBox="-8 -8 154.5 278" '
        'role="graphics-document document"><g><text width="100%">A</text></g></svg>'
    )


def test_fix_mermaid_svg_size_adds_size_when_width_is_missing() -> None:
    svg = "<?xml version='1.0'?>\n<svg viewBox='0,0,300,120' height='50%'><g/></svg>"

    result = html.fix_mermaid_svg_size(svg)

    assert (
        result == "<?xml version='1.0'?>\n<svg width=\"300\" height=\"120\" viewBox='0,0,300,120'><g/></svg>"
    )


@pytest.mark.parametrize(
    "svg",
    [
        '<svg width="500" viewBox="0 0 154 278"></svg>',
        '<svg width="100%"></svg>',
        '<svg width="100%" viewBox="0 0 154"></svg>',
        '<svg width="100%" viewBox="0 0 0 278"></svg>',
        '<svg width="100%" viewBox="0 0 wide 278"></svg>',
        "<p>no svg</p>",
    ],
)
def test_fix_mermaid_svg_size_keeps_svg_without_usable_size(svg: str) -> None:
    assert html.fix_mermaid_svg_size(svg) == svg


def test_embed_diagrams_html_gives_mermaid_svgs_their_drawn_size() -> None:
    with patch.object(pandoc, "render_mermaid_svg", return_value=f"{MERMAID_ROOT}</svg>"):
        markdown, _ = html.embed_diagrams_html("```mermaid\ngraph TD\n  A-->B\n```\n", "dark", "classic")

    sized = html.fix_mermaid_svg_size(f"{MERMAID_ROOT}</svg>")
    assert 'width="154.5"' in sized
    assert markdown == f"\n![]({html._data_url(sized)})\n"


def test_embed_dark_variants_wraps_mermaid_image_in_picture() -> None:
    light = html._data_url("<svg>light</svg>")
    dark = html._data_url("<svg>dark</svg>")
    source = f'<figure><img src="{light}" alt="diagram" /><figcaption>diagram</figcaption></figure>'

    result = html.embed_dark_variants(source, {light: dark})

    assert result == (
        f"<figure><picture>"
        f'<source media="(prefers-color-scheme: dark)" srcset="{dark}" />'
        f'<img src="{light}" alt="diagram" /></picture>'
        f"<figcaption>diagram</figcaption></figure>"
    )


def test_embed_dark_variants_ignores_other_images() -> None:
    source = '<img src="photo.png" alt="photo" />'
    assert html.embed_dark_variants(source, {}) == source


@patch("renderknecht.renderers.pandoc.subprocess.run")
def test_render_mermaid_svg_passes_theme_config_to_mmdc(run: MagicMock) -> None:
    """The Mermaid theme rides in the initialize config file given to mmdc."""
    configs: list[dict] = []
    _fake_mmdc_svg(run, configs)

    assert pandoc.render_mermaid_svg("graph TD\n  A-->B\n", "dark", look="classic") == "<svg>diagram</svg>"

    command = run.call_args.args[0]
    assert [config["theme"] for config in configs] == ["dark"]
    assert command[command.index("-o") + 1].endswith(".svg")


@patch("renderknecht.renderers.pandoc.subprocess.run")
@pytest.mark.parametrize(
    ("theme", "look"),
    [("default", "classic"), ("dark", "classic"), ("neo", "neo"), ("neo-dark", "neo")],
)
def test_render_mermaid_svg_sends_the_look_to_mmdc(run: MagicMock, theme: str, look: str) -> None:
    """The theme and the look ride in the initialize config file given to mmdc."""
    configs: list[dict] = []
    _fake_mmdc_svg(run, configs)

    pandoc.render_mermaid_svg("graph TD\n  A-->B\n", theme, look=look)

    assert [(config["theme"], config["look"]) for config in configs] == [(theme, look)]


@patch("renderknecht.renderers.pandoc.subprocess.run")
def test_render_mermaid_svg_uses_a_font_with_arial_widths(run: MagicMock) -> None:
    """Mermaid sizes each label box for the font of the container.

    Readers must draw the label with a font of the same widths, or the
    browser cuts off the end of the text.
    """
    configs: list[dict] = []
    _fake_mmdc_svg(run, configs)

    pandoc.render_mermaid_svg("graph TD\n  A-->B\n", "default", look="classic")

    font = pandoc.MERMAID_HTML_FONT_FAMILY
    assert font.startswith("Arial, Liberation Sans")
    assert '"' not in font
    assert configs[0]["fontFamily"] == font
    assert configs[0]["themeVariables"] == {"fontFamily": font}


@patch("renderknecht.renderers.pandoc.subprocess.run")
def test_render_mermaid_svg_requests_transparent_background(run: MagicMock) -> None:
    """mmdc writes its default white background into the SVG; the page color must show through instead."""
    _fake_mmdc_svg(run)

    assert pandoc.render_mermaid_svg("graph TD\n  A-->B\n", "default", look="classic") == "<svg>diagram</svg>"

    command = run.call_args.args[0]
    assert command[command.index("-b") + 1] == "transparent"


@patch("renderknecht.renderers.pandoc.subprocess.run")
def test_render_mermaid_svg_lets_mermaid_args_override_background(run: MagicMock) -> None:
    """A user can set their own canvas color through MERMAID_ARGS, because the last -b wins."""
    os.environ["MERMAID_ARGS"] = "-b red"
    _fake_mmdc_svg(run)

    assert pandoc.render_mermaid_svg("graph TD\n  A-->B\n", "default", look="classic") == "<svg>diagram</svg>"

    command = run.call_args.args[0]
    assert command.index("red") > command.index("transparent")


def test_render_markdown_html_runs_the_pipeline_and_wraps_dark_variants() -> None:
    light = html._data_url("<svg>default</svg>")
    dark = html._data_url("<svg>dark</svg>")
    rendered_html = f'<figure><img src="{light}" alt="d" /><figcaption>d</figcaption></figure>'
    processes: list = []

    class FakeProcess:
        returncode = 0

        def __init__(self, command: list[str], **kwargs: object) -> None:
            self.command = command
            self.input = b""
            processes.append(self)

        def communicate(self, input: bytes | None = None) -> tuple[bytes, bytes]:
            self.input = input or b""
            return rendered_html.encode(), b""

    with (
        patch.object(
            pandoc, "render_mermaid_svg", side_effect=lambda markup, theme, look: f"<svg>{theme}</svg>"
        ),
        patch("renderknecht.renderers.html.subprocess.Popen", side_effect=FakeProcess),
    ):
        result = html.render_markdown_html("```mermaid\ngraph TD\n  A-->B\n```\n")

    process = processes[0]
    assert process.command[0] == "pandoc"
    # The diagram reaches pandoc as the light data URL...
    assert light in process.input.decode()
    # ...and leaves the renderer wrapped in a picture with the dark variant.
    assert f'srcset="{dark}"' in result.decode()
    assert "<picture>" in result.decode()


def test_render_markdown_html_keeps_upload_urls(tmp_path: Path) -> None:
    """HedgeDoc upload URLs pass through to pandoc unchanged.

    A browser cannot open the server paths that the PDF path rewrites the
    URLs into, so the HTML export must not touch them, even when the uploads
    volume is mounted.
    """
    processes: list = []

    class FakeProcess:
        returncode = 0

        def __init__(self, command: list[str], **kwargs: object) -> None:
            self.command = command
            self.input = b""
            processes.append(self)

        def communicate(self, input: bytes | None = None) -> tuple[bytes, bytes]:
            self.input = input or b""
            return b"<html></html>", b""

    with (
        patch("renderknecht.renderers.pandoc._UPLOADS_DIR", tmp_path),
        patch("renderknecht.renderers.html.subprocess.Popen", side_effect=FakeProcess),
    ):
        html.render_markdown_html("![x](https://doc.example/uploads/a.png)\n")

    assert "https://doc.example/uploads/a.png" in processes[0].input.decode()


def test_render_markdown_html_reports_pandoc_failures() -> None:
    class FailingProcess:
        returncode = 1

        def __init__(self, command: list[str], **kwargs: object) -> None:
            pass

        def communicate(self, input: bytes | None = None) -> tuple[bytes, bytes]:
            return b"", b"pandoc died"

    with (
        pytest.raises(subprocess.CalledProcessError),
        patch("renderknecht.renderers.html.subprocess.Popen", side_effect=FailingProcess),
    ):
        html.render_markdown_html("# Hello\n")


def _content_width(document: str) -> str:
    """Resolve the content width the way the renderer does: from the merged metadata."""
    _, metadata = html.prepare_markdown_html(document)
    return html.resolve_content_width(metadata)


def test_resolve_content_width_defaults_to_github_container_width() -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    assert _content_width("# Hello\n") == "1280px"
    assert _content_width("---\ncontent-width: null\n---\n# Hello\n") == "1280px"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("900", "900px"),
        ("1000.5", "1000.5px"),
        ("60em", "60em"),
        ("'42.5rem'", "42.5rem"),
        ("80ch", "80ch"),
        ("90%", "90%"),
        ("95vw", "95vw"),
        ("none", "none"),
    ],
)
def test_resolve_content_width_reads_front_matter_key(value: str, expected: str) -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    assert _content_width(f"---\ncontent-width: {value}\n---\n# Hello\n") == expected


@pytest.mark.parametrize(
    "value",
    ["0", "-5", "true", "wide", "0px", "'60'", "'60 em'", "10pt", "'1px; } body { color: red'", "[1, 2]"],
)
def test_resolve_content_width_rejects_unsupported_value(value: str) -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    with pytest.raises(html.UnsupportedContentWidthError):
        _content_width(f"---\ncontent-width: {value}\n---\n# Hello\n")


def test_resolve_content_width_document_overrides_preamble(tmp_path: Path) -> None:
    preamble = tmp_path / "preamble.yaml"
    preamble.write_text("content-width: 50em\n")
    os.environ["PREAMBLE_YAML"] = str(preamble)
    assert _content_width("# Hello\n") == "50em"
    assert _content_width("---\ncontent-width: 70em\n---\n# Hello\n") == "70em"


def test_html_arguments_pass_the_content_width() -> None:
    command = pandoc_wrapper.determine_pandoc_html_arguments({}, "light", "60em")
    assert command[command.index("content-width:60em") - 1] == "--variable"
    assert "content-width:1280px" in pandoc_wrapper.determine_pandoc_html_arguments({})


def test_render_markdown_html_rejects_unknown_theme() -> None:
    with pytest.raises(ValueError, match="banana"):
        html.render_markdown_html("---\ntheme: banana\n---\n# Hello\n")


def test_template_keeps_pandoc_essentials() -> None:
    template = (pandoc._RESOURCES / "html-template.html").read_text()

    assert 'class="markdown-body"' in template
    assert "$styles.html()$" in template
    assert "charset" in template
    assert "viewport" in template
    assert "Untitled document" in template
    assert "$table-of-contents$" in template
    assert "$if(title)$$pagetitle$$else$Untitled document$endif$" in template
    assert "$math$" in template


def test_template_matches_github_code_line_height() -> None:
    """pandoc's line height for highlighted code differs from the one of github-markdown-css."""
    template = (pandoc._RESOURCES / "html-template.html").read_text()
    assert ".markdown-body pre > code.sourceCode > span {" in template
    assert "line-height: 1.45;" in template
    assert "height: 1.45em;" in template


def test_template_layout_block_comes_after_the_vendored_stylesheet() -> None:
    """The reading column must win the cascade against github-markdown-css.

    The vendored stylesheet styles ``.markdown-body`` too and resets
    ``margin`` to 0. Same specificity, so source order decides: when the
    template's layout block sits before ``$stylesheet$``, the column loses
    ``margin: 0 auto`` and pins to the left edge.
    """
    template = (pandoc._RESOURCES / "html-template.html").read_text()
    layout = template.index("margin: 0 auto;")
    stylesheet = template.index("$stylesheet$")
    vendored_reset = template.index(".markdown-body {", stylesheet)
    assert layout > vendored_reset
    # A fixed number here would ignore the `content-width` front-matter key.
    assert "max-width: $content-width$;" in template


def test_cli_html_rejects_unsupported_content_width_with_nonzero_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    monkeypatch.setattr(
        "sys.argv", ["renderknecht", "--format", "html", "---\ncontent-width: wide\n---\n# Hi\n"]
    )
    with pytest.raises(SystemExit) as exit_info:
        cli_main()
    assert exit_info.value.code == 1


def test_template_centers_diagrams_by_their_data_url() -> None:
    """The centering rules must find every diagram that embed_diagrams_html() writes."""
    template = (pandoc._RESOURCES / "html-template.html").read_text()
    prefix = html._data_url("<svg/>").split(",")[0].removesuffix(";base64")
    assert prefix == "data:image/svg+xml"
    rule = template.index(f'.markdown-body img[src^="{prefix}"] {{')
    assert "margin-left: auto;" in template[rule : template.index("}", rule)]
    assert f'.markdown-body figure:has(img[src^="{prefix}"]) > figcaption' in template


def test_vendored_stylesheets_are_bundled_and_licensed() -> None:
    for name in ("github-markdown.css", "github-markdown-light.css", "github-markdown-dark.css"):
        css = pandoc._RESOURCES / name
        assert css.is_file()
        assert ".markdown-body" in css.read_text()
    license_text = (pandoc._RESOURCES / "LICENSE-github-markdown-css").read_text()
    assert "MIT License" in license_text
    assert (pandoc._RESOURCES / "github-markdown-css-VENDORED.md").is_file()


def test_cli_default_renders_pdf(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture
) -> None:
    monkeypatch.delenv("PDF_BACKEND", raising=False)
    monkeypatch.setattr("sys.argv", ["renderknecht", "# Hello\n"])
    with patch(
        "renderknecht.cli.weasyprint_backend.render_markdown_weasyprint", return_value=b"%PDF-1.7"
    ) as render_pdf:
        cli_main()

    render_pdf.assert_called_once_with("# Hello\n", pdf_variant=DEFAULT_PDF_VARIANT)
    assert capsysbinary.readouterr().out == b"%PDF-1.7"


def test_cli_html_flag_dispatches_to_html_renderer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["renderknecht", "--format", "html", "# Hello\n"])
    with patch("renderknecht.cli.html.render_markdown_html", return_value=b"<html></html>") as render_html:
        cli_main()

    render_html.assert_called_once_with("# Hello\n")


def test_cli_invalid_format_exits_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["renderknecht", "--format", "docx", "# Hello\n"])
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 2


def test_cli_missing_tool_fails_cleanly(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """A missing external tool exits nonzero with empty stdout, without a traceback."""
    monkeypatch.setattr(
        "sys.argv", ["renderknecht", "--format", "html", "```mermaid\ngraph TD\n  A-->B\n```\n"]
    )

    def raise_not_found(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError(2, "No such file or directory", "mmdc")

    with (
        pytest.raises(SystemExit) as exc,
        patch("renderknecht.renderers.pandoc.render_mermaid_svg", side_effect=raise_not_found),
    ):
        cli_main()
    assert exc.value.code == 1
    assert capsysbinary.readouterr().out == b""
    assert "mmdc" in caplog.text


def test_cli_html_rejects_unknown_theme_with_nonzero_exit(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """An unsupported front-matter theme fails the render, without stdout output."""
    monkeypatch.setattr("sys.argv", ["renderknecht", "--format", "html", "---\ntheme: banana\n---\n"])
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 1
    assert capsysbinary.readouterr().out == b""
    assert "banana" in caplog.text


def test_cli_html_rejects_unknown_mermaid_look_with_nonzero_exit(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture, caplog: pytest.LogCaptureFixture
) -> None:
    """An unsupported front-matter look fails the render, without stdout output."""
    monkeypatch.setattr("sys.argv", ["renderknecht", "--format", "html", "---\nmermaid-look: sketchy\n---\n"])
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 1
    assert capsysbinary.readouterr().out == b""
    assert "sketchy" in caplog.text
