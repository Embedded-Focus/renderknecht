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
- `check-text` extracts the text of the PDF in reading order (content
  streams, form XObjects included, decoded through the ToUnicode CMaps
  of the fonts in use) and asserts that the given string appears in it.
  This is the label check of the Mermaid smoke: the extractor must
  return the drawn label, in the drawn order, which a character-set
  comparison cannot prove.
- `check-not-text` is the negative control: it asserts that the given
  string does not appear in the extracted text. The Mermaid smoke runs
  it with the reversed labels of the positive case.
- `check-no-image` asserts that the PDF embeds no raster image XObject.
  On a Mermaid-only document this proves the vector SVG path served the
  diagram instead of the PNG fallback.
- `check-no-interpolate` asserts that no image XObject carries
  `/Interpolate true`, which PDF/A forbids (ISO 19005, 6.2.8).

Usage:

    python3 pdf_checks.py check-image FILE
    python3 pdf_checks.py check-color FILE RRGGBB [RRGGBB...]
    python3 pdf_checks.py check-vector-text FILE
    python3 pdf_checks.py check-text FILE TEXT
    python3 pdf_checks.py check-not-text FILE TEXT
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
    for _, stream in _objects(pdf).values():
        if stream is not None:
            chunks.append(stream)
    return b"\n".join(chunks)


#: One indirect object: `num -> (dictionary bytes, decompressed stream or
#: None)`. The head is everything before `stream` (or `endobj` for
#: stream-less objects), so a check can read the dictionary entries.
_PdfObjects = dict[int, tuple[bytes, bytes | None]]


def _objects(pdf: bytes) -> _PdfObjects:
    """Split a PDF into its indirect objects.

    The parser is a pragmatic reader for the smoke renders, not a general
    PDF parser: it walks each dictionary to its matching ``>>`` (the
    dictionaries nest, for example a form XObject's ``/Group``), sizes
    every stream by its ``/Length`` entry, which WeasyPrint writes as a
    direct number, so binary stream data cannot hide an ``endobj`` from
    it. Dictionaries travel in compressed object streams (``/ObjStm``),
    which this parser opens and registers under their object numbers.

    :param pdf: The PDF file content.
    :returns: Map from object number to dictionary bytes and stream.
    """
    objects: _PdfObjects = {}
    for match in re.finditer(rb"(\d+) 0 obj\s*<<", pdf):
        number = int(match.group(1))
        head_start = match.end() - 2
        head_end = _dict_end(pdf, head_start)
        if head_end is None:
            continue
        head = pdf[head_start:head_end]
        length = re.search(rb"/Length\s+(\d+)\b", head)
        if length is None:
            objects[number] = (head, None)
            continue
        start = pdf.find(b"stream", head_end)
        if start == -1:
            objects[number] = (head, None)
            continue
        start += len(b"stream")
        if pdf[start : start + 2] == b"\r\n":
            start += 2
        elif pdf[start : start + 1] == b"\n":
            start += 1
        stream = _flate(pdf[start : start + int(length.group(1))])
        objects[number] = (head, stream)
        if b"/ObjStm" in head:
            _open_object_stream(objects, head, stream)
    return objects


def _dict_end(pdf: bytes, start: int) -> int | None:
    """Return the index after the ``>>`` that closes the dict at `start`.

    Counts the ``<<`` and ``>>`` tokens from `start`, so nested
    dictionaries stay inside the head. Literal strings inside a dictionary
    are not scanned for the tokens; the smoke renders carry none.

    :param pdf: The PDF file content.
    :param start: Index of the opening ``<<``.
    :returns: Index just after the closing ``>>``, or None when the file
        ends inside the dictionary.
    """
    depth = 0
    index = start
    while index < len(pdf) - 1:
        two = pdf[index : index + 2]
        if two == b"<<":
            depth += 1
            index += 2
        elif two == b">>":
            depth -= 1
            index += 2
            if depth == 0:
                return index
        else:
            index += 1
    return None


