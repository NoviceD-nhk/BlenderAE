import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender_ae"))
from timing import Span, clock, nearest


class Timeline(unittest.TestCase):
    def test_trim_then_move(self):
        a = Span(0, 250, 0).trim("in", 75).shift(50)
        self.assertEqual((a.first, a.end, a.source(125)), (125, 300, 75))
        self.assertFalse(a.contains(300))
        self.assertTrue(a.contains(299))
        self.assertEqual(a.trim("in", 0, a.bounds(250)).first, 50)

    def test_stretch_at_trimmed_in(self):
        a = Span(25, 125, 0).retime(200)
        self.assertEqual(a, Span(25, 225, -25, 200))
        self.assertEqual(a.source(25), 25)
        self.assertEqual(a.source(75), 50)
        self.assertEqual(a.retime(100), Span(25, 125, 0))

    def test_instances_and_subframes(self):
        a = Span(0, 120, 0)
        self.assertEqual([i.source(90) for i in [a, a.shift(60), a.retime(200)]], [90, 30, 45])
        self.assertEqual(a.shift(15).retime(200).source(45, 24, 30), 12)
        self.assertAlmostEqual(a.retime(200).source(31, 24, 30), 12.4)
        self.assertEqual(Span(0, 100, 0).trim("in", 999).first, 99)
        self.assertEqual(Span(0, 100, 0).trim("out", -5).end, 1)
        with self.assertRaises(ValueError):
            a.retime(0)

    def test_reversal(self):
        s = Span(12, 108, -3, 125)
        b = s.reverse()
        self.assertEqual((b.first, b.end, b.stretch), (12, 108, -125))
        self.assertEqual(b.reverse(), s)
        for t in range(12, 108):
            self.assertAlmostEqual(b.source(t), s.source(119 - t))
        self.assertEqual(b.bounds(96), (3, 123))
        self.assertEqual(s.retime(-250), s.retime(250).reverse())
        self.assertEqual(s.retime(-250).retime(125), s)
        self.assertEqual(Span(0, 1, 0).reverse().source(0), 0)
        self.assertEqual(Span(10, 20, 10).retime(-200).bounds(10), (10, 30))

    def test_stretch_pivots(self):
        for s in (Span(10, 110, 5), Span(10, 110, 5).reverse()):
            self.assertEqual(s.retime(s.stretch * 2, "out").end, 110)
            self.assertEqual(s.stretch_edge("out", 159).end, 160)
            self.assertEqual(s.stretch_edge("in", 80).first, 80)
            now = s.retime(s.stretch * 1.37, "current", 50)
            self.assertAlmostEqual(now.source(50), s.source(50))
            self.assertEqual(now.end - now.first, 137)
            with self.assertRaises(ValueError):
                s.stretch_edge("in", 110)

    def test_timecode(self):
        self.assertEqual(clock(72, 30), "0:00:02:12")
        self.assertEqual(clock(-25, 25), "-0:00:01:00")
        self.assertEqual(nearest(1.5), 2)


if __name__ == "__main__":
    unittest.main()
