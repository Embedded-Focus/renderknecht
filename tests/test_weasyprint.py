import base64
import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from renderknecht.cli import InvalidBackendError, resolve_pdf_backend
from renderknecht.cli import main as cli_main
from renderknecht.renderers import pandoc
from renderknecht.renderers import weasyprint as weasyprint_backend
from renderknecht.renderers.html import prepare_markdown_html
from renderknecht.util.pandoc_wrapper import (
    PDF_CREATOR,
    determine_pandoc_html_arguments,
    determine_pandoc_print_arguments,
    normalize_date_meta,
)
from tests.pdf_helpers import css_color, pdf_decompressed_text, pdf_fill_colors, tiny_png


@pytest.fixture()
def provide_env() -> Iterator[None]:
    orig_env = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(orig_env)


def _fake_mmdc(run: MagicMock, svg: str = "<svg>\n<text>label</text>\n</svg>") -> None:
    """Act like mmdc and write the output format to the path after `-o`.

    The fake writes the SVG text for an `.svg` target and a PNG for any
    other target, like the real mmdc does for the print path's two
    output formats.

    :param run: The patched `subprocess.run`.
    :param svg: The SVG document the fake writes for `.svg` targets.
    """

    def write_output(command: list[str], **kwargs: object) -> MagicMock:
        target = Path(command[command.index("-o") + 1])
        if target.suffix == ".svg":
            target.write_text(svg)
        else:
            assert command[command.index("-s") + 1] == str(weasyprint_backend.MERMAID_PRINT_SCALE)
            target.write_bytes(tiny_png())
        # The `-c` config file lives in a temporary directory that `_run_mmdc`
        # deletes before returning, so the fake snapshots it on the mock.
        if "-c" in command:
            run.captured_config = json.loads(Path(command[command.index("-c") + 1]).read_text())
        return MagicMock(returncode=0, stdout=b"", stderr=b"")

    run.side_effect = write_output


pytestmark = pytest.mark.usefixtures("provide_env")


# Backend selection


def test_resolve_pdf_backend_defaults_to_weasyprint() -> None:
    os.environ.pop("PDF_BACKEND", None)
    assert resolve_pdf_backend(None) == "weasyprint"


def test_resolve_pdf_backend_reads_environment() -> None:
    os.environ["PDF_BACKEND"] = "latex"
    assert resolve_pdf_backend(None) == "latex"


def test_resolve_pdf_backend_flag_wins_over_environment() -> None:
    os.environ["PDF_BACKEND"] = "weasyprint"
    assert resolve_pdf_backend("latex") == "latex"


def test_resolve_pdf_backend_rejects_unknown_environment_value() -> None:
    os.environ["PDF_BACKEND"] = "groff"
    with pytest.raises(InvalidBackendError) as exc:
        resolve_pdf_backend(None)
    assert "PDF_BACKEND" in str(exc.value)


# CLI


def test_cli_weasyprint_flag_dispatches_to_weasyprint_renderer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["renderknecht", "--pdf-backend", "weasyprint", "# Hello\n"])
    with patch(
        "renderknecht.cli.weasyprint_backend.render_markdown_weasyprint", return_value=b"%PDF-1.7"
    ) as render_pdf:
        cli_main()
    render_pdf.assert_called_once_with("# Hello\n", pdf_variant=weasyprint_backend.DEFAULT_PDF_VARIANT)


def test_cli_pdf_variant_reaches_the_renderer(monkeypatch: pytest.MonkeyPatch) -> None:
    """The --pdf-variant flag rides into the WeasyPrint render call."""
    monkeypatch.setattr("sys.argv", ["renderknecht", "--pdf-variant", "pdf/a-3b", "# Hello\n"])
    with patch(
        "renderknecht.cli.weasyprint_backend.render_markdown_weasyprint", return_value=b"%PDF-1.7"
    ) as render_pdf:
        cli_main()
    render_pdf.assert_called_once_with("# Hello\n", pdf_variant="pdf/a-3b")


def test_cli_pdf_variant_none_opts_out_of_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """'--pdf-variant none' maps to None, the plain-PDF-1.7 choice."""
    monkeypatch.setattr("sys.argv", ["renderknecht", "--pdf-variant", "none", "# Hello\n"])
    with patch(
        "renderknecht.cli.weasyprint_backend.render_markdown_weasyprint", return_value=b"%PDF-1.7"
    ) as render_pdf:
        cli_main()
    render_pdf.assert_called_once_with("# Hello\n", pdf_variant=None)


def test_cli_pdf_variant_rejects_html_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "sys.argv", ["renderknecht", "--format", "html", "--pdf-variant", "pdf/a-3b", "# Hello\n"]
    )
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 2


def test_cli_pdf_variant_rejects_the_latex_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "sys.argv",
        ["renderknecht", "--pdf-backend", "latex", "--pdf-variant", "pdf/a-3b", "# Hello\n"],
    )
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 2


def test_cli_environment_selects_weasyprint(monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ["PDF_BACKEND"] = "weasyprint"
    monkeypatch.setattr("sys.argv", ["renderknecht", "# Hello\n"])
    with patch(
        "renderknecht.cli.weasyprint_backend.render_markdown_weasyprint", return_value=b"%PDF-1.7"
    ) as render_pdf:
        cli_main()
    render_pdf.assert_called_once_with("# Hello\n", pdf_variant=weasyprint_backend.DEFAULT_PDF_VARIANT)


def test_cli_pdf_backend_flag_rejects_html_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "sys.argv", ["renderknecht", "--format", "html", "--pdf-backend", "weasyprint", "# Hello\n"]
    )
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 2


def test_cli_rejects_unknown_pdf_backend_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["renderknecht", "--pdf-backend", "groff", "# Hello\n"])
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 2


def test_cli_invalid_environment_backend_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    os.environ["PDF_BACKEND"] = "groff"
    monkeypatch.setattr("sys.argv", ["renderknecht", "# Hello\n"])
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 1
    assert "groff" in caplog.text


