"""Isolated worker process for the WeasyPrint PDF render of the web route.

The Flask process starts this module as its own process, so a slow or broken
render cannot take the web service down. The worker reads the Markdown from
stdin and writes the PDF to stdout; diagnostics go to stderr.

The isolation is two-layered. A memory limit via `RLIMIT_DATA` applies to
this process and every child it starts, pandoc included. A data-segment
limit counts the memory a process actually makes writable, and it is the
only limit kind that Node tolerates at startup, should a diagram tool come
back to this route: Node reserves a huge part of its virtual address space
for the V8 sandbox, so an address-space limit (`RLIMIT_AS`) stops Node
before it renders anything. The web route adds a wall-clock deadline and
kills the whole process group when it fires, which also stops any renderer
subprocess the render left behind.

Asset policy of the web route: uploads under the mounted HedgeDoc upload
root and renderer-generated or bundled assets only. The upload root is the
only local directory this worker allows; the renderer's fetcher denies
everything else, including nested image references that point out of the
root and remote fetches. Preparation is under the same policy: only the
metadata of :data:`renderknecht.renderers.weasyprint.WEB_METADATA_KEYS`
reaches pandoc, through a metadata file of the renderer's own and with
YAML metadata blocks in the document unparsed, and no diagram tool runs;
a pad cannot reach the network or a container file through preparation.
"""

import logging
import os
import resource
import subprocess
import sys
from pathlib import Path

from ..renderers import weasyprint as weasyprint_backend

#: Mounted HedgeDoc upload root, the same path the PDF path rewrites to.
#: The environment override exists so a deployment can mount the uploads
#: volume elsewhere, and so the tests can run the worker without the mount.
UPLOADS_DIR = Path(os.environ.get("WEASYPRINT_UPLOADS_DIR", "/hedgedoc/public/uploads"))

#: Environment variable through which the Flask parent hands this worker the
#: per-job temporary directory. The parent owns the directory and deletes it,
#: even after it killed a timed-out worker, because a killed process cannot
#: run its own cleanup. The approved-metadata file of the render lands there.
JOB_TEMP_DIR_ENV = "WEASYPRINT_JOB_TEMP_DIR"

#: Default memory limit of the worker in MiB. The limit is a data-segment
#: limit (`RLIMIT_DATA`), so it caps the memory the process makes writable; a
#: render that asks for more dies with an out-of-memory error instead of
#: filling the host's memory.
DEFAULT_MEM_LIMIT_MIB = 1024

#: Environment variable that overrides the worker memory limit in MiB.
MEM_LIMIT_ENV = "WEASYPRINT_MEM_LIMIT"


def apply_memory_limit() -> None:
    """Cap the writable memory of this process and its children.

    The limit is a data-segment limit (`RLIMIT_DATA`). An address-space
    limit (`RLIMIT_AS`) would also cap the virtual address space that Node
    reserves for the V8 sandbox, and Node aborts at startup under it, which
    is what happened to the first version of this worker. `RLIMIT_DATA`
    counts only the memory a process makes writable, so a process that
    allocates past the limit dies, while reserved address space does not
    trip it.

    The hard limit stays unlimited, so a subprocess launcher could raise
    the soft limit again for a child that needs more; the worker itself
    never raises it.

    :raises ValueError: if `WEASYPRINT_MEM_LIMIT` is not a positive integer.
    """
    limit_mib = int(os.environ.get(MEM_LIMIT_ENV, DEFAULT_MEM_LIMIT_MIB))
    if limit_mib <= 0:
        raise ValueError(f"{MEM_LIMIT_ENV} must be a positive number of MiB, got {limit_mib!r}")
    limit = limit_mib * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_DATA, (limit, resource.RLIM_INFINITY))


def job_temp_dir() -> Path | None:
    """Return the per-job temporary directory of the Flask parent, or None.

    :returns: The directory named by `WEASYPRINT_JOB_TEMP_DIR`, when the
        parent created one and the path exists, else None.
    """
    if path := os.environ.get(JOB_TEMP_DIR_ENV):
        directory = Path(path)
        if directory.is_dir():
            return directory
    return None


def allowed_roots() -> list[Path]:
    """Return the local directories that the render may load assets from.

    :returns: The upload root when it is mounted, else an empty list. An
        empty list lets the renderer's fetcher reject every local file, so a
        document cannot read files from the container when no uploads are
        mounted.
    """
    return [UPLOADS_DIR] if UPLOADS_DIR.is_dir() else []


def main() -> int:
    """Run one WeasyPrint render for the web route.

    Reads the Markdown document from stdin and writes the PDF bytes to
    stdout. Any failure prints a diagnostic to stderr and returns a nonzero
    exit status; stdout stays empty in that case, so the caller never
    mistakes a partial output for a PDF.

    :returns: The process exit status: 0 on success, 1 on failure.
    """
    logging.basicConfig(level=logging.INFO)
    apply_memory_limit()

    markdown = sys.stdin.buffer.read()
    try:
        pdf = weasyprint_backend.render_markdown_weasyprint(
            markdown.decode("utf-8"),
            allowed_roots=allowed_roots(),
            # A pad is untrusted input: no HTML fragments from the document,
            # no metadata keys outside the web allowlist, no diagram tools
            # outside the web set, and upload URLs rewritten into the mount.
            raw_html=False,
            metadata_keys=weasyprint_backend.WEB_METADATA_KEYS,
            allowed_tools=weasyprint_backend.WEB_DIAGRAM_TOOLS,
            upload_root=UPLOADS_DIR if UPLOADS_DIR.is_dir() else None,
            metadata_dir=job_temp_dir(),
        )
    except UnicodeDecodeError:
        print("The pad text is not valid UTF-8.", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode(errors="replace").strip() if error.stderr else ""
        print(f"The WeasyPrint render failed in a subprocess: {detail or error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 - the caller only sees the exit status
        print(f"The WeasyPrint render failed: {error}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(pdf)
    return 0


if __name__ == "__main__":
    sys.exit(main())
