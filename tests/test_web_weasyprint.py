import importlib.util
import os
import resource
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from renderknecht.renderers import weasyprint as weasyprint_backend
from renderknecht.web import (
    DEFAULT_WEASYPRINT_TIMEOUT,
    WEASYPRINT_TIMEOUT_ENV,
    _render_weasyprint_job,
    create_app,
    weasyprint_timeout,
    weasyprint_worker,
)
from tests.pdf_helpers import css_color, pdf_fill_colors, tiny_png


@pytest.fixture()
def provide_env() -> Iterator[None]:
    orig_env = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(orig_env)


@pytest.fixture()
def app() -> Flask:
    application = create_app()
    application.config["TESTING"] = True
    return application


@pytest.fixture()
def fake_pad(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the HedgeDoc app return a small pad."""
    response = MagicMock(status_code=200)
    response.text = "# Pad\n\nHello.\n"
    response.raise_for_status = lambda: None
    monkeypatch.setattr("renderknecht.web.httpx.get", lambda url: response)


pytestmark = pytest.mark.usefixtures("provide_env")

_WORKTREE_ROOT = Path(__file__).resolve().parent.parent

#: Whether the optional WeasyPrint dependency is importable. The worker
#: subprocess tests need it in the environment that runs the worker.
_HAS_WEASYPRINT = importlib.util.find_spec("weasyprint") is not None


# Worker process


@pytest.mark.skipif(not _HAS_WEASYPRINT, reason="the optional weasyprint dependency is not installed")
def test_worker_renders_a_pad_to_pdf() -> None:
    """The real worker process turns a pad into a PDF on stdout."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    os.environ.pop("PDF_BACKEND", None)
    process = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "renderknecht.web.weasyprint_worker"],
        input=b"# Pad\n\nHello.\n",
        capture_output=True,
        cwd=_WORKTREE_ROOT,
        timeout=120,
    )
    assert process.returncode == 0, process.stderr.decode()
    assert process.stdout.startswith(b"%PDF")


@pytest.mark.skipif(not _HAS_WEASYPRINT, reason="the optional weasyprint dependency is not installed")
def test_worker_renders_a_pad_with_a_code_sample() -> None:
    """The real worker colors pandoc's token classes with the print palette."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    process = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "renderknecht.web.weasyprint_worker"],
        input=b'```python\ndef f(x):\n    return "pos"\n```\n',
        capture_output=True,
        cwd=_WORKTREE_ROOT,
        timeout=120,
    )
    assert process.returncode == 0, process.stderr.decode()
    colors = pdf_fill_colors(process.stdout)
    # #cf222e is the keyword group of syntax-light.css, #0a3069 the string group.
    assert css_color((0xCF, 0x22, 0x2E)) + b" rg" in colors
    assert css_color((0x0A, 0x30, 0x69)) + b" rg" in colors


@pytest.mark.skipif(not _HAS_WEASYPRINT, reason="the optional weasyprint dependency is not installed")
def test_worker_embeds_a_hedgedoc_upload(tmp_path: Path) -> None:
    """A pad that names an upload through its URL embeds the image bytes."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "smoke.png").write_bytes(tiny_png())
    os.environ["WEASYPRINT_UPLOADS_DIR"] = str(uploads)
    process = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "renderknecht.web.weasyprint_worker"],
        input=b"# Pad\n\n![upload](http://app:3000/uploads/smoke.png)\n",
        capture_output=True,
        cwd=tmp_path,
        timeout=120,
    )
    assert process.returncode == 0, process.stderr.decode()
    # A PDF header and a size threshold are not proof; the image XObject is.
    assert process.stdout.count(b"/Subtype /Image") >= 1


