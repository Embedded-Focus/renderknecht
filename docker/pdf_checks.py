"""Checks for the PDF smoke renders of the image build.

The build renders small documents and verifies the result by looking into
the PDF itself, not only at its header or size:

- `check-image` asserts that at least one image XObject is embedded. This
  proves that an image reference survived the render; a PDF header alone
  does not.
- `check-color` asserts that the given CSS hex colors are used as fill
  colors in the text and vector content. WeasyPrint writes the `rg` color
  operator components with six decimals, which is what this script compares
  against. This proves, for example, that code tokens are colored at all
  and that two token classes get different colors.

Usage:

    python3 pdf_checks.py check-image FILE
    python3 pdf_checks.py check-color FILE RRGGBB [RRGGBB...]
"""

import re
import sys
import zlib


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
    if len(sys.argv) < 3 or sys.argv[1] not in ("check-image", "check-color"):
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
    colors = fill_colors(pdf)
    for hex_color in sys.argv[3:]:
        if color_operator(hex_color) not in colors:
            print(f"{sys.argv[2]} never draws with color #{hex_color}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