def test_cli_explains_how_to_enable_missing_latex(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("sys.argv", ["renderknecht", "--pdf-backend", "latex", "# Text"])
    with patch("renderknecht.pdf_backend.which", return_value=None), pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 1
    assert "make build-latex" in caplog.text


def test_cli_missing_weasyprint_dependency_exits_nonzero_with_message(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("sys.argv", ["renderknecht", "--pdf-backend", "weasyprint", "# Hello\n"])
    with (
        pytest.raises(SystemExit) as exc,
        patch(
            "renderknecht.cli.weasyprint_backend.render_markdown_weasyprint",
            side_effect=weasyprint_backend.MissingBackendError("install renderknecht[weasyprint]"),
        ),
    ):
        cli_main()
    assert exc.value.code == 1
    assert capsysbinary.readouterr().out == b""
    assert "renderknecht[weasyprint]" in caplog.text


# Pandoc arguments for the print path


def test_print_arguments_use_the_print_template_and_pygments_markup() -> None:
    args = determine_pandoc_print_arguments({"pandoc-options": []})
    template_idx = args.index("--template")
    assert "pdf-template.html" in args[template_idx + 1]
    assert "--syntax-highlighting=pygments" in args
    assert "eisvogel" not in " ".join(args)


def test_print_arguments_carry_the_renderknecht_creator() -> None:
    """The print template names renderknecht as the PDF creator."""
    args = determine_pandoc_print_arguments({"pandoc-options": []})
    assert f"pdf-creator:{PDF_CREATOR}" in args
    assert args[args.index(f"pdf-creator:{PDF_CREATOR}") - 1] == "--variable"


def test_print_arguments_share_dialect_citeproc_and_csl_with_html_export() -> None:
    from renderknecht.util.pandoc_wrapper import (
        determine_pandoc_html_arguments,
        determine_pandoc_print_arguments,
    )

    print_args = determine_pandoc_print_arguments({"pandoc-options": []})
    html_args = determine_pandoc_html_arguments({"pandoc-options": []})
    dialect = "markdown+citations+grid_tables+implicit_figures+table_captions+tex_math_dollars+task_lists"
    assert dialect in print_args
    assert print_args.index("--citeproc") < print_args.index("--csl")
    assert print_args[print_args.index("--csl") + 1] == html_args[html_args.index("--csl") + 1]


def test_print_arguments_support_toc_and_crossref_options() -> None:
    from renderknecht.util.pandoc_wrapper import determine_pandoc_print_arguments

    args = determine_pandoc_print_arguments({"pandoc-options": ["toc", "crossref"]})
    assert "--toc" in args
    assert "--number-sections" not in args
    assert args[args.index("--filter") + 1] == "pandoc-crossref"


def test_print_arguments_pass_resource_path_from_work_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    from renderknecht.util.pandoc_wrapper import determine_pandoc_print_arguments

    monkeypatch.setenv("WORK_DIR", "/work")
    args = determine_pandoc_print_arguments({"pandoc-options": []})
    assert args[args.index("--resource-path") + 1] == "/work"


# Diagram embedding


def test_embed_diagrams_weasyprint_encodes_mermaid_as_svg_data_url() -> None:
    """A supported diagram leaves as vector SVG, captions and labels intact."""
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc(run)
        markdown = weasyprint_backend.embed_diagrams_weasyprint(
            "```mermaid [A flow.| #fig:flow width=100%]\ngraph TD\n  A-->B\n```"
        )
    assert markdown.startswith("\n![A flow.](data:image/svg+xml;base64,")
    assert "{ #fig:flow width=100% }" in markdown


def test_embed_diagrams_weasyprint_encodes_graphviz_and_plantuml_as_svg_data_urls() -> None:
    with (
        patch(
            "renderknecht.renderers.pandoc.render_graphviz", return_value="<svg>graph</svg>"
        ) as render_graphviz,
        patch(
            "renderknecht.renderers.pandoc.render_plantuml", return_value="<svg>plant</svg>"
        ) as render_plantuml,
    ):
        markdown = weasyprint_backend.embed_diagrams_weasyprint(
            "```graphviz\ndigraph G {}\n```\n\ntext\n\n```plantuml\n@startuml\n@enduml\n```"
        )
    render_graphviz.assert_called_once()
    render_plantuml.assert_called_once()
    svg_data_urls = [line for line in markdown.splitlines() if line.startswith("![")]
    assert all("data:image/svg+xml;base64," in line for line in svg_data_urls)
    assert len(svg_data_urls) == 2


def test_embed_diagrams_weasyprint_covers_every_registered_fence() -> None:
    """The fence regex comes from TOOLS, so every tool needs a print renderer."""
    for tool in pandoc.TOOLS:
        assert tool in weasyprint_backend.PRINT_DIAGRAM_RENDERERS


def test_svg_needs_png_fallback_detects_foreign_object() -> None:
    """The trigger fires on the HTML-label carrier, whatever its case."""
    assert weasyprint_backend.svg_needs_png_fallback("<svg><foreignObject>x</foreignObject></svg>")
    assert weasyprint_backend.svg_needs_png_fallback("<svg><FOREIGNOBJECT>x</FOREIGNOBJECT></svg>")
    assert not weasyprint_backend.svg_needs_png_fallback("<svg><text>x</text></svg>")


def test_render_mermaid_print_sends_the_svg_label_config() -> None:
    """The vector output asks mmdc for SVG with HTML labels off."""
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc(run)
        url = weasyprint_backend.render_mermaid_print("graph TD\n  A-->B\n")
    command = run.call_args[0][0]
    assert command[command.index("-o") + 1].endswith(".svg")
    assert run.captured_config["htmlLabels"] is False
    assert url.startswith("data:image/svg+xml;base64,")


def test_render_mermaid_print_branded_uses_the_brand_palette() -> None:
    """The branded vector output carries the brand palette config."""
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc(run)
        weasyprint_backend.render_mermaid_print("graph TD\n  A-->B\n", brand=True)
    assert run.captured_config["htmlLabels"] is False
    assert run.captured_config["themeVariables"]["primaryTextColor"] == "#242424"


def test_render_mermaid_print_falls_back_to_png_on_foreign_object() -> None:
    """An SVG with HTML labels falls back to the print-resolution PNG."""
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc(run, svg="<svg><foreignObject><p>label</p></foreignObject></svg>")
        url = weasyprint_backend.render_mermaid_print("graph TD\n  A-->B\n")
    assert url.startswith("data:image/png;base64,")
    # The fallback renders the same diagram a second time, as PNG.
    targets = [call[0][0][call[0][0].index("-o") + 1] for call in run.call_args_list]
    assert [Path(target).suffix for target in targets] == [".svg", ".png"]


def test_weasyprint_png_fallback_stays_pdfa_compliant(tmp_path: Path) -> None:
    """The PNG fallback in a PDF/A-3b render carries no interpolation."""
    pytest.importorskip("weasyprint")

    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc(run, svg="<svg><foreignObject><p>label</p></foreignObject></svg>")
        os.environ["PREAMBLE_YAML"] = "/dev/null"
        pdf = weasyprint_backend.render_markdown_weasyprint("```mermaid\ngraph TD\n  A-->B\n```\n")
    text = pdf_decompressed_text(pdf)
    assert "/Interpolate true" not in text
    assert "/Interpolate false" in text


def test_render_mermaid_png_uses_mmdc_pdf_path_settings() -> None:
    """The PNG fallback keeps the settings of the LaTeX path, except the format."""
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc(run)
        weasyprint_backend.render_mermaid_png("graph TD\n  A-->B\n")
    command = run.call_args[0][0]
    assert command[command.index("-o") + 1].endswith(".png")
    assert "-c" not in command, "the print diagram must look like the LaTeX path's diagram"
    assert "-b" not in command


# URL fetch policy


pytest.importorskip("weasyprint", reason="the fetch policy builds on the WeasyPrint fetcher class")


def _fetcher(root: Path) -> Any:  # noqa: ANN401 - the fetcher class comes from the optional dependency
    return weasyprint_backend.make_url_fetcher([root])


def test_url_fetcher_allows_file_inside_root(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"png")
    fetcher = _fetcher(tmp_path)
    response = fetcher.fetch(image.as_uri())  # type: ignore[attr-defined]
    assert response.read() == b"png"


def test_url_fetcher_rejects_file_outside_root(tmp_path: Path) -> None:
    outside = tmp_path.parent / "elsewhere.png"
    outside.write_bytes(b"png")
    fetcher = _fetcher(tmp_path)
    with pytest.raises(ValueError):
        fetcher.fetch(outside.as_uri())  # type: ignore[attr-defined]


def test_url_fetcher_rejects_symlink_escape(tmp_path: Path) -> None:
    secret = tmp_path.parent / "secret.png"
    secret.write_bytes(b"png")
    link = tmp_path / "innocent.png"
    link.symlink_to(secret)
    fetcher = _fetcher(tmp_path)
    with pytest.raises(ValueError):
        fetcher.fetch(link.as_uri())  # type: ignore[attr-defined]


def test_url_fetcher_rejects_remote_url(tmp_path: Path) -> None:
    fetcher = _fetcher(tmp_path)
    for url in ("https://example.com/image.png", "http://example.com/image.png", "ftp://example.com/f"):
        with pytest.raises(ValueError):
            fetcher.fetch(url)  # type: ignore[attr-defined]


def test_url_fetcher_allows_data_url(tmp_path: Path) -> None:
    fetcher = _fetcher(tmp_path)
    payload = base64.b64encode(b"png").decode()
    response = fetcher.fetch(f"data:image/png;base64,{payload}")  # type: ignore[attr-defined]
    assert response.read() == b"png"


# The fetcher must check the same path it opens. url2pathname percent-decodes
# once; a second decode would turn a literal `%` in a filename into an escape
# and validate a different file than the fetch opens.


def test_url_fetcher_opens_the_file_it_checked_for_literal_percent_names(tmp_path: Path) -> None:
    """A filename with a literal `%` fetches that exact file."""
    (tmp_path / "100%.png").write_bytes(b"literal-percent")
    (tmp_path / "a%2Fb.png").write_bytes(b"encoded-slash-name")
    fetcher = _fetcher(tmp_path)
    assert fetcher.fetch((tmp_path / "100%.png").as_uri()).read() == b"literal-percent"  # type: ignore[attr-defined]
    assert fetcher.fetch((tmp_path / "a%2Fb.png").as_uri()).read() == b"encoded-slash-name"  # type: ignore[attr-defined]


def test_url_fetcher_opens_the_file_it_checked_for_encoded_names(tmp_path: Path) -> None:
    """A percent-encoded URL decodes to one file, fetched with its bytes."""
    (tmp_path / "a b.png").write_bytes(b"spaced")
    fetcher = _fetcher(tmp_path)
    assert fetcher.fetch((tmp_path / "a b.png").as_uri()).read() == b"spaced"  # type: ignore[attr-defined]


def test_url_fetcher_distinguishes_same_directory_names(tmp_path: Path) -> None:
    """Names that collapse under a second decode are distinct files."""
    (tmp_path / "50%.png").write_bytes(b"real")
    (tmp_path / "50%25.png").write_bytes(b"other")
    fetcher = _fetcher(tmp_path)
    assert fetcher.fetch((tmp_path / "50%.png").as_uri()).read() == b"real"  # type: ignore[attr-defined]
    assert fetcher.fetch((tmp_path / "50%25.png").as_uri()).read() == b"other"  # type: ignore[attr-defined]


def test_url_fetcher_follows_a_symlink_that_stays_inside(tmp_path: Path) -> None:
    """A symlink inside the root resolves to its target and opens it."""
    (tmp_path / "real.png").write_bytes(b"through-link")
    (tmp_path / "link.png").symlink_to(tmp_path / "real.png")
    fetcher = _fetcher(tmp_path)
    assert fetcher.fetch((tmp_path / "link.png").as_uri()).read() == b"through-link"  # type: ignore[attr-defined]


def test_url_fetcher_opens_the_exact_name_behind_percent_escapes(tmp_path: Path) -> None:
    """An escape-looking name is one filename, never a path of its own.

    A file literally named ``..%2Fsecret.png`` sits inside the root as one
    component. The fetcher must open that file and not decode the `%2F`
    again, which would walk out of the root to a file with the same stem.
    """
    outside = tmp_path.parent / "secret.png"
    outside.write_bytes(b"outside")
    literal = tmp_path / "..%2Fsecret.png"
    literal.write_bytes(b"inside-literal")
    fetcher = _fetcher(tmp_path)
    assert fetcher.fetch(literal.as_uri()).read() == b"inside-literal"  # type: ignore[attr-defined]


# Full render


def test_render_markdown_weasyprint_renders_pdf_through_the_print_template(tmp_path: Path) -> None:
    """Pandoc output flows through the marker replacement into WeasyPrint."""
    pytest.importorskip("weasyprint")

    class FakePandoc:
        returncode = 0

        def communicate(self, input: bytes) -> tuple[bytes, bytes]:  # noqa: A002
            return (
                "<html><head><title>T</title><style>/*PRINT-CSS*/</style></head>"
                '<body><h1 id="one">One</h1><p>e⁻</p></body></html>'.encode(),
                b"",
            )

    os.environ["PREAMBLE_YAML"] = "/dev/null"
    with (
        patch("renderknecht.renderers.pandoc.subprocess.Popen", return_value=FakePandoc()),
        patch("renderknecht.renderers.pandoc.subprocess.run"),
    ):
        pdf = weasyprint_backend.render_markdown_weasyprint("---\ntitle: T\n---\n# One\n")
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000


def test_weasyprint_pdf_carries_document_metadata() -> None:
    """Front-matter fields reach the PDF info dictionary like on LaTeX."""
    pytest.importorskip("weasyprint")

    markdown = (
        "---\n"
        'title: "Metadata Test"\n'
        'author: ["Alice Example"]\n'
        'subject: "A Test Subject"\n'
        'keywords: ["alpha", "beta"]\n'
        'date: "2025-01-15"\n'
        "lang: de-DE\n"
        "---\n"
        "# Hello\n"
    )
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown)
    # WeasyPrint packs the info dictionary into a compressed object stream.
    text = pdf_decompressed_text(pdf)
    # WeasyPrint escapes literal parentheses in the values.
    assert "/Title (Metadata Test)" in text
    assert "/Author (Alice Example)" in text
    assert "/Subject (A Test Subject)" in text
    assert "/Keywords (alpha, beta)" in text
    # The Creator names renderknecht; WeasyPrint keeps its own Producer.
    assert "/Creator (renderknecht" in text
    assert "/Producer (WeasyPrint" in text
    # The document date becomes the creation date, from <meta name="dcterms.created">.
    assert "/CreationDate (D:20250115)" in text
    assert "/Lang (de-DE)" in text


def test_weasyprint_default_variant_is_pdfa_3b() -> None:
    """Renders without an explicit choice carry the PDF/A-3b marks."""
    pytest.importorskip("weasyprint")

    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint("# One\n")
    text = pdf_decompressed_text(pdf)
    assert 'pdfaid:part="3"' in text
    assert 'pdfaid:conformance="B"' in text
    assert "/OutputIntents" in text


def test_weasyprint_none_variant_produces_plain_pdf() -> None:
    """pdf_variant=None opts out of the archiving profile."""
    pytest.importorskip("weasyprint")

    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint("# One\n", pdf_variant=None)
    text = pdf_decompressed_text(pdf)
    assert "pdfaid" not in text
    assert "/OutputIntents" not in text


def test_weasyprint_pdfa_raster_images_do_not_interpolate(tmp_path: Path) -> None:
    """PDF/A forbids /Interpolate true on image XObjects (veraPDF 6.2.8-3).

    WeasyPrint writes `true` under its default `image-rendering: auto`,
    so the variant render switches every raster to the non-interpolated
    mode. The fixtures are an ordinary Markdown image and a raw HTML div
    with the PNG as a CSS background: a background paints with the owning
    element's image-rendering, which does not inherit, so the rule must
    ride on every element.
    """
    pytest.importorskip("weasyprint")

    (tmp_path / "raster.png").write_bytes(tiny_png())
    markdown = (
        '<div style="background-image: url(raster.png); width: 120px; height: 80px;"></div>\n\n'
        "![](raster.png)\n"
    )
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown, base_dir=tmp_path)
    text = pdf_decompressed_text(pdf)
    assert "/Interpolate true" not in text
    assert "/Interpolate false" in text