@pytest.mark.skipif(not _HAS_WEASYPRINT, reason="the optional weasyprint dependency is not installed")
def test_worker_writes_its_metadata_file_into_the_job_directory(tmp_path: Path) -> None:
    """The approved metadata lands in the directory the parent owns."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    os.environ[weasyprint_worker.JOB_TEMP_DIR_ENV] = str(job_dir)
    process = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "renderknecht.web.weasyprint_worker"],
        input=b"---\ntitle: Pad\n---\n# Pad\n",
        capture_output=True,
        cwd=tmp_path,
        timeout=120,
    )
    assert process.returncode == 0, process.stderr.decode()
    # The worker deletes its metadata file after the pandoc run, so the
    # parent-owned directory is empty again on success. On a SIGKILL timeout
    # the parent removes the directory with any leftover file.
    assert list(job_dir.iterdir()) == []


def test_worker_rejects_bogus_memory_limit() -> None:
    os.environ["WEASYPRINT_MEM_LIMIT"] = "0"
    with pytest.raises(ValueError):
        weasyprint_worker.apply_memory_limit()


def test_worker_memory_limit_bounds_writable_memory() -> None:
    """The worker limit is a data-segment limit with an unlimited hard cap."""
    os.environ["WEASYPRINT_MEM_LIMIT"] = "512"
    with patch("renderknecht.web.weasyprint_worker.resource.setrlimit") as setrlimit:
        weasyprint_worker.apply_memory_limit()
    limit = 512 * 1024 * 1024
    setrlimit.assert_called_once_with(resource.RLIMIT_DATA, (limit, resource.RLIM_INFINITY))


def test_worker_has_no_diagram_memory_limit_configuration() -> None:
    """No caller arms a diagram limit, because no diagram tool runs here."""
    assert not hasattr(weasyprint_worker, "apply_diagram_memory_limit")
    assert not hasattr(weasyprint_worker, "DIAGRAM_MEM_LIMIT_ENV")


def test_worker_allowed_roots_follow_the_upload_mount(tmp_path: Path) -> None:
    """Without the mounted uploads the worker allows no local file at all."""
    assert weasyprint_worker.allowed_roots() == []
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    with patch.object(weasyprint_worker, "UPLOADS_DIR", uploads):
        assert weasyprint_worker.allowed_roots() == [uploads]


def test_worker_job_temp_dir_follows_the_parent(tmp_path: Path) -> None:
    """The worker writes its metadata file where the parent told it to."""
    assert weasyprint_worker.job_temp_dir() is None
    os.environ[weasyprint_worker.JOB_TEMP_DIR_ENV] = str(tmp_path)
    assert weasyprint_worker.job_temp_dir() == tmp_path
    os.environ[weasyprint_worker.JOB_TEMP_DIR_ENV] = str(tmp_path / "gone")
    assert weasyprint_worker.job_temp_dir() is None


def test_worker_maps_upload_urls_into_the_mount(tmp_path: Path) -> None:
    """The worker rewrites the HedgeDoc upload URL forms before the render."""
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    markdown = "![a](http://app:3000/uploads/smoke.png) ![b](/uploads/smoke.png)\n"
    with (
        patch.object(weasyprint_worker, "UPLOADS_DIR", uploads),
        # Do not cap the pytest process itself; only the render call matters.
        patch.object(weasyprint_worker, "apply_memory_limit"),
        patch.object(weasyprint_backend, "render_markdown_weasyprint", return_value=b"%PDF") as render,
        # main() reads stdin; the call below feeds it through the patched
        # renderer only. The mapping must reach it as `upload_root`.
        patch.object(sys, "stdin", MagicMock(buffer=MagicMock(read=lambda: markdown.encode()))),
    ):
        assert weasyprint_worker.main() == 0
    assert render.call_args.kwargs["upload_root"] == uploads
    assert render.call_args.kwargs["allowed_roots"] == [uploads]


def test_worker_reports_failure_on_stderr_with_nonzero_exit() -> None:
    """A broken render must not write partial output to stdout."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    os.environ["WEASYPRINT_MEM_LIMIT"] = "0"  # the worker rejects this value
    process = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "renderknecht.web.weasyprint_worker"],
        input=b"# Pad\n",
        capture_output=True,
        cwd=_WORKTREE_ROOT,
        timeout=60,
    )
    assert process.returncode != 0
    assert process.stdout == b""
    assert b"WEASYPRINT_MEM_LIMIT" in process.stderr


# Pandoc input restrictions of the untrusted-input render


def test_web_render_restricts_pandoc_inputs() -> None:
    """The pad cannot inject HTML or carry metadata through its own text.

    Pandoc's Markdown reader accepts YAML metadata blocks anywhere in the
    document, so the approved metadata travels in a file of the renderer's
    own, the document goes to pandoc without its front matter, and the
    reader disables yaml_metadata_block.
    """
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown = (
        "---\ntitle: T\nbibliography: /etc/passwd\ncsl: /etc/passwd\n---\n"
        "# One\n\n---\nbibliography: /etc/passwd\n---\n\n<script>alert(1)</script>\n"
    )
    popen = MagicMock(returncode=0)
    popen.communicate.return_value = (b"<html>ok</html>", b"")
    captured: dict[str, str] = {}

    def record_metadata_file(command: list[str], **kwargs: object) -> MagicMock:
        path = Path(command[command.index("--metadata-file") + 1])
        captured["metadata"] = path.read_text()
        captured["path"] = str(path)
        return popen

    with (
        patch(
            "renderknecht.renderers.pandoc.subprocess.Popen",
            side_effect=record_metadata_file,
        ) as pandoc_popen,
        patch("renderknecht.renderers.pandoc.subprocess.run"),
        patch.object(weasyprint_backend, "_load_weasyprint", return_value=MagicMock()),
        patch.object(weasyprint_backend, "make_url_fetcher", return_value=lambda url: {}),
    ):
        weasyprint_backend.render_markdown_weasyprint(
            markdown,
            allowed_roots=[],
            raw_html=False,
            metadata_keys=weasyprint_backend.WEB_METADATA_KEYS,
            allowed_tools=weasyprint_backend.WEB_DIAGRAM_TOOLS,
        )
    command = pandoc_popen.call_args[0][0]
    input_markdown = popen.communicate.call_args.kwargs["input"].decode()
    dialect = command[command.index("-f") + 1]
    assert any("-raw_html" in part for part in command), "raw document HTML must be off for the web render"
    assert "-yaml_metadata_block" in dialect, "pandoc must not parse YAML blocks out of the pad"
    assert not input_markdown.startswith("---"), "the document front matter must not reach pandoc"
    assert "title: T" not in input_markdown
    assert input_markdown.lstrip().startswith("# One")
    assert "---\nbibliography: /etc/passwd\n---" in input_markdown, "a body block stays body text"
    assert "bibliography" not in captured["metadata"]
    assert "csl" not in captured["metadata"]
    assert "title: T" in captured["metadata"], "approved metadata travels in the file"
    assert not Path(captured["path"]).exists(), "the metadata file is removed after the render"


