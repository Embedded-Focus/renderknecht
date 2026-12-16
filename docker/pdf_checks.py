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
- `check-vector-text` asserts that the content streams draw text. This
  proves that a vector diagram's labels survived into the PDF; a diagram
  that lost its labels still produces a valid PDF of the same size. Run
  it on a Mermaid-only document, so the text can only come from the
  diagram.
- `check-diagram-text` asserts that every character of the given word
  appears in a ToUnicode CMap of the PDF, so the label text is not only
  drawn but also extractable. The CMaps map each glyph on its own, in
  glyph order rather than text order, so the check compares character
  sets, not substrings.
- `check-no-image` asserts that the PDF embeds no raster image XObject.
  On a Mermaid-only document this proves the vector SVG path served the
  diagram instead of the PNG fallback.
- `check-no-interpolate` asserts that no image XObject carries
  `/Interpolate true`, which PDF/A forbids (ISO 19005, 6.2.8).

Usage:

    python3 pdf_checks.py check-image FILE
    python3 pdf_checks.py check-color FILE RRGGBB [RRGGBB...]
    python3 pdf_checks.py check-vector-text FILE
    python3 pdf_checks.py check-diagram-text FILE TEXT
    python3 pdf_checks.py check-no-image FILE
    python3 pdf_checks.py check-no-interpolate FILE
"""

import re
import sys
import zlib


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


def to_unicode_characters(pdf: bytes) -> set[str]:
    """Return the characters that the PDF's ToUnicode CMaps map glyphs to.

    A ToUnicode CMap maps each glyph of an embedded font to its Unicode
    string, one ``bfchar`` or ``bfrange`` entry per run of codes. The
    entries appear in glyph order, which is not the reading order of the
    text, so a caller compares character sets and not substrings.

    :param pdf: The PDF file content.
    :returns: Every character that at least one CMap maps to.
    """
    characters: set[str] = set()
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            content = zlib.decompress(match.group(1))
        except zlib.error:
            # An uncompressed stream carries the bytes as they are.
            content = match.group(1)
        cmap = content.decode("latin1")
        # bfchar: one source code and one UTF-16BE destination string.
        for block in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.DOTALL):
            for destination in re.findall(r"<[0-9A-Fa-f]+>\s*<([0-9A-Fa-f]+)>", block):
                characters.update(_decode_utf16be(destination))
        # bfrange: a code range and either one destination code that the
        # range counts up from, or a list of destination strings.
        for block in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.DOTALL):
            for _low, _high, tail in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]+>|\[.*?\])",
                block,
                re.DOTALL,
            ):
                if tail.startswith("["):
                    for destination in re.findall(r"<([0-9A-Fa-f]+)>", tail):
                        characters.update(_decode_utf16be(destination))
                else:
                    characters.update(_decode_utf16be(tail[1:-1]))
    return characters


def _decode_utf16be(hex_digits: str) -> set[str]:
    """Decode one UTF-16BE hex string, e.g. ``0053004D``, into characters.

    :param hex_digits: Hex digits, even length.
    :returns: The decoded characters. A malformed string decodes to an
        empty set, so one broken entry cannot fail the check.
    """
    try:
        return set(bytes.fromhex(hex_digits).decode("utf-16-be"))
    except (ValueError, UnicodeDecodeError):
        return set()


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
        "check-diagram-text",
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
    if sys.argv[1] == "check-diagram-text":
        if len(sys.argv) != 4:
            print(__doc__, file=sys.stderr)
            return 1
        characters = to_unicode_characters(pdf)
        missing = sorted(set(sys.argv[3]) - characters)
        if missing:
            quoted = ", ".join(repr(character) for character in missing)
            print(f"{sys.argv[2]} maps no glyph to: {quoted}", file=sys.stderr)
            return 1
        return 0
    if sys.argv[1] == "check-no-image":
        if b"/Subtype /Image" in pdf:
            print(f"{sys.argv[2]} embeds a raster image", file=sys.stderr)
            return 1
        return 0
    if sys.argv[1] == "check-no-interpolate":
        if b"/Interpolate true" in streams(pdf):
            print(f"{sys.argv[2]} interpolates an image, which PDF/A forbids", file=sys.stderr)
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
