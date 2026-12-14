import os
import signal
import subprocess
import sys
import tempfile

import flask
import httpx
from flask import Flask

from ..pdf_backend import InvalidBackendError, LatexUnavailableError, require_latex_tools, resolve_pdf_backend
from ..renderers import hugo, pandoc
from ..util import yaml
from .constants import JOB_TEMP_DIR_ENV

#: Wall-clock deadline of one WeasyPrint render, in seconds. The deadline
#: covers the preparation and the conversion, because the worker process
#: runs both. A render that runs longer is stopped, including the renderer
#: subprocesses it started.
DEFAULT_WEASYPRINT_TIMEOUT = 120

#: Environment variable that overrides the render deadline in seconds.
WEASYPRINT_TIMEOUT_ENV = "WEASYPRINT_TIMEOUT"

#: The worker module of the WeasyPrint render. It runs in its own process,
#: with its own memory limit and the web asset policy.
WEASYPRINT_WORKER = "renderknecht.web.weasyprint_worker"


def weasyprint_timeout() -> float:
    """Return the wall-clock deadline of one WeasyPrint web render.

    :returns: The deadline in seconds, `WEASYPRINT_TIMEOUT` from the
        environment when set, else :data:`DEFAULT_WEASYPRINT_TIMEOUT`.
    :raises ValueError: if the environment value is not a positive number.
    """
    value = os.environ.get(WEASYPRINT_TIMEOUT_ENV)
    if value is None:
        return DEFAULT_WEASYPRINT_TIMEOUT
    timeout = float(value)
    if timeout <= 0:
        raise ValueError(f"{WEASYPRINT_TIMEOUT_ENV} must be a positive number of seconds, got {value!r}")
    return timeout


def _error_response(message: str, status: int) -> flask.Response:
    """Build the controlled error response of the PDF route.

    The message goes into the response body in plain text. It must not
    carry details of the failed render; the diagnostics land in the server
    log instead.

    :param message: Short text that tells the client what happened.
    :param status: HTTP status code of the response.
    :returns: The Flask response.
    """
    return flask.make_response(message, status)


def _render_weasyprint_job(markdown: str) -> bytes | None:
    """Run the WeasyPrint render in an isolated worker process.

    The worker gets its own process group and memory limit, so a broken or
    hostile pad cannot hurt the web service. The wall-clock deadline comes
    from :func:`weasyprint_timeout`; when it fires, the whole process group
    dies, which stops pandoc and any other subprocess the render left
    behind. This function owns the per-job temporary directory and hands it
    to the worker through the environment, so the approved-metadata file of
    the render is deleted even when the kill stops the worker before its
    own cleanup can run.

    :param markdown: The pad text.
    :returns: The PDF bytes, or None when the render failed or ran past the
        deadline. The diagnostics are in the server log.
    """
    timeout = weasyprint_timeout()
    with tempfile.TemporaryDirectory(prefix="renderknecht-weasyprint-") as job_dir:
        env = {**os.environ, JOB_TEMP_DIR_ENV: job_dir}
        try:
            process = subprocess.Popen(  # noqa: S603
                [sys.executable, "-m", WEASYPRINT_WORKER],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                env=env,
            )
            stdout, stderr = process.communicate(input=markdown.encode("utf-8"), timeout=timeout)
        except subprocess.TimeoutExpired:
            # The worker started its own process group, so one signal
            # reaches every renderer subprocess it left behind.
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            return None
    if process.returncode != 0:
        detail = stderr.decode(errors="replace").strip() or f"exit code {process.returncode}"
        flask.current_app.logger.error("WeasyPrint render failed for a pad: %s", detail)
        return None
    return stdout


def create_app() -> Flask:
    app = Flask(__name__)

    yaml.configure()

    @app.route("/pdf/<pad_id>")
    def render_pad_pdf(pad_id: str) -> flask.Response:
        rsp: httpx.Response | None = None
        tmp_files: pandoc.TemporaryFiles = []
        try:
            backend = resolve_pdf_backend(None)
            if backend == "latex":
                require_latex_tools()
            rsp = httpx.get(f"http://app:3000/{pad_id}/download")
            rsp.raise_for_status()

            if backend == "weasyprint":
                pdf = _render_weasyprint_job(rsp.text)
                if pdf is None:
                    return _error_response("The PDF render failed. Check the server log for details.", 500)
            else:
                pdf = pandoc.render_markdown(rsp.text, tmp_files)
            response = flask.make_response(pdf, 200)
            response.headers["Content-Type"] = "application/pdf"
            return response
        except (InvalidBackendError, LatexUnavailableError) as error:
            return _error_response(str(error), 500)
        except subprocess.CalledProcessError as e:
            app.logger.error(f"exitcode = {e.returncode}; {e.output} {e.stderr}")
            return flask.make_response(
                f"""<html>
<head><title>An error occurred ...</title></head>
<p>Exitcode = {e.returncode}</p>
<pre>
{e.output.decode()}
<pre>
{e.stderr.decode()}
</pre>
</html>""",
                500,
            )
        except httpx.HTTPStatusError:
            if not rsp:
                return flask.make_response("Could not obtain response from app.", 500)
            return flask.make_response(rsp.text, rsp.status_code)
        finally:
            for f in tmp_files:
                try:
                    if not f.closed:
                        f.close()
                    os.remove(f.name)
                except OSError as e:
                    app.logger.warning(f"Could not delete {f.name}: {e}")

    @app.route("/hugo/<pad_id>")
    def render_pad_hugo(pad_id: str) -> flask.Response:
        rsp: httpx.Response | None = None
        try:
            rsp = httpx.get(f"http://app:3000/{pad_id}/download")
            rsp.raise_for_status()
        except httpx.HTTPStatusError:
            if not rsp:
                return flask.make_response("Could not obtain response from app.", 500)
            return flask.make_response(rsp.text, rsp.status_code)
        response = flask.make_response(
            hugo.prepare_markdown(rsp.text),
            200,
        )
        # Using text/plain mime-type instead of text/markdown to not show the save to dialog
        response.headers["Content-Type"] = "text/plain; charset=utf-8"
        return response

    return app