def _open_object_stream(objects: _PdfObjects, head: bytes, stream: bytes) -> None:
    """Register the dictionaries that one object stream carries.

    An object stream packs non-stream objects: an integer header of
    object-number/offset pairs, then the bodies back to back. The offsets
    count from the ``/First`` entry of the stream dictionary. A PDF never
    stores a stream inside an object stream, so the entries fill only
    dictionary slots of the map.

    :param objects: The object map to fill.
    :param head: The object stream's dictionary.
    :param stream: The decompressed object stream body.
    """
    count = re.search(rb"/N\s+(\d+)", head)
    first = re.search(rb"/First\s+(\d+)", head)
    if count is None or first is None:
        return
    tokens = stream[: int(first.group(1))].split()
    pairs = [(int(tokens[i]), int(tokens[i + 1])) for i in range(0, 2 * int(count.group(1)), 2)]
    base = int(first.group(1))
    for index, (number, offset) in enumerate(pairs):
        end = base + pairs[index + 1][1] if index + 1 < len(pairs) else len(stream)
        objects.setdefault(number, (stream[base + offset : end].strip(), None))


def _flate(data: bytes) -> bytes:
    """Decompress one stream body, or return it unchanged.

    :param data: The raw stream body.
    :returns: The decompressed bytes when they are Flate data, else the
        input.
    """
    try:
        return zlib.decompress(data)
    except zlib.error:
        return data


def _codespace_width(cmap: str) -> int:
    """Return the code width in bytes, from the CMap's codespace range.

    :param cmap: The decoded CMap stream.
    :returns: Bytes per code, e.g. 2 for WeasyPrint's ``<0000> <ffff>``.
        Defaults to 1 when the CMap names no range.
    """
    match = re.search(r"begincodespacerange\s*<([0-9A-Fa-f]+)>", cmap)
    return len(match.group(1)) // 2 if match else 1


def _cmap_mapping(cmap: str) -> dict[int, str]:
    """Parse one ToUnicode CMap into a code-to-string map.

    Reads `bfchar` entries and both `bfrange` forms: a destination array
    and a base code that the source range counts up through.

    :param cmap: The decoded CMap stream.
    :returns: Map from each source code to its Unicode string.
    """
    mapping: dict[int, str] = {}
    for block in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.DOTALL):
        for source, destination in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            mapping[int(source, 16)] = _utf16be(destination)
    for block in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.DOTALL):
        for low, high, tail in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]+>|\[.*?\])",
            block,
            re.DOTALL,
        ):
            start, end = int(low, 16), int(high, 16)
            if tail.startswith("["):
                for offset, destination in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", tail)):
                    mapping[start + offset] = _utf16be(destination)
            else:
                base = int(tail[1:-1], 16)
                for code in range(start, end + 1):
                    mapping[code] = chr(base + code - start)
    return mapping


def _utf16be(hex_digits: str) -> str:
    """Decode one UTF-16BE hex string, e.g. ``0053004D``, into text.

    :param hex_digits: Hex digits, even length.
    :returns: The decoded string, or an empty string when the entry is
        malformed, so one broken CMap line cannot fail the check.
    """
    try:
        return bytes.fromhex(hex_digits).decode("utf-16-be")
    except (ValueError, UnicodeDecodeError):
        return ""


def _unescape_pdf_string(literal: str) -> bytes:
    """Decode one PDF literal string body into its raw bytes.

    Handles the escapes of PDF string syntax; the smoke renders do not
    carry unbalanced parentheses, because WeasyPrint escapes them.

    :param literal: The string body between the parentheses.
    :returns: The raw byte values the string denotes.
    """
    escapes = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "(": "(", ")": ")", "\\": "\\"}
    out = bytearray()
    index = 0
    while index < len(literal):
        character = literal[index]
        if character == "\\" and index + 1 < len(literal):
            index += 1
            next_character = literal[index]
            if next_character in escapes:
                out += escapes[next_character].encode("latin1")
                index += 1
            elif next_character.isdigit():
                octal = literal[index : index + 3]
                digits = len(octal) - len(octal.lstrip("01234567")) or 1
                out.append(int(octal[:digits], 8) & 0xFF)
                index += digits
            else:
                index += 1
        else:
            out += character.encode("latin1")
            index += 1
    return bytes(out)


def _decode_codes(raw: bytes, mapping: dict[int, str], width: int) -> str:
    """Decode one string's byte codes through a font's CMap.

    :param raw: The string bytes, one or more codes back to back.
    :param mapping: The code-to-string map of the active font.
    :param width: Bytes per code.
    :returns: The decoded text. Codes without a mapping contribute
        nothing, so a subset font cannot garble the order.
    """
    if not mapping:
        return ""
    out = []
    for index in range(0, len(raw) - width + 1, width):
        code = int.from_bytes(raw[index : index + width], "big")
        out.append(mapping.get(code, ""))
    return "".join(out)