def test_weasyprint_plain_pdf_keeps_default_interpolation(tmp_path: Path) -> None:
    """Without a variant, images keep WeasyPrint's interpolated mode."""
    pytest.importorskip("weasyprint")

    (tmp_path / "raster.png").write_bytes(tiny_png())
    markdown = (
        '<div style="background-image: url(raster.png); width: 120px; height: 80px; '
        'image-rendering: auto !important;"></div>\n\n'
        "![](raster.png)\n"
    )
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown, base_dir=tmp_path, pdf_variant=None)
    text = pdf_decompressed_text(pdf)
    assert "/Interpolate true" in text
    assert "/Interpolate false" not in text


def test_weasyprint_pdfa_inline_css_cannot_reenable_interpolation(tmp_path: Path) -> None:
    """Inline document CSS must not defeat the PDF/A interpolation rule.

    The stylesheet rule rides at author origin, so the document's own CSS
    wins the cascade over it. The renderer therefore pins the flag on
    every image XObject in the finisher, which WeasyPrint calls with the
    finished object tree before it writes the file bytes. This test
    exercises that through the same input that the plain-PDF test keeps
    interpolated.
    """
    pytest.importorskip("weasyprint")

    (tmp_path / "raster.png").write_bytes(tiny_png())
    markdown = (
        '<div style="background-image: url(raster.png); width: 120px; height: 80px; '
        'image-rendering: auto !important;"></div>\n\n'
        "![](raster.png)\n"
    )
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown, base_dir=tmp_path)
    text = pdf_decompressed_text(pdf)
    assert "/Interpolate true" not in text
    assert "/Interpolate false" in text


