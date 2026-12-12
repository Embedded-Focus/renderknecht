"""Isolated worker process for the WeasyPrint PDF render of the web route.

The Flask process starts this module as its own process, so a slow or broken
render cannot take the web service down. The worker reads the Markdown from
stdin and writes the PDF to stdout; diagnostics go to stderr.

The isolation is two-layered. A memory limit via `RLIMIT_AS` applies to this
process and every child it starts, pandoc and mmdc included. The web route
adds a wall-clock deadline and kills the whole process group when it fires,
which also stops any renderer subprocess the render left behind.

Asset policy of the web route: uploads under the mounted HedgeDoc upload
root and renderer-generated or bundled assets only. The upload root is the
only local directory this worker allows; the renderer's fetcher denies
everything else, including nested image references that point out of the
root and remote fetches.
"""

import os
import resource
import subprocess
import sys
from pathlib import Path

#: Mounted HedgeDoc upload root, the same path the PDF path rewrites to.
UPLOADS_DIR = Path("/hedgedoc/public/uploads")

#: Default memory limit of the worker in MiB. The limit is an address-space
#: limit, so it caps virtual memory; a render that asks for more fails with
#: a MemoryError instead of filling the host's memory.
DEFAULT_MEM_LIMIT_MIB = 1024

#: Environment variable that overrides the memory limit in MiB.
MEM_LIMIT_ENV = "WEASYPRINT_MEM_LIMIT"


def apply_memory_limit() -> None:
    """Cap the address space of this process and its children.

    :raises ValueError: if `WEASYPRINT_MEM_LIMIT` is not a positive integer.
    """
    limit_mib = int(os.environ.get(MEM_LIMIT_ENV, DEFAULT_MEM_LIMIT_MIB))
    if limit_mib <= 0:
        raise ValueError(f"{MEM_LIMIT_ENV} must be a positive number of MiB, got {limit_mib!r}")
    limit = limit_mib * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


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
    apply_memory_limit()
    from ..renderers import weasyprint as weasyprint_backend  # noqa: PLC0415

    markdown = sys.stdin.buffer.read()
    try:
        pdf = weasyprint_backend.render_markdown_weasyprint(
            markdown.decode("utf-8"),
            allowed_roots=allowed_roots(),
            # A pad is untrusted input: no HTML fragments from the document,
            # and no bibliography files from the container's disk.
            raw_html=False,
            allow_external_bibliography=False,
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
