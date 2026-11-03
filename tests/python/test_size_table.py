"""Tests for bridge/python/skills/size_table.py (structural size table parser, spec dwg-label-size).

Run (no ezdxf, no Revit needed):
    py -3 -m unittest discover -s tests/python -p test_size_table.py -v

The fixture is synthetic. It copies the LAYOUT of the real drawing's table (two halves under one
"code / size" header, category labels down the left of each half, a code cell ending in a comma
that continues on the next row, ranges with "~", "remaining X-prefix" rows, sections that are
not member sizes, a notes column beside the table, a unit line above it) but none of its codes
or sizes: the real drawing is client data and stays out of the repo.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "bridge", "python", "skills"))

import size_table as S  # noqa: E402

ROW = 80.0
TOP = 10000.0
# x of each column; the real table puts category labels left of the codes, codes left-aligned
L_CAT, L_CODE, L_SIZE = 1000.0, 1140.0, 2030.0
R_CAT, R_CODE, R_SIZE = 2320.0, 2450.0, 3340.0
NOTES = 3640.0


def t(text, x, y):
    return {"text": text, "x": x, "y": y}


def table(unit=True, header=True):
    rows = []
    if unit:
        rows.append(t("單位：cm", 3400.0, TOP + 82.0))
    rows.append(t("結構尺寸表", 1000.0, TOP + 80.0))
    if header:
        rows += [t("編        號", 1260.0, TOP), t("尺  寸", 2055.0, TOP),
                 t("編        號", 2580.0, TOP), t("尺  寸", 3370.0, TOP)]
    left = [
        ("柱", "Z0", "50X50"),
        (None, "Z3,Z4,Z7", "80X90"),
        (None, "Z5", "90X80"),
        (None, "其餘 Z開頭", "80X80"),
        ("大梁", "GA1,GB2", "50x65"),
        (None, "GB3,GB4,", "60x60"),
        (None, "GB5", None),                 # continuation of the row above
        (None, "GC1~GC4", "45x70"),
        (None, "其餘 G開頭,HG", "50x80"),
        (None, "GQ9", None),                 # no size, previous code did not end in a comma
        ("小梁", "s1", "25x45"),
    ]
    right = [
        ("小梁", "s2", "30x55"),
        (None, "s3-1~s3-3,s4-1~s4-2", "30x60"),
        ("基礎", "基座 A", "60x300"),
        (None, "F1", "300x300x50"),
        ("板厚", "S1", "t=15"),
        (None, "其餘 S開頭", "t=12"),
        ("材料強度：", "#6~#10 fy=5000", None),
    ]
    for half, (cat_x, code_x, size_x) in ((left, (L_CAT, L_CODE, L_SIZE)), (right, (R_CAT, R_CODE, R_SIZE))):
        for i, (cat, code, size) in enumerate(half):
            y = TOP - 87.0 - i * ROW
            if cat:
                rows.append(t(cat, cat_x, y - 3.0))   # category labels sit a few units off the row
            rows.append(t(code, code_x, y))
            if size:
                rows.append(t(size, size_x, y))
    rows.append(t("註：", NOTES, TOP - 87.0))
    rows.append(t("1.    梁板降板15cm。", NOTES + 80.0, TOP - 87.0))
    rows.append(t("LL=800kgf/m²", NOTES + 80.0, TOP + 240.0))
    return rows


class Parse(unittest.TestCase):
    def setUp(self):
        self.tb = S.parse_table(table())

    def size(self, code, kind):
        hit = S.lookup(self.tb, code, kind)
        return None if hit is None else (hit["w"], hit["d"], hit["source"])

    def test_unit_line_gives_mm_factor(self):
        self.assertEqual(self.tb["unit"], "cm")
        self.assertEqual(self.tb["factor"], 10.0)

    def test_explicit_code_in_a_list(self):
        self.assertEqual(self.size("Z4", "column"), (800.0, 900.0, "explicit"))

    def test_remaining_prefix_row(self):
        self.assertEqual(self.size("Z9", "column"), (800.0, 800.0, "default"))

    def test_explicit_beats_remaining_prefix(self):
        self.assertEqual(self.size("Z5", "column"), (900.0, 800.0, "explicit"))

    def test_continuation_row_joins_the_row_above(self):
        self.assertEqual(self.size("GB4", "beam"), (600.0, 600.0, "explicit"))
        self.assertEqual(self.size("GB5", "beam"), (600.0, 600.0, "explicit"))

    def test_range_expands_last_number(self):
        self.assertEqual(self.size("GC3", "beam"), (450.0, 700.0, "range"))
        self.assertEqual(self.size("GC5", "beam"), (500.0, 800.0, "default"))

    def test_range_ends_are_inclusive(self):
        self.assertEqual(self.size("GC1", "beam"), (450.0, 700.0, "range"))
        self.assertEqual(self.size("GC4", "beam"), (450.0, 700.0, "range"))

    def test_ranges_inside_a_list(self):
        self.assertEqual(self.size("s3-2", "beam"), (300.0, 600.0, "range"))
        self.assertEqual(self.size("s4-2", "beam"), (300.0, 600.0, "range"))
        self.assertIsNone(self.size("s4-3", "beam"))

    def test_explicit_code_on_a_remaining_row(self):
        self.assertEqual(self.size("HG", "beam"), (500.0, 800.0, "explicit"))
        self.assertIsNone(self.size("HG1", "beam"))

    def test_girder_and_secondary_sections_both_serve_beams(self):
        self.assertEqual(self.size("s1", "beam"), (250.0, 450.0, "explicit"))
        self.assertEqual(self.size("GA1", "beam"), (500.0, 650.0, "explicit"))

    def test_right_half_continues_its_own_category(self):
        self.assertEqual(self.size("s2", "beam"), (300.0, 550.0, "explicit"))

    def test_kinds_do_not_leak(self):
        self.assertIsNone(self.size("Z4", "beam"))
        self.assertIsNone(self.size("GA1", "column"))
        self.assertIsNone(self.size("Z9", "beam"))      # the Z default belongs to columns

    def test_case_matters(self):
        self.assertIsNone(self.size("z4", "column"))
        self.assertIsNone(self.size("S1", "beam"))      # slab thickness, not a beam

    def test_non_member_sections_are_skipped_and_counted(self):
        self.assertEqual(self.tb["skipped"], {"基礎": 2, "板厚": 2, "材料強度：": 1})
        self.assertIsNone(self.size("F1", "beam"))
        self.assertIsNone(self.size("基座 A", "beam"))

    def test_row_without_size_and_no_comma_is_reported(self):
        self.assertEqual([u["text"] for u in self.tb["unparsed"]], ["GQ9"])

    def test_notes_and_text_outside_the_table_are_not_rules_or_unparsed(self):
        texts = [u["text"] for u in self.tb["unparsed"]]
        self.assertNotIn("註：", texts)
        self.assertNotIn("1.    梁板降板15cm。", texts)

    def test_rule_count(self):
        # Z0, Z3/4/7, Z5, Z*, GA1/GB2, GB3/4/5, GC1~4, G*/HG, s1, s2, s3~/s4~
        self.assertEqual(len(self.tb["rules"]), 11)


class Rules(unittest.TestCase):
    @staticmethod
    def rule(prefixes, w, d):
        return {"kind": "beam", "section": "大梁", "w": w, "d": d, "explicit": [], "ranges": [],
                "prefixes": prefixes, "text": "其餘"}

    def test_longest_remaining_prefix_wins(self):
        tb = {"rules": [self.rule(["G"], 600.0, 900.0), self.rule(["GY"], 700.0, 700.0)]}
        self.assertEqual(S.lookup(tb, "GY5", "beam")["w"], 700.0)
        self.assertEqual(S.lookup(tb, "GX5", "beam")["w"], 600.0)

    def test_range_with_different_prefixes_is_not_a_range(self):
        rule, unparsed = self.rule([], 0.0, 0.0), []
        S._add_codes(rule, "GC1~HC4", unparsed, {"text": "GC1~HC4"})
        self.assertEqual(rule["ranges"], [])
        self.assertEqual([u["text"] for u in unparsed], ["GC1~HC4"])


class ParseFailures(unittest.TestCase):
    def test_no_header_is_an_error(self):
        with self.assertRaises(ValueError):
            S.parse_table(table(header=False))

    def test_no_unit_without_default_is_an_error(self):
        with self.assertRaises(ValueError):
            S.parse_table(table(unit=False))

    def test_default_unit_used_when_the_line_is_missing(self):
        tb = S.parse_table(table(unit=False), default_unit="cm")
        self.assertEqual(tb["factor"], 10.0)
        self.assertEqual(S.lookup(tb, "Z0", "column")["w"], 500.0)


class Sizes(unittest.TestCase):
    def test_separators(self):
        for s in ("60x90", "60X90", "60×90", " 60 x 90 "):
            with self.subTest(s=s):
                self.assertEqual(S.parse_size(s), (60.0, 90.0))

    def test_not_two_numbers(self):
        for s in ("t=20", "300x300x50", "60", "", "x90"):
            with self.subTest(s=s):
                self.assertIsNone(S.parse_size(s))


class Codes(unittest.TestCase):
    def test_codes(self):
        for s in ("C0", "WG", "b6a-1", "GY4-3", "G4a-2", "TB3", "GX3-0"):
            with self.subTest(s=s):
                self.assertTrue(S.is_code(s))

    def test_not_codes(self):
        for s in ("(1FL-20)", "(GL+132)", "(FL-20)", "", "  ", "60x90", "結構尺寸表", "C1 C2", "-1"):
            with self.subTest(s=s):
                self.assertFalse(S.is_code(s))

    def test_filter_labels_counts_what_it_drops(self):
        labels = [{"text": x} for x in ("GX4-5", "(1FL-20)", "WG", "(GL+132)", " b1 ")]
        kept, ignored = S.filter_labels(labels)
        self.assertEqual([k["text"] for k in kept], ["GX4-5", "WG", "b1"])
        self.assertEqual(ignored, 2)


if __name__ == "__main__":
    unittest.main()
