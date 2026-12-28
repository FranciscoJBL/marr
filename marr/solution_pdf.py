"""Small text/vector PDF writer for the offline, standard-library-only installation."""

import re

# Standard PDF faces. Use lossless escapes for characters outside WinAnsi.
FONTS = ("Helvetica", "Helvetica-Bold", "Times-Bold", "Courier")
INK, TEXT, SEA = ".06 .17 .23", ".19 .28 .36", "0 .41 .36"
RULE, MINT, PAPER = ".84 .9 .91", ".9 .97 .94", ".95 .97 .98"
LEFT, WIDTH, BOTTOM = 46, 503, 777


def pack(pages):
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    fonts = []
    for i, name in enumerate(FONTS, 1):
        objects.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>".encode())
        fonts.append(f"/F{i} {len(objects)} 0 R")
    refs = []
    for page in pages:
        stream = "\n".join(page).encode("cp1252")
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {len(objects)} 0 R "
                       f"/Resources << /Font << {' '.join(fonts)} >> >> >>".encode())
        refs.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Count {len(refs)} /Kids [{' '.join(refs)}] >>".encode()
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    xref = ["0000000000 65535 f "]
    for i, obj in enumerate(objects, 1):
        xref.append(f"{len(out):010d} 00000 n ")
        out.extend(b"%d 0 obj\n" % i + obj + b"\nendobj\n")
    offset = len(out)
    out.extend(f"xref\n0 {len(xref)}\n".encode() + "\n".join(xref).encode())
    out.extend(f"\ntrailer\n<< /Root 1 0 R /Size {len(xref)} >>\nstartxref\n{offset}\n%%EOF\n".encode())
    return bytes(out)


def wrap(value, size, width=WIDTH):
    """Conservative em widths for the built-in proportional faces, including long tokens."""
    def units(c):
        if c in "MW@%&" or ord(c) > 126:
            return 1.02
        if c in " ijl.,:;!|()'-":
            return .34
        if c in "tfr[]/":
            return .46
        if c in "aesvz0123456789":
            return .56
        if c in "bcdughknopqxy":
            return .62
        return .92 if c == "m" else .8
    line, used = "", 0
    limit = width / size
    for word in value.split():
        length = sum(map(units, word))
        if line and used + length + .34 > limit:
            yield line
            line, used = "", 0
        if length > limit:
            for c in word:
                if used + units(c) > limit:
                    yield line
                    line, used = "", 0
                line += c
                used += units(c)
        else:
            if line:
                line += " "
                used += .34
            line += word
            used += length
    if line:
        yield line


def pdf(content):
    pages = []
    top = BOTTOM
    escaped = False

    def rect(x, y, width, height, color):
        pages[-1].append(f"{color} rg {x} {842-y-height} {width:.2f} {height} re f")

    def text(x, y, value, font=1, size=11, color=TEXT):
        # No untrusted string may end the PDF literal or become an operator.
        literal = re.sub(r"([()\\])", r"\\\1", value)
        pages[-1].append(f"BT /F{font} {size} Tf {color} rg {x} {842-y} Td ({literal}) Tj ET")

    def room(height):
        nonlocal top
        if top + height <= BOTTOM:
            return
        pages.append([])
        rect(LEFT, 32, 5, 15, SEA)
        text(LEFT+12, 45, "MARR", 2, 15, INK)
        text(120, 45, "RESEARCH  /  SOLUTION", 2, 9, SEA)
        text(487, 45, "ACCEPTED", 2, 10, SEA)
        rect(LEFT, 59, WIDTH, 1, RULE)
        top = 77

    for kind, value in content:
        if kind == "metrics":
            room(76)
            rect(LEFT, top, WIDTH, 60, MINT)
            for i, (label, amount) in enumerate(value):
                x = LEFT + 14 + i*167
                text(x, top+19, label, 2, 10)
                text(x, top+45, f"{amount:,}", 2, 21, SEA)
            top += 69
            continue
        if kind == "chart":
            title, limit, rows = value
            room(46 + 17*len(rows))
            text(LEFT, top+16, title, 2, 12, SEA)
            top += 25
            for label, amount in rows:
                text(LEFT, top+11, label, 1, 10)
                rect(100, top+5, 372, 6, RULE)
                rect(100, top+5, 372*amount/limit, 6, SEA)
                text(487, top+11, f"{amount:,}", 2, 10)
                top += 17
            top += 10
            continue
        if kind == "section":
            key, title = value
            if key == "executive":
                room(100)
                text(LEFT, top+13, title.upper(), 2, 11, SEA)
                top += 24
            else:
                # Keep short methods together instead of stranding a few lines on a new page.
                room(320 if key == "method" else 115)
                if top > 77:
                    rect(LEFT, top+7, WIDTH, 1, RULE)
                    top += 19
                text(LEFT, top+21, title, 3, 22, INK)
                top += 32
            continue
        safe = value.encode("cp1252", "backslashreplace").decode("cp1252")
        escaped |= safe != value
        if kind == "code":
            room(min(10, safe.count("\n")+1) * 15)
            for row in safe.split("\n"):
                for start in range(0, len(row), 84):
                    room(15)
                    rect(LEFT, top, WIDTH, 15, PAPER)
                    text(LEFT+10, top+11, row[start:start+84], 4, 9.4)
                    top += 15
            top += 9
            continue
        font, size, step, color = {"title": (3, 27, 32, INK), "lead": (1, 14, 19, INK),
                                   "label": (2, 12, 18, SEA), "text": (1, 11, 15, TEXT)}[kind]
        lines = list(wrap(safe, size))
        room(step*min(len(lines), 3) + (50 if kind == "label" else 0))
        for line in lines:
            room(step)
            text(LEFT, top+size, line, font, size, color)
            top += step
        top += 3 if kind == "label" else 9
    for i, page in enumerate(pages, 1):
        note = "Open solution.html for original Unicode text." if escaped else "MARR    /    Independent review"
        page.append(f"{RULE} rg {LEFT} 47 {WIDTH} 1 re f")
        page.append(f"BT /F1 9 Tf {TEXT} rg {LEFT} 29 Td ({note}) Tj ET")
        page.append(f"BT /F2 9 Tf {SEA} rg 502 29 Td ({i} / {len(pages)}) Tj ET")
    return pack(pages)
