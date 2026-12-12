import os
import shutil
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


# Worker process


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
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


def test_worker_rejects_bogus_memory_limit() -> None:
    os.environ["WEASYPRINT_MEM_LIMIT"] = "0"
    with pytest.raises(ValueError):
        weasyprint_worker.apply_memory_limit()


def test_worker_allowed_roots_follow_the_upload_mount(tmp_path: Path) -> None:
    """Without the mounted uploads the worker allows no local file at all."""
    assert weasyprint_worker.allowed_roots() == []
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    with patch.object(weasyprint_worker, "UPLOADS_DIR", uploads):
        assert weasyprint_worker.allowed_roots() == [uploads]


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
    """The pad cannot inject HTML or point at a container file."""
    os.environ["PREAMBLE_YAML"] = "/dev/null"
    markdown = (
        "---\ntitle: T\nbibliography: /etc/passwd\ncsl: /etc/passwd\n---\n"
        "# One\n\n<script>alert(1)</script>\n"
    )
    popen = MagicMock(returncode=0)
    popen.communicate.return_value = (b"<html>ok</html>", b"")

    with (
        patch("renderknecht.renderers.pandoc.subprocess.Popen", return_value=popen) as pandoc_popen,
        patch("renderknecht.renderers.pandoc.subprocess.run"),
        patch.object(weasyprint_backend, "_load_weasyprint", return_value=MagicMock()),
        patch.object(weasyprint_backend, "make_url_fetcher", return_value=lambda url: {}),
    ):
        weasyprint_backend.render_markdown_weasyprint(
            markdown, allowed_roots=[], raw_html=False, allow_external_bibliography=False
        )
    command = pandoc_popen.call_args[0][0]
    input_markdown = popen.communicate.call_args.kwargs["input"].decode()
    assert any("-raw_html" in part for part in command), "raw document HTML must be off for the web render"
    assert "bibliography:" not in input_markdown
    assert "csl:" not in input_markdown


# Web route


def test_pdf_route_defaults_to_latex_backend(app: Flask, fake_pad: None) -> None:
    os.environ.pop("PDF_BACKEND", None)
    with patch("renderknecht.web.pandoc.render_markdown", return_value=b"%PDF-latex") as render_pdf:
        response = app.test_client().get("/pdf/somepad")
    render_pdf.assert_called_once()
    assert response.status_code == 200
    assert response.data == b"%PDF-latex"
    assert response.headers["Content-Type"] == "application/pdf"


def test_pdf_route_weasyprint_backend_returns_pdf(app: Flask, fake_pad: None) -> None:
    os.environ["PDF_BACKEND"] = "weasyprint"
    with patch("renderknecht.web._render_weasyprint_job", return_value=b"%PDF-weasy") as job:
        response = app.test_client().get("/pdf/somepad")
    job.assert_called_once_with("# Pad\n\nHello.\n")
    assert response.status_code == 200
    assert response.data == b"%PDF-weasy"
    assert response.headers["Content-Type"] == "application/pdf"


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
