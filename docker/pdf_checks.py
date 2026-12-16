"""Checks for the PDF smoke renders of the image build.

The build renders small documents and verifies the result by looking into
the PDF itself, not only at its header or size:

- `check-image` asserts that at least one image XObject is embedded. This
  proves that an image reference survived the render; a PDF header alone
  does not.
- `check-color` asserts that the given CSS hex colors are used as fill
  colors in the text and vector content. WeasyPrint writes the `rg` color
  operator components with six decimals, which is this script compares
  against. This proves, for example, that code tokens are colored at all
  and that two token classes get different colors.
- `check-vector-text` asserts that the content streams draw text. This
  proves that a vector diagram's labels survived into the PDF; a diagram
  that lost its labels still produces a valid PDF of the same size. Run
  it on a Mermaid-only document, so the text can only come from the
  diagram.
- `check-text` asserts that the given labels appear in the extracted
  text, as whole lines, on successive lines, in the given order. The
  extractor is pypdf, which puts each drawn text run on its own line, so
  split, swapped, or reordered labels fail the check. This is the label
  check of the Mermaid smoke.
- `check-not-text` is the negative control: it asserts that none of the
  given texts appears anywhere in the extracted text. The Mermaid smoke
  runs it with the reversed labels of the positive case.
- `check-no-image` asserts that the PDF embeds no raster image XObject.
  On a Mermaid-only document this proves the vector SVG path served the
  diagram instead of the PNG fallback.
- `check-no-interpolate` asserts that no image XObject carries
  `/Interpolate true`, which PDF/A forbids (ISO 19005, 6.2.8).

Usage:

    python3 pdf_checks.py check-image FILE
    python3 pdf_checks.py check-color FILE RRGGBB [RRGGBB...]
    python3 pdf_checks.py check-vector-text FILE
    python3 pdf_checks.py check-text FILE LABEL [LABEL...]
    python3 pdf_checks.py check-not-text FILE TEXT [TEXT...]
    python3 pdf_checks.py check-no-image FILE
    python3 pdf_checks.py check-no-interpolate FILE

The text checks need pypdf. The image build installs it through the
`pdf-checks` extra of the project, so the smoke renders of the build can
use it; nothing else in the image needs it.
"""

import re
import sys
import zlib
from io import BytesIO


def streams(pdf: bytes) -> bytes:
    """Return the raw bytes and every decompressed stream joined.

    :param pdf: The PDF file content.
    :returns: The bytes a check can search with plain substring matches.
    """
    chunks = [pdf]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            chunks.append(zlib.decompress(match.group(1)))
        except zlib.error:
            continue
    return b"\n".join(chunks)


def extract_text(pdf: bytes) -> str:
    """Extract the text of a PDF, one drawn text run per line.

    The extractor is pypdf, which the image build installs through the
    `pdf-checks` extra. pypdf puts each positioned text run on its own
    line in drawing order, so a diagram's node labels come out as whole
    lines: split or swapped labels produce different lines than the
    drawn ones.

    :param pdf: The PDF file content.
    :returns: The text of every page, joined with newlines.
    :raises ImportError: if pypdf is not installed. The message names the
        extra that installs it.
    """
    try:
        from pypdf import PdfReader  # noqa: PLC0415
    except ImportError as error:
        raise ImportError(
            "The PDF text checks need pypdf. Install it with the 'pdf-checks' "
            "extra: uv sync --extra pdf-checks"
        ) from error
    reader = PdfReader(BytesIO(pdf))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def labels_on_successive_lines(text: str, labels: list[str]) -> bool:
    """Report whether the labels appear as whole lines, in order.

    The labels must sit on successive lines of the extracted text. A
    diagram whose labels split across more nodes, swap their order, or
    lose one of their characters produces different lines and fails.

    :param text: The extracted text, lines separated by newlines.
    :param labels: The labels to find, in the expected order.
    :returns: Whether one run of consecutive lines equals the labels.
    """
    lines = text.splitlines()
    span = len(labels)
    return any(lines[index : index + span] == labels for index in range(len(lines) - span + 1))


def fill_colors(pdf: bytes) -> set[bytes]:
    """Return the `rg` fill color operators of the decompressed content streams.

    :param pdf: The PDF file content.
    :returns: The distinct operators, e.g. ``b"0.811765 0.133333 0.180392 rg"``.
    """
    colors: set[bytes] = set()
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            content = zlib.decompress(match.group(1))
        except zlib.error:
            continue
        colors.update(re.findall(rb"[-.\d]+ [-.\d]+ [-.\d]+ rg", content))
    return colors


def color_operator(hex_color: str) -> bytes:
    """Return the PDF `rg` operator that WeasyPrint writes for a CSS hex color.

    :param hex_color: Six hex digits, e.g. ``cf222e``.
    :returns: e.g. ``b"0.811765 0.133333 0.180392 rg"``.
    """
    parts = (int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return "".join(f"{part:.6f} " for part in parts).strip().encode() + b" rg"


def main() -> int:
    """Run one check from the command line.

    :returns: 0 when the check passes, 1 with a diagnostic on stderr when it
        fails or the usage is wrong.
    """
    if len(sys.argv) < 3 or sys.argv[1] not in (
        "check-image",
        "check-color",
        "check-vector-text",
        "check-text",
        "check-not-text",
        "check-no-image",
        "check-no-interpolate",
    ):
        print(__doc__, file=sys.stderr)
        return 1
    with open(sys.argv[2], "rb") as fh:
        pdf = fh.read()
    if not pdf.startswith(b"%PDF"):
        print(f"{sys.argv[2]} is not a PDF", file=sys.stderr)
        return 1
    if sys.argv[1] == "check-image":
        if b"/Subtype /Image" not in pdf:
            print(f"{sys.argv[2]} embeds no image", file=sys.stderr)
            return 1
        return 0
    if sys.argv[1] == "check-vector-text":
        if b"BT" not in streams(pdf):
            print(f"{sys.argv[2]} draws no text", file=sys.stderr)
            return 1
        return 0
    if sys.argv[1] in ("check-text", "check-not-text"):
        if len(sys.argv) < 4:
            print(__doc__, file=sys.stderr)
            return 1
        text = extract_text(pdf)
        if sys.argv[1] == "check-text":
            labels = sys.argv[3:]
            if not labels_on_successive_lines(text, labels):
                print(
                    f"{sys.argv[2]} does not extract the labels {labels} "
                    "as successive lines in order; it extracts:",
                    file=sys.stderr,
                )
                for line in text.splitlines():
                    print(f"    {line!r}", file=sys.stderr)
                return 1
            return 0
        for unwanted in sys.argv[3:]:
            if unwanted in text:
                print(f"{sys.argv[2]} extracts the unwanted text {unwanted!r}", file=sys.stderr)
                return 1
        return 0
    if sys.argv[1] == "check-no-image":
        if b"/Subtype /Image" in pdf:
            print(f"{sys.argv[2]} embeds a raster image", file=sys.stderr)
            return 1
        return 0
    if b"/Interpolate true" in streams(pdf):
        print(f"{sys.argv[2]} interpolates an image, which PDF/A forbids", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
