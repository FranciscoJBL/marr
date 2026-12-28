"""Inspect the standalone PDF writer with standard-library tools only."""

from pathlib import Path
import re
import unittest

from marr.pdf_fonts import fallback, measure, printable
from marr.solution_pdf import LEFT, WIDTH, pdf, wrap


class SolutionPDF(unittest.TestCase):
    def test_unicode_font_mapping_and_unsupported_characters(self):
        source = "Bogotá · Άλφα · Київ · Łódź · ∑ Δ ≥ π ∫ √ → 😃"
        body = pdf([("title", source), ("code", r"(a) \ b = π) Tj ET"), ("text", "東京")])
        self.assertEqual(body, pdf([("title", source), ("code", r"(a) \ b = π) Tj ET"), ("text", "東京")]))
        self.assertIn(fallback()[0], body)
        self.assertIn(b"/CIDToGIDMap /Identity", body)
        self.assertIn(b"/ToUnicode", body)
        for c in "ΆКїŁ∑Δ≥π∫√→😃":
            index, _ = fallback()[1][c]
            self.assertIn(f"<{index:04x}> <{c.encode('utf-16-be').hex()}>".encode(), body)
        self.assertIn(rb"\(a\) \\ b = ", body)
        self.assertIn(rb"\) Tj ET", body)
        self.assertIn("Bogotá".encode("cp1252"), body)
        self.assertIn(rb"\\u6771\\u4eac", body)
        self.assertEqual(printable("x\x00y"), r"x\x00y")
        self.assertIn(b"Open solution.html", body)
        self.assertNotIn(b"/FontFile2", pdf([("text", "Bogotá")]))
        self.assertIn("Permission is hereby granted", (Path(__file__).resolve().parents[1]
                      / "marr/fonts/LICENSE-DejaVu.txt").read_text(encoding="utf-8"))

    def test_advance_widths_and_indentation(self):
        self.assertAlmostEqual(measure("Wi", 10), 11.66)
        row = "  " + ("⟷"*110) + "    " + ("i"*110)
        lines = list(wrap(row, 9.4, WIDTH-20, 4, code=True))
        self.assertEqual("".join(lines), row)
        self.assertNotEqual(len(lines[0]), 84)
        for line in lines:
            self.assertLessEqual(measure(line, 9.4, 4), WIDTH-20)
        self.assertEqual(list(wrap("", 9.4, WIDTH-20, 4, code=True)), [""])
        for font in (1, 2, 3):
            for line in wrap("WWW π "*80 + "W"*150, 22, WIDTH, font):
                self.assertLessEqual(measure(line, 22, font), WIDTH)

    def test_metrics_and_charts_never_clip_large_amounts(self):
        limit = 10**14
        rows = [(f"Job {i}", limit-i) for i in range(100)]
        value = 2**4095
        plain = pdf([("metrics", rows[:3]), ("chart", ("Results", limit, rows)),
                     ("metrics", [("First", value), ("Next", value+1), ("Last", value+2)]),
                     ("chart", (f"Deadline {value:,}", value, [("Final", value)]))])
        self.assertGreaterEqual(plain.count(b"(Results)"), 3)
        for label, amount in rows:
            self.assertIn(f"({label})".encode(), plain)
            self.assertIn(f"({amount:,})".encode(), plain)
        tokens = re.findall(rb"BT /F([1-4]) ([0-9.]+) Tf [^\n]+? rg (\d+) (\d+) Td \((.*?)\) Tj ET", plain)
        numbers = []
        for face, size, x, y, text in tokens:
            content = text.decode("cp1252")
            self.assertLessEqual(int(x) + measure(content, float(size), int(face)), LEFT + WIDTH)
            self.assertTrue(29 <= int(y) <= 810)
            if re.fullmatch(r"[0-9,]+", content):
                numbers.append(content)
        self.assertGreaterEqual("".join(numbers).count(f"{value:,}"), 2)
        self.assertIn(f"{value+2:,}", "".join(numbers))