def test_weasyprint_pdf_variant_rejects_unknown_profile() -> None:
    """An unsupported variant stops with a clear message, before any render."""
    with pytest.raises(ValueError, match="Unsupported PDF variant"):
        weasyprint_backend.render_markdown_weasyprint("# One\n", pdf_variant="pdf/x-4")


def test_weasyprint_metadata_strips_inline_markup() -> None:
    """Formatted subject and keywords reach the PDF info as plain text.

    Pandoc parses metadata values as Markdown; without the plain-text
    filter, inline markup leaked HTML tags into the metadata tag of the
    print template and from there into the PDF info dictionary.
    """
    pytest.importorskip("weasyprint")

    markdown = '---\ntitle: T\nsubject: "A *test*"\nkeywords: ["k1 *k2*", "plain"]\n---\n# One\n'
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown)
    text = pdf_decompressed_text(pdf)
    assert "/Subject (A test)" in text
    assert "/Keywords (k1 k2, plain)" in text
    assert "<em>" not in text


def _pdf_meta_template_html(markdown: str) -> str:
    """Run pandoc with the print template and the metadata filter.

    The helper drives the real filter and template, like a print render
    does, but stops after pandoc so a test can assert on the metadata
    tags directly.

    :param markdown: The document source.
    :returns: The HTML output of pandoc.
    """
    args = determine_pandoc_print_arguments({})
    process = subprocess.run(  # noqa: S603
        args, input=markdown.encode(), capture_output=True
    )
    assert process.returncode == 0, process.stderr.decode()
    return process.stdout.decode()