#: One text-showing or resource-selecting operator of a content stream.
_TOKEN = re.compile(
    r"/(\S+)\s+[\d.]+\s+Tf"  # 1: font name
    r"|/\S+\s+(?:[\d.]+|true|false)\s+gs"  # graphics state (skip)
    r"|\[([^\\\]]*(?:\\.[^\\\]]*)*)\]\s*TJ"  # 2: TJ array body
    r"|\(((?:[^()\\]|\\.)*)\)\s*Tj"  # 3: literal string Tj
    r"|<([0-9A-Fa-f\s]*)>\s*Tj"  # 4: hex string Tj
    r"|/(\S+)\s+Do"  # 5: XObject by name
)


def _extract_from_stream(
    content: str,
    fonts: dict[str, int],
    xobjects: dict[str, int],
    objects: _PdfObjects,
    cmaps: dict[int, dict[int, str]],
    widths: dict[int, int],
    visited: set[int],
) -> str:
    """Walk one content stream and return its text in drawing order.

    Follows `Do` invocations into form XObjects at the position where the
    document draws them, so the output order matches the drawing order.

    :param content: The content stream, latin-1 decoded.
    :param fonts: Font resource name to font object number.
    :param xobjects: XObject resource name to object number.
    :param objects: All objects of the PDF.
    :param cmaps: Cache of the parsed ToUnicode maps by font object.
    :param widths: Cache of the code widths by font object.
    :param visited: Form XObjects already drawn, against reference cycles.
    :returns: The text of the stream and every form XObject it draws.
    """
    out: list[str] = []
    mapping: dict[int, str] | None = None
    width = 1
    for match in _TOKEN.finditer(content):
        font_name, tj_body, literal, hex_body, xobject_name = match.groups()
        if font_name is not None:
            font_object = fonts.get(font_name)
            if font_object is None:
                mapping = None
                continue
            if font_object not in cmaps:
                _load_font(objects, font_object, cmaps, widths)
            mapping = cmaps.get(font_object)
            width = widths.get(font_object, 1)
        elif tj_body is not None:
            if mapping is None:
                continue
            for string_match in re.finditer(r"<([0-9A-Fa-f\s]*)>|\(((?:[^()\\]|\\.)*)\)", tj_body):
                if string_match.group(1) is not None:
                    raw = bytes.fromhex(re.sub(r"\s", "", string_match.group(1)) or "00")
                    out.append(_decode_codes(raw, mapping, width))
                else:
                    out.append(_decode_codes(_unescape_pdf_string(string_match.group(2)), mapping, width))
        elif literal is not None:
            if mapping is None:
                continue
            out.append(_decode_codes(_unescape_pdf_string(literal), mapping, width))
        elif hex_body is not None:
            if mapping is None:
                continue
            raw = bytes.fromhex(re.sub(r"\s", "", hex_body) or "00")
            out.append(_decode_codes(raw, mapping, width))
        elif xobject_name is not None:
            xobject = xobjects.get(xobject_name)
            if xobject is None or xobject in visited:
                continue
            head, stream = objects.get(xobject, (b"", None))
            if stream is None or b"/Form" not in head:
                continue
            visited.add(xobject)
            inner_fonts, inner_xobjects = _named_resources(objects, head)
            out.append(
                _extract_from_stream(
                    stream.decode("latin1"), inner_fonts, inner_xobjects, objects, cmaps, widths, visited
                )
            )
    return "".join(out)


def _load_font(
    objects: _PdfObjects, font_object: int, cmaps: dict[int, dict[int, str]], widths: dict[int, int]
) -> None:
    """Parse one font's ToUnicode CMap into the caches.

    :param objects: All objects of the PDF.
    :param font_object: Object number of the font dictionary.
    :param cmaps: Cache to fill with the code-to-string map.
    :param widths: Cache to fill with the code width in bytes.
    """
    head, _ = objects.get(font_object, (b"", None))
    ref = re.search(rb"/ToUnicode\s+(\d+) 0 R", head)
    if ref is None:
        cmaps[font_object] = {}
        widths[font_object] = 1
        return
    _, stream = objects.get(int(ref.group(1)), (b"", None))
    if stream is None:
        cmaps[font_object] = {}
        widths[font_object] = 1
        return
    cmap = stream.decode("latin1")
    cmaps[font_object] = _cmap_mapping(cmap)
    widths[font_object] = _codespace_width(cmap)


