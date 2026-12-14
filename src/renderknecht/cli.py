import argparse
import logging
import subprocess
import sys

from .pdf_backend import (
    PDF_BACKEND_ENV,
    PDF_BACKENDS,
    InvalidBackendError,
    LatexUnavailableError,
    require_latex_tools,
    resolve_pdf_backend,
)
from .renderers import html, pandoc
from .renderers import weasyprint as weasyprint_backend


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
        help="PDF backend: 'weasyprint' (default) or 'latex'. "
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
                require_latex_tools()
                result = pandoc.render_markdown(markdown_content, [])
        sys.stdout.buffer.write(result)
    except subprocess.CalledProcessError as e:
        logging.error(f"Subprocess error: {e}")
        sys.stderr.buffer.write(e.stderr)
        sys.exit(e.returncode)
    except FileNotFoundError as e:
        logging.error(f"Missing external tool: {e}")
        sys.exit(1)
    except (weasyprint_backend.MissingBackendError, LatexUnavailableError) as e:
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