@pytest.mark.parametrize(
    ("front_matter", "expected"),
    [
        # A scalar keyword is inline content: one keyword, once.
        ("keywords: machine learning", '<meta name="keywords" content="machine learning" />'),
        # Each list item is stringified on its own; markup is stripped.
        (
            'keywords: ["k *m* l", plain]',
            '<meta name="keywords" content="k m l, plain" />',
        ),
        # A boolean keyword passes through untouched, without a crash.
        ("keywords: true", '<meta name="keywords" content="true" />'),
    ],
)
def test_pdf_meta_filter_handles_keyword_shapes(front_matter: str, expected: str) -> None:
    """Scalar, list, and boolean keywords all reach the template sanely."""
    markdown = f"---\ntitle: T\n{front_matter}\n---\n# One\n"
    assert expected in _pdf_meta_template_html(markdown)


def test_normalize_date_meta_converts_dotted_dates() -> None:
    """The dotted German format normalizes to ISO; everything else passes."""
    assert normalize_date_meta("13.12.2026") == "2026-12-13"
    assert normalize_date_meta("3.1.2026") == "2026-01-03"
    # A impossible calendar date stays unparsed, like before the helper.
    assert normalize_date_meta("31.02.2026") is None
    # ISO dates and other formats need no override; pandoc derives the
    # field itself for the formats it knows.
    assert normalize_date_meta("2026-12-13") is None
    assert normalize_date_meta("December 13, 2026") is None
    assert normalize_date_meta(42) is None
    assert normalize_date_meta(None) is None


def test_print_arguments_normalize_dotted_dates() -> None:
    """The builder overrides date-meta only for the dotted format."""
    args = determine_pandoc_print_arguments({"date": "13.12.2026"})
    meta_idx = args.index("date-meta:2026-12-13")
    assert args[meta_idx - 1] == "--metadata"
    # An ISO date needs no override; pandoc derives the field itself.
    args = determine_pandoc_print_arguments({"date": "2026-12-13"})
    assert not any(arg.startswith("date-meta:") for arg in args)


def test_weasyprint_dotted_date_yields_the_creation_date() -> None:
    """A dotted date reaches the PDF creation date, display unchanged."""
    pytest.importorskip("weasyprint")

    markdown = '---\ntitle: T\ndate: "13.12.2026"\n---\n# One\n'
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown)
    text = pdf_decompressed_text(pdf)
    assert "/CreationDate (D:20261213)" in text


def test_pandoc_keeps_the_displayed_dotted_date() -> None:
    """The date-meta override leaves the document's own date alone."""
    markdown = '---\ntitle: T\ndate: "13.12.2026"\n---\n# One\n'
    args = determine_pandoc_print_arguments({"date": "13.12.2026"})
    process = subprocess.run(  # noqa: S603
        args, input=markdown.encode(), capture_output=True
    )
    assert process.returncode == 0, process.stderr.decode()
    html = process.stdout.decode()
    assert '<p class="date">13.12.2026</p>' in html
    assert '<meta name="dcterms.created" content="2026-12-13" />' in html


def test_weasyprint_pdf_variant_produces_pdfa_3b() -> None:
    """The pdf/a-3b variant adds the archiving marks to the render."""
    pytest.importorskip("weasyprint")

    markdown = '---\ntitle: Metadata Test\nauthor: ["Alice Example"]\n---\n# Hello\n'
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown, pdf_variant="pdf/a-3b")
    text = pdf_decompressed_text(pdf)
    # The XMP packet names the conformance level.
    assert 'pdfaid:part="3"' in text
    assert 'pdfaid:conformance="B"' in text
    # PDF/A needs an output intent (WeasyPrint embeds sRGB) and the
    # GTS_PDFA1 identification in the catalog.
    assert "/OutputIntents" in text
    assert "GTS_PDFA1" in text
    # The document metadata from the previous section survives the variant.
    assert "/Title (Metadata Test)" in text
    assert "/Author (Alice Example)" in text


def test_render_markdown_weasyprint_reports_missing_dependency() -> None:
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    with (
        patch("importlib.import_module", side_effect=ImportError("no module")),
        pytest.raises(weasyprint_backend.MissingBackendError) as exc,
    ):
        weasyprint_backend.render_markdown_weasyprint("# One\n")
    assert "renderknecht[weasyprint]" in str(exc.value)


def test_pandoc_failure_propagates_from_weasyprint_render() -> None:
    class FailingPandoc:
        returncode = 1

        def communicate(self, input: bytes) -> tuple[bytes, bytes]:  # noqa: A002
            return b"", b"pandoc broke"

    os.environ["PREAMBLE_YAML"] = "/dev/null"
    with (
        patch("renderknecht.renderers.pandoc.subprocess.Popen", return_value=FailingPandoc()),
        pytest.raises(subprocess.CalledProcessError),
    ):
        weasyprint_backend.render_markdown_weasyprint("# One\n")


def test_mermaid_args_can_override_the_print_scale() -> None:
    """MERMAID_ARGS rides after the fixed flags, so the last -s value wins."""
    os.environ["MERMAID_ARGS"] = "-s 3"
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc(run)
        weasyprint_backend.render_mermaid_png("graph TD\n  A-->B\n")
    command = run.call_args[0][0]
    assert command[-2:] == ["-s", "3"]


# Web metadata allowlist


def test_web_metadata_allowlist_keeps_only_supported_keys() -> None:
    """The web policy passes only the keys the print path supports."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown = (
        "---\ntitle: T\nlang: de\nbibliography: /etc/passwd\ncsl: /etc/passwd\n"
        "header-includes: '\\usepackage{evil}'\ntheme: dark\npandoc-options: [toc]\n---\n# One\n"
    )
    _, metadata = prepare_markdown_html(markdown, allowed_metadata_keys=weasyprint_backend.WEB_METADATA_KEYS)
    assert metadata["title"] == "T"
    assert metadata["lang"] == "de"
    assert metadata["pandoc-options"] == ["toc"]
    assert "bibliography" not in metadata
    assert "csl" not in metadata
    assert "header-includes" not in metadata
    assert "theme" not in metadata


def test_web_metadata_allowlist_applies_to_the_preamble_too() -> None:
    """A preamble key outside the allowlist never reaches the web render."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    _, metadata = prepare_markdown_html(
        "---\ntitle: T\ntheme: dark\n---\n", allowed_metadata_keys=weasyprint_backend.WEB_METADATA_KEYS
    )
    assert metadata == {"title": "T"}


# HedgeDoc upload URL mapping


