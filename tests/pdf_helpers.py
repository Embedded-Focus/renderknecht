"""Helpers for tests that inspect rendered PDF and PNG bytes."""

import re
import struct
import zlib


def tiny_png(color: tuple[int, int, int] = (57, 92, 107)) -> bytes:
    """Build a minimal valid 8x8 RGB PNG without an image library.

    :param color: The fill color of every pixel.
    :returns: The PNG file content.
    """

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(color) * 8 for _ in range(8))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def pdf_decompressed_text(pdf: bytes) -> str:
    """Return the document bytes and every decompressed stream as text.

    WeasyPrint packs the info dictionary into a compressed object stream,
    so a raw byte scan misses the `/Title` and `/Author` entries. This
    helper joins the raw bytes with every successfully decompressed
    stream, so a test can assert on the metadata entries directly.

    :param pdf: The PDF file content.
    :returns: The raw bytes plus each decompressed stream, latin-1 decoded.
    """
    chunks = [pdf]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            chunks.append(zlib.decompress(match.group(1)))
        except zlib.error:
            continue
    return "\n".join(chunk.decode("latin1") for chunk in chunks)


def pdf_fill_colors(pdf: bytes) -> set[bytes]:
    """Return the RGB fill colors that the PDF uses to draw text.

    Decompresses the Flate content streams and collects the PDF `rg` fill
    color operators. WeasyPrint writes the components with six decimals, so
    the result is comparable to the color computed from a CSS hex value.

    :param pdf: The PDF file content.
    :returns: The distinct `rg` operators, e.g.
        ``b"0.811765 0.133333 0.180392 rg"``.
    """
    colors: set[bytes] = set()
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            content = zlib.decompress(match.group(1))
        except zlib.error:
            continue
        colors.update(re.findall(rb"[-.\d]+ [-.\d]+ [-.\d]+ rg", content))
    return colors


def pdf_stroke_colors(pdf: bytes) -> set[bytes]:
    """Return the RGB stroke colors that the PDF uses to draw vector paths.

    Works like :func:`pdf_fill_colors`, but collects the `RG` stroke color
    operators. A stroked SVG logo leaves its stroke color here, so a test
    can prove the artwork was drawn as vector paths.

    :param pdf: The PDF file content.
    :returns: The distinct `RG` operators, e.g.
        ``b"1.000000 0.435294 0.392157 RG"``.
    """
    colors: set[bytes] = set()
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            content = zlib.decompress(match.group(1))
        except zlib.error:
            continue
        colors.update(re.findall(rb"[-.\d]+ [-.\d]+ [-.\d]+ RG", content))
    return colors


def css_stroke_color(color: tuple[int, int, int]) -> bytes:
    """Return a hex color as the six-decimal `RG` operator WeasyPrint writes.

    :param color: The RGB components, each 0 to 255.
    :returns: e.g. ``b"1.000000 0.435294 0.392157"`` for ``#ff6f64``.
    """
    return "".join(f"{part / 255:.6f} " for part in color).strip().encode()


def css_color(color: tuple[int, int, int]) -> bytes:
    """Return a hex color as the six-decimal `rg` operator WeasyPrint writes.

    :param color: The RGB components, each 0 to 255.
    :returns: e.g. ``b"0.811765 0.133333 0.180392"`` for ``#cf222e``.
    """
    return "".join(f"{part / 255:.6f} " for part in color).strip().encode()
