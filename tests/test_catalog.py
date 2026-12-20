# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate the bilingual catalog against the public list and preset overview.

Use name checksums so a moved row or an accidental omission is detectable
without storing a second copy of either table. See README for source URLs.
"""

import sys
import types
import unicodedata
import unittest
from pathlib import Path
from zlib import crc32

pkg = types.ModuleType("_offline_index")
pkg.__path__ = [str(Path(__file__).resolve().parents[1] / "blender_ae")]
sys.modules[pkg.__name__] = pkg
from _offline_index import catalog


def checksum(names):
    def clean(s):
        return " ".join(unicodedata.normalize("NFKC", s).strip().replace(" · ", " - ").split())

    return crc32("\n".join(clean(s) for s in names).encode("utf8"))


class PublicTables(unittest.TestCase):
    def test_named_entries(self):
        for prefix, count, cn, en in (
            ("E", 290, 0x0B0D1F27, 0x14285229),
            ("P", 687, 0xE38701B7, 0x449D188D),
        ):
            rows = [r for key, r in catalog.RECORDS.items() if key.startswith(prefix)]
            self.assertEqual(len(rows), count)
            self.assertEqual(checksum(catalog.OFFICIAL_EN.get(r.code, r.alias) for r in rows), en)
            self.assertEqual(checksum(catalog.OFFICIAL_ZH.get(r.code, r.label) for r in rows), cn)
            self.assertEqual(count, sum(catalog.statistics(prefix).values()))
            for item in rows:
                self.assertIn(catalog.status(item.code), {"近似", "可用", "部分"})
                self.assertTrue(catalog.hint(item.code))

    def test_lookup(self):
        for term, code in (
            ("CC 粒子仿真环境", "E16.08"),
            ("CC Particle Systems II", "E16.07"),
            ("分型 杂色", "E13.02"),
            ("Opacity Blinking", "P04.02"),
            ("Mocha AE", "E03.00"),
            ("CC Burn Film", "E17.03"),
            ("钝化蒙版", "E02.15"),
            ("修剪路径离开", "P04.15"),
            ("Keylight 1.2", "E11.08"),
            ("Bob 电波循环", "P01.01"),
            ("Adobe Express Flicker", "P00.02"),
        ):
            matches = catalog.search("PRESET" if code.startswith("P") else "EFFECT", term)
            self.assertIn(code, [r.code for r in matches], term)

    def test_partial_labels(self):
        for code in ("E03.00", "E05.00", "E11.08", "E21.03"):
            self.assertEqual(catalog.status(code), "部分")
        self.assertEqual(catalog.status("E15.08"), "近似")
        self.assertEqual(catalog.status("E07.16"), "近似")
        self.assertEqual(catalog.status("MISSING"), "待实现")