# Web route


def test_pdf_route_uses_latex_when_requested(app: Flask, fake_pad: None) -> None:
    os.environ["PDF_BACKEND"] = "latex"
    with (
        patch("renderknecht.web.require_latex_tools"),
        patch("renderknecht.web.pandoc.render_markdown", return_value=b"%PDF-latex") as render_pdf,
    ):
        response = app.test_client().get("/pdf/somepad")
    render_pdf.assert_called_once()
    assert response.status_code == 200
    assert response.data == b"%PDF-latex"
    assert response.headers["Content-Type"] == "application/pdf"


def test_pdf_route_defaults_to_weasyprint(app: Flask, fake_pad: None) -> None:
    os.environ.pop("PDF_BACKEND", None)
    with patch("renderknecht.web._render_weasyprint_job", return_value=b"%PDF-weasy") as job:
        response = app.test_client().get("/pdf/somepad")
    job.assert_called_once_with("# Pad\n\nHello.\n")
    assert response.status_code == 200
    assert response.data == b"%PDF-weasy"
    assert response.headers["Content-Type"] == "application/pdf"


def test_pdf_route_rejects_an_invalid_backend(app: Flask, fake_pad: None) -> None:
    os.environ["PDF_BACKEND"] = "invalid"
    response = app.test_client().get("/pdf/somepad")
    assert response.status_code == 500
    assert b"Invalid PDF_BACKEND" in response.data


def test_pdf_route_explains_how_to_enable_missing_latex(app: Flask, fake_pad: None) -> None:
    os.environ["PDF_BACKEND"] = "latex"
    with patch("renderknecht.pdf_backend.which", return_value=None):
        response = app.test_client().get("/pdf/somepad")
    assert response.status_code == 500
    assert b"make build-latex" in response.data


def test_pdf_route_weasyprint_failure_is_a_controlled_error(app: Flask, fake_pad: None) -> None:
    os.environ["PDF_BACKEND"] = "weasyprint"
    with patch("renderknecht.web._render_weasyprint_job", return_value=None):
        response = app.test_client().get("/pdf/somepad")
    assert response.status_code == 500
    assert b"failed" in response.data


def test_render_weasyprint_job_returns_none_on_timeout() -> None:
    """The deadline stops the worker and everything it started."""

    calls: list[int] = []

    def timeout_on_first_call(*args: object, **kwargs: object) -> object:
        if not calls:
            calls.append(1)
            raise subprocess.TimeoutExpired(cmd="worker", timeout=0.01)
        return b"", b""

    process = MagicMock(pid=999999)
    process.communicate.side_effect = timeout_on_first_call
    with (
        patch("renderknecht.web.weasyprint_timeout", return_value=0.01),
        patch("renderknecht.web.subprocess.Popen", return_value=process) as popen,
        patch("renderknecht.web.os.killpg") as killpg,
    ):
        assert _render_weasyprint_job("# Pad\n") is None
    popen.assert_called_once()
    assert popen.call_args.kwargs["start_new_session"] is True
    killpg.assert_called_once_with(999999, signal.SIGKILL)
    assert process.communicate.call_count == 2


