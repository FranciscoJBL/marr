"""Widths and Unicode fallback for the standard-library solution writer."""

from functools import cache
from pathlib import Path
from struct import unpack_from


# Standard PDF advances in thousandths of an em, in WinAnsi order from byte 32.
WIDTHS = (
    (  # Helvetica
        278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
        556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
        1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
        667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
        333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
        556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 350,
        556, 350, 222, 556, 333, 1000, 556, 556, 333, 1000, 667, 333, 1000, 350, 611, 350,
        350, 222, 222, 333, 333, 350, 556, 1000, 333, 1000, 500, 333, 944, 350, 500, 667,
        278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333,
        400, 584, 333, 333, 333, 556, 537, 278, 333, 333, 365, 556, 834, 834, 834, 611,
        667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278,
        722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611,
        556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278,
        556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500,
    ),
    (  # Helvetica-Bold
        278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278,
        556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611,
        975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
        667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556,
        333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
        611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584, 350,
        556, 350, 278, 556, 500, 1000, 556, 556, 333, 1000, 667, 333, 1000, 350, 611, 350,
        350, 278, 278, 500, 500, 350, 556, 1000, 333, 1000, 556, 333, 944, 350, 500, 667,
        278, 333, 556, 556, 556, 556, 280, 556, 333, 737, 370, 556, 584, 333, 737, 333,
        400, 584, 333, 333, 333, 611, 556, 278, 333, 333, 365, 556, 834, 834, 834, 611,
        722, 722, 722, 722, 722, 722, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278,
        722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611,
        556, 556, 556, 556, 556, 556, 889, 556, 556, 556, 556, 556, 278, 278, 278, 278,
        611, 611, 611, 611, 611, 611, 611, 584, 611, 611, 611, 611, 611, 556, 611, 556,
    ),
    (  # Times-Bold
        250, 333, 555, 500, 500, 1000, 833, 278, 333, 333, 500, 570, 250, 333, 250, 278,
        500, 500, 500, 500, 500, 500, 500, 500, 500, 500, 333, 333, 570, 570, 570, 500,
        930, 722, 667, 722, 722, 667, 611, 778, 778, 389, 500, 778, 667, 944, 722, 778,
        611, 778, 722, 556, 667, 722, 722, 1000, 722, 722, 667, 333, 278, 333, 581, 500,
        333, 500, 556, 444, 556, 444, 333, 500, 556, 278, 333, 556, 278, 833, 556, 500,
        556, 556, 444, 389, 333, 556, 500, 722, 500, 500, 444, 394, 220, 394, 520, 350,
        500, 350, 333, 500, 500, 1000, 500, 500, 333, 1000, 556, 333, 1000, 350, 667, 350,
        350, 333, 333, 500, 500, 350, 500, 1000, 333, 1000, 389, 333, 722, 350, 444, 722,
        250, 333, 500, 500, 500, 500, 220, 500, 333, 747, 300, 500, 570, 333, 747, 333,
        400, 570, 300, 300, 333, 556, 540, 250, 333, 300, 330, 500, 750, 750, 750, 500,
        722, 722, 722, 722, 722, 722, 1000, 722, 667, 667, 667, 667, 389, 389, 389, 389,
        722, 722, 778, 778, 778, 778, 778, 570, 778, 722, 722, 722, 722, 722, 611, 556,
        500, 500, 500, 500, 500, 500, 722, 444, 444, 444, 444, 444, 278, 278, 278, 278,
        500, 556, 500, 500, 500, 500, 500, 570, 500, 556, 556, 556, 556, 500, 556, 500,
    ),
    (600,) * 224,  # Courier
)
WINANSI = {bytes([i]).decode("cp1252", "ignore"): i-32 for i in range(32, 256) if i != 127}


@cache
def fallback():
    """Read only the pinned, unmodified DejaVu face. No host or report fonts."""
    data = (Path(__file__).parent / "fonts" / "DejaVuSans.ttf").read_bytes()

    def read(fmt, offset):
        return unpack_from(">" + fmt, data, offset)

    tables = dict(read("4s4xI", 12 + 16*i) for i in range(read("H", 4)[0]))
    em, = read("H", tables[b"head"] + 18)
    metrics, = read("H", tables[b"hhea"] + 34)
    cmap = tables[b"cmap"]
    # Unicode full repertoire, format 12. CID = glyph index for this face.
    subtables = dict((record[:2], record[2]) for record in
                     (read("HHI", cmap+4+8*i) for i in range(read("H", cmap+2)[0])))
    start = cmap + subtables[3, 10]
    mapping = {}
    for i in range(read("I", start+12)[0]):
        first, last, glyph = read("III", start+16+12*i)
        for code in range(first, last+1):
            index = glyph + code-first
            advance, = read("H", tables[b"hmtx"] + 4*min(index, metrics-1))
            mapping[chr(code)] = index, round(1000*advance/em)
    return data, mapping


def printable(value):
    """Preserve unsupported code points visibly, with no invisible replacement glyphs."""
    if all(c in WINANSI for c in value):
        return value
    glyphs = fallback()[1]
    return "".join(c if c in WINANSI or c in glyphs else ascii(c)[1:-1] for c in value)


def advance(c, font):
    if c in WINANSI:
        return WIDTHS[font-1][WINANSI[c]]
    return fallback()[1][c][1]


def measure(value, size, font=1):
    return sum(advance(c, font) for c in value) * size / 1000


def embed(objects, used):
    """Append the Unicode font and its reverse text map. Sort for byte-stable output."""
    data, mapping = fallback()
    entries = sorted((mapping[c][0], mapping[c][1], c.encode("utf-16-be").hex()) for c in used)
    widths = " ".join(f"{index} [{width}]" for index, width, _ in entries)
    cmap = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
            "/CMapName /DejaVuSans-UCS def", "/CMapType 2 def", "1 begincodespacerange",
            "<0000> <FFFF>", "endcodespacerange"]
    for offset in range(0, len(entries), 100):
        group = entries[offset:offset+100]
        cmap.append(f"{len(group)} beginbfchar")
        cmap.extend(f"<{index:04x}> <{code}>" for index, _, code in group)
        cmap.append("endbfchar")
    cmap.extend(("endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"))
    raw = "\n".join(cmap).encode()
    objects.append(b"<< /Length %d >>\nstream\n" % len(raw) + raw + b"\nendstream")
    reverse = len(objects)
    objects.append(b"<< /Length %d /Length1 %d >>\nstream\n" % (len(data), len(data)) + data + b"\nendstream")
    objects.append((f"<< /Type /FontDescriptor /FontName /DejaVuSans /FontFile2 {len(objects)} 0 R "
                    "/Flags 4 /FontBBox [-1021 -463 1794 1233] /ItalicAngle 0 "
                    "/Ascent 928 /Descent -236 /CapHeight 729 /StemV 80 >>").encode())
    objects.append((f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /DejaVuSans /W [{widths}] "
                    f"/FontDescriptor {len(objects)} 0 R /CIDToGIDMap /Identity "
                    "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>").encode())
    objects.append((f"<< /Type /Font /Subtype /Type0 /BaseFont /DejaVuSans /Encoding /Identity-H "
                    f"/DescendantFonts [{len(objects)} 0 R] /ToUnicode {reverse} 0 R >>").encode())
    return f"/F5 {len(objects)} 0 R"
