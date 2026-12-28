"""Small text/vector PDF writer for the offline, standard-library-only installation."""

from itertools import groupby
import re

from .pdf_fonts import WINANSI, advance, embed, fallback, measure, printable

FONTS = ("Helvetica", "Helvetica-Bold", "Times-Bold", "Courier")
INK, TEXT, SEA = ".06 .17 .23", ".19 .28 .36", "0 .41 .36"
RULE, MINT, PAPER = ".84 .9 .91", ".9 .97 .94", ".95 .97 .98"
LEFT, WIDTH, BOTTOM = 46, 503, 777


def pack(pages, used=()):
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    fonts = []
    for i, name in enumerate(FONTS, 1):
        objects.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>".encode())
        fonts.append(f"/F{i} {len(objects)} 0 R")
    if used:
        fonts.append(embed(objects, used))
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


def wrap(value, size, width=WIDTH, font=1, *, code=False):
    """Break prose at word boundaries and preserve every character of code lines."""
    line, used = "", 0
    gap = advance(" ", font)
    for word in ([value] if code else value.split()):
        length = sum(advance(c, font) for c in word)
        if line and (used + gap + length)*size > width*1000:
            yield line
            line, used = "", 0
        if length*size > width*1000:
            for c in word:
                step = advance(c, font)
                if line and (used + step)*size > width*1000:
                    yield line
                    line, used = "", 0
                line += c
                used += step
        else:
            if line:
                line += " "
                used += gap
            line += word
            used += length
    if line or code:
        yield line


def pdf(content):
    pages = []
    top = BOTTOM
    escaped = False
    used = set()

    def safe(value):
        nonlocal escaped
        cleaned = printable(value)
        escaped |= cleaned != value
        return cleaned

    def rect(x, y, width, height, color):
        pages[-1].append(f"{color} rg {x} {842-y-height} {width:.2f} {height} re f")

    def text(x, y, value, font=1, size=11, color=TEXT):
        # Only escaped literals and hexadecimal glyph IDs enter the text operators.
        spans = []
        for ansi, chars in groupby(value, key=WINANSI.__contains__):
            run = "".join(chars)
            if ansi:
                literal = re.sub(r"([()\\])", r"\\\1", run)
                spans.append((font, f"({literal})"))
            else:
                used.update(run)
                glyphs = fallback()[1]
                spans.append((5, "<" + "".join(f"{glyphs[c][0]:04x}" for c in run) + ">"))
        if spans:
            first, literal = spans[0]
            switches = "".join(f" /F{face} {size} Tf {part} Tj" for face, part in spans[1:])
            pages[-1].append(f"BT /F{first} {size} Tf {color} rg {x} {842-y} Td {literal} Tj{switches} ET")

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

    def metrics(values):
        nonlocal top
        rows = [(safe(label), f"{amount:,}") for label, amount in values]
        if not rows:
            return
        span = WIDTH // len(rows)
        available = span - 28
        amount_size = min(21, int(available / max(measure(v, 1, 2) for _, v in rows)))
        if amount_size >= 12 and all(measure(k, 10, 2) <= available for k, _ in rows):
            room(76)
            rect(LEFT, top, WIDTH, 60, MINT)
            for i, (label, amount) in enumerate(rows):
                x = LEFT + 14 + i*span
                text(x, top+19, label, 2, 10)
                text(x, top+45, amount, 2, amount_size, SEA)
            top += 69
            return
        # Preserve large numbers at a readable size, with room for all digits.
        for label, amount in rows:
            room(40)
            for value, size, color in ((label, 10, TEXT), (amount, 13, SEA)):
                for line in wrap(value, size, WIDTH-28, 2):
                    room(20)
                    rect(LEFT, top, WIDTH, 20, MINT)
                    text(LEFT+14, top+15, line, 2, size, color)
                    top += 20
        top += 9

    def chart(value):
        nonlocal top
        title, limit, rows = value
        rows = [(safe(label), amount, f"{amount:,}") for label, amount in rows]
        if not rows:
            return
        heading = list(wrap(safe(title), 12, WIDTH, 2))
        left = max(54, 10 + int(max(measure(k, 10) for k, _, _ in rows)))
        right = max(77, 16 + int(max(measure(v, 10, 2) for _, _, v in rows)))
        span = WIDTH - left - right
        stacked = span < 140
        for number, (label, amount, amount_text) in enumerate(rows):
            if stacked:
                labels = list(wrap(label, 10))
                digits = list(wrap(amount_text, 10, WIDTH, 2))
                height = 14*(len(labels)+len(digits)) + 17
            else:
                height = 17
            if not number or top + height > BOTTOM:
                lines = ["Chart continued"] if number and len(heading) > 2 else heading
                room(min(700, len(lines)*16 + 9 + height))
                for line in lines:
                    room(16)
                    text(LEFT, top+12, line, 2, 12, SEA)
                    top += 16
                top += 9
            x, width = LEFT+left, span
            if stacked:
                for lines, face in ((labels, 1), (digits, 2)):
                    for line in lines:
                        room(14)
                        text(LEFT, top+10, line, face, 10)
                        top += 14
                room(17)
                x, width = LEFT, WIDTH
            else:
                text(LEFT, top+11, label, 1, 10)
                text(x+width+15, top+11, amount_text, 2, 10)
            rect(x, top+5, width, 6, RULE)
            rect(x, top+5, width*amount/limit, 6, SEA)
            top += 17
        top += 10

    for kind, value in content:
        if kind == "metrics":
            metrics(value)
            continue
        if kind == "chart":
            chart(value)
            continue
        if kind == "section":
            key, title = value
            if key == "executive":
                room(100)
                for line in wrap(safe(title.upper()), 11, font=2):
                    room(17)
                    text(LEFT, top+13, line, 2, 11, SEA)
                    top += 17
                top += 7
            else:
                # Keep short methods together instead of stranding a few lines on a new page.
                room(320 if key == "method" else 115)
                if top > 77:
                    rect(LEFT, top+7, WIDTH, 1, RULE)
                    top += 19
                for line in wrap(safe(title), 22, font=3):
                    room(26)
                    text(LEFT, top+21, line, 3, 22, INK)
                    top += 26
                top += 6
            continue
        if kind == "code":
            room(min(10, value.count("\n")+1) * 15)
            for row in value.split("\n"):
                for line in wrap(safe(row), 9.4, WIDTH-20, 4, code=True):
                    room(15)
                    rect(LEFT, top, WIDTH, 15, PAPER)
                    text(LEFT+10, top+11, line, 4, 9.4)
                    top += 15
            top += 9
            continue
        font, size, step, color = {"title": (3, 27, 32, INK), "lead": (1, 14, 19, INK),
                                   "label": (2, 12, 18, SEA), "text": (1, 11, 15, TEXT)}[kind]
        lines = list(wrap(safe(" ".join(value.split())), size, font=font))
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
    return pack(pages, used)