def test_render_weasyprint_job_hands_the_worker_a_job_directory() -> None:
    """The parent owns a per-job directory and names it in the environment."""
    job_dirs: list[Path] = []

    def record_env(command: list[str], **kwargs: object) -> MagicMock:
        env = kwargs["env"]
        assert isinstance(env, dict)
        job_dir = Path(env[weasyprint_worker.JOB_TEMP_DIR_ENV])
        assert job_dir.is_dir(), "the directory exists while the worker runs"
        job_dirs.append(job_dir)
        return MagicMock(pid=999999, returncode=0, communicate=lambda *a, **k: (b"%PDF", b""))

    with patch("renderknecht.web.subprocess.Popen", side_effect=record_env) as popen:
        assert _render_weasyprint_job("# Pad\n") == b"%PDF"
    popen.assert_called_once()
    assert job_dirs and not job_dirs[0].exists(), "the parent deletes the directory afterwards"


def test_render_weasyprint_job_cleans_the_job_directory_after_a_timeout() -> None:
    """A killed worker cannot clean up; the parent removes the directory.

    The worker writes its approved-metadata file into the per-job directory.
    The parent stops a timed-out worker with SIGKILL, so the worker's own
    `finally` cleanup never runs. The directory of the parent goes away
    with the file inside it.
    """
    calls: list[int] = []
    job_dirs: list[Path] = []

    def timeout_on_first_call(*args: object, **kwargs: object) -> object:
        if not calls:
            calls.append(1)
            # The worker had time to write its metadata file before the kill.
            if job_dirs:
                (job_dirs[0] / "renderknecht-metadata-leaked.yaml").write_text("title: T\n")
            raise subprocess.TimeoutExpired(cmd="worker", timeout=0.01)
        return b"", b""

    process = MagicMock(pid=999999)
    process.communicate.side_effect = timeout_on_first_call

    def record_env(command: list[str], **kwargs: object) -> MagicMock:
        env = kwargs["env"]
        assert isinstance(env, dict)
        job_dirs.append(Path(env[weasyprint_worker.JOB_TEMP_DIR_ENV]))
        job_dirs[-1].mkdir(parents=True, exist_ok=True)
        return process

    with (
        patch("renderknecht.web.weasyprint_timeout", return_value=0.01),
        patch("renderknecht.web.subprocess.Popen", side_effect=record_env) as popen,
        patch("renderknecht.web.os.killpg"),
    ):
        assert _render_weasyprint_job("# Pad\n") is None
    popen.assert_called_once()
    assert job_dirs, "the worker received a per-job directory"
    assert not job_dirs[0].exists(), "the parent deletes the directory after the kill"


def test_weasyprint_timeout_defaults_and_override() -> None:
    os.environ.pop(WEASYPRINT_TIMEOUT_ENV, None)
    assert weasyprint_timeout() == DEFAULT_WEASYPRINT_TIMEOUT
    os.environ[WEASYPRINT_TIMEOUT_ENV] = "30"
    assert weasyprint_timeout() == 30.0


def test_weasyprint_timeout_rejects_bogus_value() -> None:
    os.environ[WEASYPRINT_TIMEOUT_ENV] = "-5"
    with pytest.raises(ValueError):
        weasyprint_timeout()


def test_weasyprint_worker_module_name_is_importable() -> None:
    """The route starts the worker by module name; a typo would 500 every render."""
    import importlib

    assert importlib.import_module("renderknecht.web.weasyprint_worker") is weasyprint_worker


def test_web_package_import_does_not_preload_the_worker() -> None:
    """The Flask app must not import the worker module.

    The route runs the worker with `python -m`. When the package `__init__`
    imports the worker first, Python finds it in `sys.modules` when it
    executes the module and warns on every worker launch. The app gets the
    shared names from `renderknecht.web.constants`, which imports nothing.
    """
    probe = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-c",
            "import sys, renderknecht.web;"
            "assert 'renderknecht.web.weasyprint_worker' not in sys.modules;"
            "print('clean')",
        ],
        capture_output=True,
        text=True,
        cwd=_WORKTREE_ROOT,
        timeout=60,
    )
    assert probe.returncode == 0, probe.stderr
    assert "clean" in probe.stdout
    assert "RuntimeWarning" not in probe.stderr


def test_constants_module_stays_free_of_the_worker_and_the_renderers() -> None:
    """The shared constants pull in neither the worker nor the renderers.

    Importing any `renderknecht.web` submodule runs the package `__init__`
    with Flask, which `python -m` would do anyway. What must not happen is
    the preload of the worker module or the renderer chain through the
    constants module.
    """
    probe = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-c",
            "import sys, renderknecht.web.constants;"
            "heavy = [m for m in ('renderknecht.web.weasyprint_worker',"
            "'renderknecht.renderers.weasyprint') if m in sys.modules];"
            "assert not heavy, heavy;"
            "print('clean')",
        ],
        capture_output=True,
        text=True,
        cwd=_WORKTREE_ROOT,
        timeout=60,
    )
    assert probe.returncode == 0, probe.stderr
    assert "clean" in probe.stdout