def test_embed_upload_images_rewrites_the_hedgedoc_url_forms(tmp_path: Path) -> None:
    """Absolute and host-relative upload URLs both land in the mount."""
    (tmp_path / "smoke.png").write_bytes(b"png")
    markdown = "![a](http://app:3000/uploads/smoke.png) and ![b](/uploads/smoke.png)\n"
    mapped = weasyprint_backend.embed_upload_images(markdown, tmp_path)
    assert str(tmp_path / "smoke.png") in mapped
    assert "/uploads/" not in mapped


def test_embed_upload_images_leaves_a_traversal_escape_untouched(tmp_path: Path) -> None:
    """A URL that escapes the root stays a URL, so the fetcher blocks it."""
    markdown = "![a](/uploads/../../etc/passwd)\n"
    mapped = weasyprint_backend.embed_upload_images(markdown, tmp_path)
    assert mapped == markdown


def test_embed_upload_images_leaves_a_symlink_escape_untouched(tmp_path: Path) -> None:
    """A symlink inside the root that points out of it does not get mapped."""
    secret = tmp_path.parent / "secret.png"
    secret.write_bytes(b"png")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "innocent.png").symlink_to(secret)
    markdown = "![a](/uploads/innocent.png)\n"
    mapped = weasyprint_backend.embed_upload_images(markdown, uploads)
    assert mapped == markdown


def test_embed_upload_images_maps_symlinks_that_stay_inside(tmp_path: Path) -> None:
    """A symlink to a sibling inside the root is a valid upload reference."""
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "real.png").write_bytes(b"png")
    (uploads / "link.png").symlink_to(uploads / "real.png")
    mapped = weasyprint_backend.embed_upload_images("![a](/uploads/link.png)\n", uploads)
    assert mapped == f"![a]({(uploads / 'real.png').resolve()})\n"


def test_embed_upload_images_decodes_percent_escapes(tmp_path: Path) -> None:
    """HedgeDoc percent-encodes some upload names; the path must unquote."""
    (tmp_path / "a b.png").write_bytes(b"png")
    mapped = weasyprint_backend.embed_upload_images("![a](/uploads/a%20b.png)\n", tmp_path)
    assert str(tmp_path / "a b.png") in mapped


def test_embed_upload_images_leaves_other_urls_alone(tmp_path: Path) -> None:
    """URLs that are not uploads keep their form."""
    markdown = "![a](https://example.com/images/x.png) ![b](local.png)\n"
    assert weasyprint_backend.embed_upload_images(markdown, tmp_path) == markdown


# Diagram tool policy of the web render


def test_web_route_runs_no_diagram_tool() -> None:
    """The web diagram allowlist is empty until each tool can be isolated.

    GraphViz reads files that the diagram names, and a text guard for its
    file-loading attributes cannot enforce the policy, because valid DOT can
    spell one attribute many ways.
    """
    assert frozenset() == weasyprint_backend.WEB_DIAGRAM_TOOLS


def test_web_render_skips_every_diagram_tool() -> None:
    """Every diagram block becomes a visible note on the web route."""
    markdown = (
        "```graphviz\ndigraph G { a -> b }\n```\n\ntext\n\n"
        "```mermaid\ngraph TD\n  A-->B\n```\n\ntext\n\n```plantuml\n@startuml\n@enduml\n```"
    )
    with (
        patch("renderknecht.renderers.pandoc.subprocess.run") as run,
        patch("renderknecht.renderers.pandoc.render_graphviz") as render_graphviz,
        patch("renderknecht.renderers.pandoc.render_plantuml") as render_plantuml,
    ):
        result = weasyprint_backend.embed_diagrams_weasyprint(
            markdown, allowed_tools=weasyprint_backend.WEB_DIAGRAM_TOOLS
        )
    run.assert_not_called(), "no diagram subprocess may start on the web route"
    render_graphviz.assert_not_called()
    render_plantuml.assert_not_called()
    for tool in ("graphviz", "mermaid", "plantuml"):
        assert f"Unsupported diagram: `{tool}`" in result
    assert "graph TD" not in result
    assert "digraph" not in result


def test_cli_render_runs_every_diagram_tool() -> None:
    """Without the web policy, a Mermaid block still renders."""
    markdown = "```mermaid\ngraph TD\n  A-->B\n```"
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc(run)
        result = weasyprint_backend.embed_diagrams_weasyprint(markdown)
    assert result.startswith("\n!["), "the CLI render embeds the diagram"
    assert "Unsupported diagram" not in result


# Real renders of the web policy paths (no mocks of the rendering path)


def test_render_with_web_policy_embeds_a_hedgedoc_upload(tmp_path: Path) -> None:
    """The upload URL forms of HedgeDoc end up as embedded images in the PDF."""
    pytest.importorskip("weasyprint")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "smoke.png").write_bytes(tiny_png())
    markdown = (
        "---\ntitle: T\n---\n# Pad\n\n"
        "![absolute](http://app:3000/uploads/smoke.png)\n\n"
        "![relative](/uploads/smoke.png)\n"
    )
    pdf = weasyprint_backend.render_markdown_weasyprint(
        markdown,
        allowed_roots=[uploads],
        base_dir=tmp_path,
        upload_root=uploads,
        metadata_keys=weasyprint_backend.WEB_METADATA_KEYS,
    )
    assert pdf.startswith(b"%PDF")
    # One image XObject per picture; two references to the same file may
    # deduplicate, so at least one must be there.
    assert pdf.count(b"/Subtype /Image") >= 1


def test_render_with_web_policy_blocks_an_out_of_root_upload(tmp_path: Path) -> None:
    """An upload reference that escapes the mount prints without the image."""
    pytest.importorskip("weasyprint")
    secret = tmp_path / "secret.png"
    secret.write_bytes(tiny_png())
    markdown = "# Pad\n\n![escape](/uploads/../secret.png)\n"
    pdf = weasyprint_backend.render_markdown_weasyprint(
        markdown,
        allowed_roots=[tmp_path / "uploads"],
        base_dir=tmp_path,
        upload_root=tmp_path / "uploads",
        metadata_keys=weasyprint_backend.WEB_METADATA_KEYS,
    )
    assert pdf.startswith(b"%PDF")
    assert b"/Subtype /Image" not in pdf


def test_render_prints_distinct_colors_for_keywords_and_strings(tmp_path: Path) -> None:
    """The print path colors pandoc's token classes with two different colors."""
    pytest.importorskip("weasyprint")
    code = '```python\ndef f(x):\n    return "pos"  # note\n```\n'
    pdf = weasyprint_backend.render_markdown_weasyprint(code, base_dir=tmp_path)
    colors = pdf_fill_colors(pdf)
    # #cf222e is the keyword group of syntax-light.css, #0a3069 the string group.
    assert css_color((0xCF, 0x22, 0x2E)) + b" rg" in colors
    assert css_color((0x0A, 0x30, 0x69)) + b" rg" in colors


