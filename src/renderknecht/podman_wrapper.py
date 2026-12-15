import os
import shutil
import sys
from pathlib import Path

_HELP = """\
Usage: renderknecht-wrapper [--format {pdf,html}] [--pdf-backend {latex,weasyprint}]
                            [--pdf-variant {pdf/a-3b,none}]
                            < input.md > output

Render a Markdown document inside the renderknecht container image.
Reads from stdin, writes the rendered document to stdout. The default
format is PDF, and the default PDF backend is WeasyPrint. `--format html`
produces a standalone HTML page instead; write it next to the input file,
so relative image references resolve.

For LaTeX, run `make build-latex`, then select its image and backend:

  RENDERKNECHT_IMAGE=renderknecht:latex renderknecht-wrapper --pdf-backend latex < input.md > output.pdf

All options after the image name pass through to the renderer, e.g.:

  renderknecht-wrapper --format html < report.md > report.html
  renderknecht-wrapper --pdf-variant none < report.md > report-plain.pdf

The current working directory is always mounted read-only into the container,
so relative image references in the Markdown (e.g. ![](image.png)) resolve
correctly when the images are in the same directory as the input file.

Environment variables:
  RENDERKNECHT_IMAGE    Image to use (default: renderknecht:latest)
  RENDERKNECHT_RUNTIME  Container runtime: 'podman' or 'docker'
                        (default: podman if available, else docker)
  PDF_BACKEND           PDF backend for the container when the host sets
                        it; the --pdf-backend flag wins over it
  XDG_CONFIG_HOME       Base for the user config dir (default: ~/.config)

Resources (preamble.yaml, authors.yaml, logo PDFs) are read from
$XDG_CONFIG_HOME/renderknecht/ when that directory exists, and mounted
read-only into the container as RESOURCES_DIR=/resources.
"""


def main() -> None:
    """Launch the renderknecht container, mounting the XDG config dir when present.

    Replaces the current process with the selected container runtime via
    os.execvp so stdin/stdout pass through without any wrapper overhead.
    Runtime is selected via RENDERKNECHT_RUNTIME; if unset, podman is
    preferred over docker when both are available on PATH. The host value
    of PDF_BACKEND travels into the container when set, so a deployment can
    pick the PDF backend without repeating it on every call.

    :raises FileNotFoundError: if no supported container runtime is found on PATH.
    """
    if {"-h", "--help"} & set(sys.argv[1:]):
        print(_HELP, end="")
        return

    runtime = os.environ.get("RENDERKNECHT_RUNTIME")
    if runtime is None:
        for candidate in ("podman", "docker"):
            if shutil.which(candidate):
                runtime = candidate
                break
        else:
            raise FileNotFoundError("No container runtime found on PATH; install podman or docker")

    image = os.environ.get("RENDERKNECHT_IMAGE", "renderknecht:latest")
    xdg_config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    resources_dir = xdg_config / "renderknecht"

    work_dir = Path.cwd()
    cmd = [runtime, "run", "--rm", "-i"]
    cmd += ["-v", f"{work_dir.resolve()}:/work:ro", "-e", "WORK_DIR=/work"]
    if os.environ.get("PDF_BACKEND"):
        cmd += ["-e", f"PDF_BACKEND={os.environ['PDF_BACKEND']}"]
    if resources_dir.is_dir():
        cmd += [
            "-v",
            f"{resources_dir.resolve()}:/resources:ro",
            "-e",
            "RESOURCES_DIR=/resources",
        ]
    cmd += [image, "render"]
    cmd += sys.argv[1:]

    os.execvp(runtime, cmd)  # noqa: S606, S607 (intentional PATH lookup, no shell needed)
