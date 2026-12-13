import base64
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from renderknecht.cli import InvalidBackendError, resolve_pdf_backend
from renderknecht.cli import main as cli_main
from renderknecht.renderers import pandoc
from renderknecht.renderers import weasyprint as weasyprint_backend
from renderknecht.renderers.html import prepare_markdown_html
from renderknecht.util.pandoc_wrapper import determine_pandoc_print_arguments
from tests.pdf_helpers import css_color, pdf_fill_colors, tiny_png


@pytest.fixture()
def provide_env() -> Iterator[None]:
    orig_env = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(orig_env)


def _fake_mmdc_png(run: MagicMock) -> None:
    """Act like mmdc and write a PNG to the path after `-o`.

    :param run: The patched `subprocess.run`.
    """

    def write_png(command: list[str], **kwargs: object) -> MagicMock:
        assert command[command.index("-s") + 1] == str(weasyprint_backend.MERMAID_PRINT_SCALE)
        Path(command[command.index("-o") + 1]).write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return MagicMock(returncode=0, stdout=b"", stderr=b"")

    run.side_effect = write_png


pytestmark = pytest.mark.usefixtures("provide_env")


# Backend selection


def test_resolve_pdf_backend_defaults_to_latex() -> None:
    os.environ.pop("PDF_BACKEND", None)
    assert resolve_pdf_backend(None) == "latex"


def test_resolve_pdf_backend_reads_environment() -> None:
    os.environ["PDF_BACKEND"] = "weasyprint"
    assert resolve_pdf_backend(None) == "weasyprint"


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
    render_pdf.assert_called_once_with("# Hello\n")


def test_cli_environment_selects_weasyprint(monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ["PDF_BACKEND"] = "weasyprint"
    monkeypatch.setattr("sys.argv", ["renderknecht", "# Hello\n"])
    with patch(
        "renderknecht.cli.weasyprint_backend.render_markdown_weasyprint", return_value=b"%PDF-1.7"
    ) as render_pdf:
        cli_main()
    render_pdf.assert_called_once_with("# Hello\n")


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


def test_embed_diagrams_weasyprint_encodes_mermaid_as_png_data_url() -> None:
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc_png(run)
        markdown = weasyprint_backend.embed_diagrams_weasyprint(
            "```mermaid [A flow.| #fig:flow width=100%]\ngraph TD\n  A-->B\n```"
        )
    assert markdown.startswith("\n![A flow.](data:image/png;base64,")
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


def test_render_mermaid_png_uses_mmdc_pdf_path_settings() -> None:
    """The PNG output keeps the settings of the LaTeX path, except the format."""
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc_png(run)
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
        _fake_mmdc_png(run)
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


def test_web_render_skips_unsupported_diagram_tools() -> None:
    """Mermaid and PlantUML blocks become visible notes on the web route."""
    markdown = "```mermaid\ngraph TD\n  A-->B\n```\n\ntext\n\n```plantuml\n@startuml\n@enduml\n```"
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        result = weasyprint_backend.embed_diagrams_weasyprint(
            markdown, allowed_tools=weasyprint_backend.WEB_DIAGRAM_TOOLS
        )
    run.assert_not_called(), "no diagram subprocess may start for a skipped tool"
    assert "Unsupported diagram: `mermaid`" in result
    assert "Unsupported diagram: `plantuml`" in result
    assert "graph TD" not in result


def test_web_render_skips_graphviz_blocks_that_name_files() -> None:
    """A GraphViz block that makes dot read a file gets the note too."""
    markdown = '```graphviz\ndigraph G { a [image="/etc/passwd"]; a -> b }\n```'
    with patch("renderknecht.renderers.pandoc.render_graphviz") as render:
        result = weasyprint_backend.embed_diagrams_weasyprint(
            markdown, allowed_tools=weasyprint_backend.WEB_DIAGRAM_TOOLS
        )
    render.assert_not_called()
    assert "Unsupported diagram: `graphviz`" in result


def test_web_render_renders_plain_graphviz_blocks() -> None:
    """A GraphViz block without file attributes renders on the web route."""
    with patch("renderknecht.renderers.pandoc.render_graphviz", return_value="<svg>g</svg>") as render:
        result = weasyprint_backend.embed_diagrams_weasyprint(
            "```graphviz\ndigraph G { a -> b }\n```", allowed_tools=weasyprint_backend.WEB_DIAGRAM_TOOLS
        )
    render.assert_called_once()
    assert "data:image/svg+xml;base64," in result


def test_cli_render_runs_every_diagram_tool() -> None:
    """Without the web policy, a Mermaid block still renders."""
    markdown = "```mermaid\ngraph TD\n  A-->B\n```"
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        _fake_mmdc_png(run)
        result = weasyprint_backend.embed_diagrams_weasyprint(markdown)
    assert result.startswith("\n!["), "the CLI render embeds the diagram"
    assert "Unsupported diagram" not in result


# Memory limit of the diagram subprocesses


def test_mmdc_applies_the_configured_memory_limit() -> None:
    """MERMAID_MEM_LIMIT_MIB reaches the mmdc process as a data-segment limit."""
    os.environ["MERMAID_MEM_LIMIT_MIB"] = "2048"
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        run.return_value = MagicMock(returncode=0, stdout=b"", stderr=b"")
        pandoc._spawn_mmdc(["mmdc"])
    assert run.call_args.kwargs["preexec_fn"] is not None


def test_mmdc_runs_without_a_memory_limit_by_default() -> None:
    """The CLI render carries no limit unless the environment sets one."""
    os.environ.pop("MERMAID_MEM_LIMIT_MIB", None)
    with patch("renderknecht.renderers.pandoc.subprocess.run") as run:
        run.return_value = MagicMock(returncode=0, stdout=b"", stderr=b"")
        pandoc._spawn_mmdc(["mmdc"])
    assert "preexec_fn" not in run.call_args.kwargs


def test_mmdc_rejects_a_bogus_memory_limit() -> None:
    os.environ["MERMAID_MEM_LIMIT_MIB"] = "0"
    with pytest.raises(ValueError):
        pandoc._spawn_mmdc(["mmdc"])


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