def test_pandoc_print_emits_the_pygment_token_classes() -> None:
    """A real pandoc run marks up code with kw, cf and st spans."""
    if os.environ.get("PREAMBLE_YAML") != "/dev/null":
        os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown, metadata = prepare_markdown_html('```python\ndef f(x):\n    return "pos"\n```\n')
    command = determine_pandoc_print_arguments(metadata)
    process = subprocess.run(command, input=markdown.encode(), capture_output=True)  # noqa: S603
    assert process.returncode == 0, process.stderr.decode()
    html_document = process.stdout.decode()
    assert '<span class="kw">' in html_document
    assert '<span class="cf">' in html_document
    assert '<span class="st">' in html_document
    assert "code span.kw" in html_document, "the template must carry pandoc's highlighting CSS"


def test_pandoc_print_arguments_for_the_web_route_keep_raw_content_inert() -> None:
    """Raw HTML stays inert on the web path, with real pandoc output.

    Dropping `-raw_html` alone is not enough: pandoc's Markdown reader also
    enables `raw_attribute` and `raw_tex`, which let a document mark its own
    text as raw HTML or raw TeX. The web dialect disables all three, so the
    marked text prints as literal text instead of becoming markup.
    """
    markdown = (
        '<div onclick="steal()">inline</div>\n\n'
        "```{=html}\n<img src=x onerror=steal()>\n```\n\n"
        "`<script>alert(1)</script>`{=html}\n\n"
        '<span style="background:url(file:///etc/hostname)">sp</span>\n\n'
        "\\textbackslash{} raw tex\n"
    )
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown, metadata = prepare_markdown_html(markdown)
    command = determine_pandoc_print_arguments(metadata, raw_html=False)
    dialect = command[command.index("-f") + 1]
    for extension in ("-raw_html", "-raw_attribute", "-raw_tex", "-native_divs", "-native_spans"):
        assert extension in dialect
    process = subprocess.run(command, input=markdown.encode(), capture_output=True)  # noqa: S603
    assert process.returncode == 0, process.stderr.decode()
    html_document = process.stdout.decode()
    body = html_document.split("<body", 1)[1]
    # Nothing of the pad becomes live markup: every tag arrives escaped in
    # text, with no element or attribute of its own.
    assert "<div" not in body
    assert "<span" not in body
    assert "<script>alert(1)</script>" not in body
    assert "<img" not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "&lt;img src=x onerror=steal()&gt;" in body
    assert "&lt;div onclick=" in body
    assert "&lt;span" in body
    assert "textbackslash" in body, "raw TeX prints as text, not as a command"


def test_pandoc_html_arguments_keep_the_default_raw_behavior() -> None:
    """The HTML export keeps raw attribute blocks working, as before."""
    markdown = "```{=html}\n<b>bold</b>\n```\n"
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown, metadata = prepare_markdown_html(markdown)
    command = determine_pandoc_html_arguments(metadata)
    process = subprocess.run(command, input=markdown.encode(), capture_output=True)  # noqa: S603
    assert process.returncode == 0, process.stderr.decode()
    assert "<b>bold</b>" in process.stdout.decode()


# Real renders through the pinned Mermaid CLI (skipped without mmdc).


def _requires_mmdc() -> None:
    """Skip the test when the Mermaid CLI is not on PATH."""
    if shutil.which("mmdc") is None:
        pytest.skip("mmdc is not on PATH")


def _bt_text_blocks(pdf: bytes) -> int:
    """Count the text-showing blocks of the decompressed content streams.

    :param pdf: The PDF file content.
    :returns: The number of `BT` operators, one per text run.
    """
    import zlib  # noqa: PLC0415

    blocks = 0
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            content = zlib.decompress(match.group(1))
        except zlib.error:
            continue
        blocks += content.count(b"BT")
    return blocks


def test_real_mmdc_flowchart_prints_as_vector(tmp_path: Path) -> None:
    """A flowchart prints with visible labels and vector geometry."""
    _requires_mmdc()
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown = "```mermaid\nflowchart LR\n  A[Start] --> B{Check}\n  B -->|yes| C[OK]\n```\n"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown)
    text = pdf_decompressed_text(pdf)
    # The diagram is vector: no raster XObject, no interpolation entry.
    assert "/Subtype /Image" not in text
    assert "/Interpolate" not in text
    # The labels are drawn as text, next to the shapes.
    assert _bt_text_blocks(pdf) > 0
    # PDF/A-3b stays intact.
    assert 'pdfaid:part="3"' in text


def test_real_mmdc_sequence_and_unicode_labels_print(tmp_path: Path) -> None:
    """Sequence diagrams and multiline Unicode labels keep their text."""
    _requires_mmdc()
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown = (
        "```mermaid\n"
        "sequenceDiagram\n"
        "  participant A as Alice\n"
        "  participant B as Bob\n"
        "  A->>B: Hello Bob\n"
        "  B-->>A: Hi Alice\n"
        "```\n\n"
        "```mermaid\n"
        "flowchart LR\n"
        "  A[Über Größe] --> B[München &<br/>Umlaute ✓]\n"
        "```\n"
    )
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown)
    text = pdf_decompressed_text(pdf)
    assert "/Subtype /Image" not in text
    # Both diagrams drew text: the sequence arrows' labels and the umlauts.
    assert _bt_text_blocks(pdf) > 4


def test_real_mmdc_branded_print_keeps_the_palette(tmp_path: Path) -> None:
    """A branded diagram prints in vector with the print palette colors."""
    _requires_mmdc()
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown = "---\nmermaid-brand: true\n---\n\n```mermaid\nflowchart LR\n  A[Start] --> B[OK]\n```\n"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown)
    text = pdf_decompressed_text(pdf)
    assert "/Subtype /Image" not in text
    # The brand tint #fffaf8 fills the node shapes. WeasyPrint writes an
    # exact 1.0 component as `1`, not as `1.000000`.
    from tests.pdf_helpers import pdf_fill_colors  # noqa: PLC0415

    fills = pdf_fill_colors(pdf)
    assert b"1 0.980392 0.972549 rg" in fills or css_color((255, 250, 248)) in fills