def _named_resources(objects: _PdfObjects, head: bytes) -> tuple[dict[str, int], dict[str, int]]:
    """Return the font and XObject names that one dictionary's resources name.

    Resolves an inline ``/Resources << ... >>`` and a ``/Resources R 0 R``
    reference alike, and follows the ``/Font`` and ``/XObject`` entries
    whether they are references or inline dictionaries. The inline
    dictionaries nest, so their extent comes from :func:`_dict_end`.

    :param objects: All objects of the PDF.
    :param head: The dictionary bytes that carry (or reference) resources.
    :returns: Font name to object number, XObject name to object number.
    """
    fonts: dict[str, int] = {}
    xobjects: dict[str, int] = {}
    resources = re.search(rb"/Resources\s+(\d+) 0 R", head)
    if resources is not None:
        resources_head, _ = objects.get(int(resources.group(1)), (b"", None))
    else:
        inline = re.search(rb"/Resources\s*<<", head)
        if inline is None:
            return fonts, xobjects
        end = _dict_end(head, inline.end() - 2)
        resources_head = head[inline.end() - 2 : end] if end is not None else b""
    for name, target in ((r"Font", fonts), (r"XObject", xobjects)):
        section = re.search(rf"/{name}\s+(\d+) 0 R|/{name}\s*<<".encode(), resources_head)
        if section is None:
            continue
        ref = section.group(1)
        if ref is not None:
            entries_head, _ = objects.get(int(ref), (b"", None))
            entries = entries_head
        else:
            end = _dict_end(resources_head, section.end() - 2)
            entries = resources_head[section.end() - 2 : end] if end is not None else b""
        for resource_name, object_number in re.findall(rb"/(\S+)\s+(\d+) 0 R", entries):
            target[resource_name.decode("latin1")] = int(object_number)
    return fonts, xobjects


def extract_text(pdf: bytes) -> str:
    """Extract the text of a PDF in drawing order.

    A pragmatic extractor for the smoke renders: it walks the content
    stream of every page, follows `Do` operators into form XObjects, and
    decodes each shown string through the ToUnicode CMap of the font
    active at that point. Text inside nested XObjects comes out where the
    drawing draws it, so a label's characters appear in the drawn order
    and a reversed label does not pass for the real one.

    The reader understands the forms WeasyPrint writes: Type0 fonts with
    Identity-H (two-byte codes), literal and hex strings, TJ arrays with
    positioning numbers, and form XObjects with their own resources.

    :param pdf: The PDF file content.
    :returns: The extracted text.
    """
    objects = _objects(pdf)
    cmaps: dict[int, dict[int, str]] = {}
    widths: dict[int, int] = {}
    out: list[str] = []
    for number in sorted(objects):
        head, _ = objects[number]
        if b"/Type /Page" not in head or b"/Contents" not in head:
            continue
        fonts, xobjects = _named_resources(objects, head)
        visited = {number}
        contents = re.search(rb"/Contents\s+(\d+ 0 R|\[[^\]]*\])", head)
        if contents is None:
            continue
        for ref in re.findall(rb"(\d+) 0 R", contents.group(1)):
            _, stream = objects.get(int(ref), (b"", None))
            if stream is None:
                continue
            out.append(
                _extract_from_stream(
                    stream.decode("latin1"), fonts, xobjects, objects, cmaps, widths, visited
                )
            )
    return "".join(out)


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
        if len(sys.argv) != 4:
            print(__doc__, file=sys.stderr)
            return 1
        text = extract_text(pdf)
        present = sys.argv[3] in text
        if sys.argv[1] == "check-text" and not present:
            print(f"{sys.argv[2]} does not extract the text {sys.argv[3]!r}", file=sys.stderr)
            return 1
        if sys.argv[1] == "check-not-text" and present:
            print(f"{sys.argv[2]} extracts the unwanted text {sys.argv[3]!r}", file=sys.stderr)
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
