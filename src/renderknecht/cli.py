import argparse
import logging
import os
import subprocess
import sys

from .renderers import html, pandoc
from .renderers import weasyprint as weasyprint_backend

#: The PDF backends the CLI can pick. LaTeX renders through pandoc and the
#: Eisvogel template, WeasyPrint through the bundled print template.
PDF_BACKENDS = ("latex", "weasyprint")

#: The environment variable that the deployments set to pick the PDF backend.
#: The `--pdf-backend` flag wins over it.
PDF_BACKEND_ENV = "PDF_BACKEND"


class InvalidBackendError(ValueError):
    """The environment names a PDF backend that the renderer does not know."""


def resolve_pdf_backend(flag: str | None) -> str:
    """Return the PDF backend that a PDF render uses.

    The `--pdf-backend` flag wins over the `PDF_BACKEND` environment
    variable. Without both, the backend is LaTeX.

    :param flag: Value of the `--pdf-backend` flag, or None when the flag is
        absent.
    :returns: One of :data:`PDF_BACKENDS`.
    :raises InvalidBackendError: if the environment names an unknown backend.
    """
    if flag is not None:
        return flag
    from_env = os.environ.get(PDF_BACKEND_ENV)
    if from_env:
        if from_env not in PDF_BACKENDS:
            known = ", ".join(PDF_BACKENDS)
            raise InvalidBackendError(f"Invalid {PDF_BACKEND_ENV}: {from_env!r}. Choose one of: {known}")
        return from_env
    return "latex"


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="Render Markdown using Pandoc.")
    parser.add_argument(
        "--format",
        choices=("pdf", "html"),
        default="pdf",
        help="Output format: PDF (default) or standalone HTML.",
    )
    parser.add_argument(
        "--pdf-backend",
        choices=PDF_BACKENDS,
        default=None,
        help="PDF backend: 'latex' (default) or 'weasyprint'. "
        f"The flag wins over the {PDF_BACKEND_ENV} environment variable. "
        "PDF output only.",
    )
    parser.add_argument(
        "markdown",
        nargs="?",
        type=str,
        help="Markdown content to render. If not provided, input will be read from stdin.",
    )
    args = parser.parse_args()

    if args.format == "html" and args.pdf_backend is not None:
        parser.error("--pdf-backend only applies to PDF output; drop it for the HTML export")

    markdown_content = args.markdown if args.markdown else sys.stdin.read()

    try:
        if args.format == "html":
            result = html.render_markdown_html(markdown_content)
        else:
            backend = resolve_pdf_backend(args.pdf_backend)
            if backend == "weasyprint":
                result = weasyprint_backend.render_markdown_weasyprint(markdown_content)
            else:
                result = pandoc.render_markdown(markdown_content, [])
        sys.stdout.buffer.write(result)
    except subprocess.CalledProcessError as e:
        logging.error(f"Subprocess error: {e}")
        sys.stderr.buffer.write(e.stderr)
        sys.exit(e.returncode)
    except FileNotFoundError as e:
        logging.error(f"Missing external tool: {e}")
        sys.exit(1)
    except weasyprint_backend.MissingBackendError as e:
        logging.error(str(e))
        sys.exit(1)
    except (
        html.UnsupportedThemeError,
        html.UnsupportedMermaidLookError,
        html.UnsupportedContentWidthError,
        InvalidBackendError,
    ) as e:
        logging.error(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