def test_real_mmdc_mixed_document_keeps_pdfa(tmp_path: Path) -> None:
    """Vector diagram and raster image in one PDF/A-3b document."""
    _requires_mmdc()
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    (tmp_path / "photo.png").write_bytes(tiny_png())
    markdown = "```mermaid\nflowchart LR\n  A[Start] --> B[OK]\n```\n\n![A raster image](photo.png)\n"
    pdf = weasyprint_backend.render_markdown_weasyprint(markdown, base_dir=tmp_path)
    text = pdf_decompressed_text(pdf)
    # The raster is embedded once, without interpolation.
    assert "/Subtype /Image" in text
    assert "/Interpolate true" not in text
    assert "/Interpolate false" in text
    # The diagram labels still print as text.
    assert _bt_text_blocks(pdf) > 0
    assert 'pdfaid:part="3"' in text


# The PDF smoke checks of the image build (docker/pdf_checks.py).


def _load_pdf_checks() -> ModuleType:
    """Load the smoke-check script of the image build as a module."""
    import importlib.util  # noqa: PLC0415

    spec = importlib.util.spec_from_file_location(
        "pdf_checks", Path(__file__).resolve().parent.parent / "docker" / "pdf_checks.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_pdf(
    cmap_entries: dict[str, str],
    content: str,
    *,
    form_content: str | None = None,
) -> bytes:
    """Build a minimal PDF with one font, one page, and one form XObject.

    The PDF mirrors the forms WeasyPrint writes: a Type0 font with a
    two-byte codespace and a bfchar CMap, a page whose resources name the
    font, and an optional form XObject that the page draws with `Do`.

    :param cmap_entries: Glyph code (hex) to Unicode string (hex, UTF-16BE).
    :param content: The page content stream source.
    :param form_content: The form XObject's content stream source, or None
        to leave the form out.
    :returns: PDF bytes that the smoke checks can parse.
    """
    entries = "\n".join(f"<{src}> <{dst}>" for src, dst in cmap_entries.items())
    cmap = f"begincmap\n1 begincodespacerange\n<0000> <ffff>\nendcodespacerange\n{len(cmap_entries)} beginbfchar\n{entries}\nendbfchar\nendcmap"
    # Object numbers: 1 font, 2 CMap, 3 form (when present), then page and
    # content follow.
    form_number = 3 if form_content is not None else 0
    page_number = 4 if form_content is not None else 3
    content_number = page_number + 1
    parts = [
        b"%PDF-1.7",
        b"1 0 obj\n<< /Type /Font /ToUnicode 2 0 R >>\nendobj",
        b"2 0 obj\n<< /Length %d >>\nstream\n%s\nendstream\nendobj" % (len(cmap), cmap.encode()),
    ]
    if form_content is not None:
        parts.append(
            b"3 0 obj\n<< /Type /XObject /Subtype /Form /Resources"
            b" << /Font << /F1 1 0 R >> >> /Length %d >>\nstream\n%s\nendstream\nendobj"
            % (len(form_content), form_content.encode())
        )
        drawn = b" /F2 Do"
    else:
        drawn = b""
    xobject_section = b"/XObject << /F2 %d 0 R >> " % form_number if form_content is not None else b""
    parts.append(
        b"%d 0 obj\n<< /Type /Page /Resources << /Font << /F1 1 0 R >> %s>>"
        b" /Contents %d 0 R >>\nendobj" % (page_number, xobject_section, content_number)
    )
    full_content = content.encode() + drawn
    parts.append(
        b"%d 0 obj\n<< /Length %d >>\nstream\n%s\nendstream\nendobj"
        % (content_number, len(full_content), full_content)
    )
    return b"\n".join(parts) + b"\n"


def test_extract_text_reads_labels_in_drawn_order() -> None:
    """The extractor returns the shown text, in the shown order."""
    checks = _load_pdf_checks()
    pdf = _fake_pdf(
        {"0039": "0056", "0028": "0045", "0026": "0043"},
        "BT /F1 12 Tf [<0039><0028>] TJ <0026> Tj ET\n",
    )
    assert checks.extract_text(pdf) == "VEC"


def test_extract_text_follows_form_xobjects() -> None:
    """Text inside a form XObject comes out where the page draws it."""
    checks = _load_pdf_checks()
    pdf = _fake_pdf(
        {"0039": "0056"},
        "BT /F1 12 Tf <0039> Tj ET ",
        form_content="BT /F1 12 Tf <0039> Tj ET\n",
    )
    assert checks.extract_text(pdf) == "VV"


def test_extract_text_tracks_the_active_font() -> None:
    """Two fonts may map one code differently; the extractor keeps them apart.

    The page names a second font of its own in its resources, so the two
    glyph codes decode through two CMaps.
    """
    checks = _load_pdf_checks()
    cmap = (
        "begincmap\n1 begincodespacerange\n<0000> <ffff>\nendcodespacerange\n"
        "1 beginbfchar\n<0039> <0056>\nendbfchar\nendcmap"
    )
    # A second font whose code 0x39 maps to Z instead of V.
    cmap_z = (
        "begincmap\n1 begincodespacerange\n<0000> <ffff>\nendcodespacerange\n"
        "1 beginbfchar\n<0039> <005a>\nendbfchar\nendcmap"
    )
    content = b"BT /F1 12 Tf <0039> Tj /F2 12 Tf <0039> Tj ET"
    pdf = b"\n".join(
        [
            b"%PDF-1.7",
            b"1 0 obj\n<< /Type /Font /ToUnicode 2 0 R >>\nendobj",
            b"2 0 obj\n<< /Length %d >>\nstream\n%s\nendstream\nendobj" % (len(cmap), cmap.encode()),
            b"3 0 obj\n<< /Type /Font /ToUnicode 4 0 R >>\nendobj",
            b"4 0 obj\n<< /Length %d >>\nstream\n%s\nendstream\nendobj" % (len(cmap_z), cmap_z.encode()),
            b"5 0 obj\n<< /Type /Page /Resources << /Font << /F1 1 0 R /F2 3 0 R >> >>"
            b" /Contents 6 0 R >>\nendobj",
            b"6 0 obj\n<< /Length %d >>\nstream\n%s\nendstream\nendobj" % (len(content), content),
        ]
    )
    assert checks.extract_text(pdf) == "VZ"


def test_extract_text_tolerates_malformed_cmap_entries() -> None:
    """A broken CMap destination contributes nothing and keeps the order."""
    checks = _load_pdf_checks()
    pdf = _fake_pdf(
        {"0039": "0056", "0028": "zznothex"},
        "BT /F1 12 Tf [<0028><0039>] TJ ET\n",
    )
    assert checks.extract_text(pdf) == "V"
