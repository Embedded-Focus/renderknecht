import argparse
import logging
import subprocess
import sys

from .renderers import html, pandoc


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
        "markdown",
        nargs="?",
        type=str,
        help="Markdown content to render. If not provided, input will be read from stdin.",
    )
    args = parser.parse_args()

    markdown_content = args.markdown if args.markdown else sys.stdin.read()

    try:
        if args.format == "html":
            result = html.render_markdown_html(markdown_content)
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
    except (
        html.UnsupportedThemeError,
        html.UnsupportedMermaidLookError,
        html.UnsupportedContentWidthError,
    ) as e:
        logging.error(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
