"""Unit tests for caption timing, ASS/SRT output and edit validation."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipforge.captions import (ass_time, build_ass, build_srt, group_words,  # noqa: E402
                                hex_to_ass, plain_text, relative_words,
                                retime_words, srt_time, validate_words)


def W(text, start, step=0.4):
    return [{"w": t, "start": round(start + i * step, 3),
             "end": round(start + i * step + step * 0.8, 3), "p": 0.9}
            for i, t in enumerate(text.split())]


class TestTimeFormats(unittest.TestCase):
    def test_srt_time(self):
        self.assertEqual(srt_time(0), "00:00:00,000")
        self.assertEqual(srt_time(3661.2345), "01:01:01,234")
        self.assertEqual(srt_time(59.9996), "00:01:00,000")  # rounds, never 60s
        self.assertEqual(srt_time(-3), "00:00:00,000")

    def test_ass_time(self):
        self.assertEqual(ass_time(0), "0:00:00.00")
        self.assertEqual(ass_time(75.456), "0:01:15.46")
        self.assertEqual(ass_time(59.999), "0:01:00.00")

    def test_hex_to_ass(self):
        self.assertEqual(hex_to_ass("#F5C518"), "&H0018C5F5")
        self.assertEqual(hex_to_ass("nope"), "&H0018C5F5")


class TestCaptions(unittest.TestCase):
    def test_relative_and_clipped(self):
        w = W("one two three four five", 100.0)
        rel = relative_words(w, 100.5, 101.5)
        self.assertEqual([x["w"] for x in rel], ["two", "three", "four"])
        self.assertEqual(rel[0]["start"], 0.0)  # word straddling the start clamps to 0
        self.assertTrue(all(x["end"] <= 1.0 + 1e-9 for x in rel))

    def test_srt_relative_to_clip(self):
        srt = build_srt(W("hello there my friend how are you doing today", 10.0), 10.0)
        blocks = srt.strip().split("\n\n")
        self.assertEqual(len(blocks), 2)
        self.assertTrue(blocks[0].startswith("1\n00:00:00,000 --> "))
        times = re.findall(r"(\d\d:\d\d:\d\d,\d{3})", srt)
        self.assertEqual(times, sorted(times))

    def test_bold_one_event_per_word_with_highlight_block(self):
        w = W("never give up on your dream today", 5.0)
        ass = build_ass(w, 5.0, style="bold", highlight="#F5C518")
        events = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
        self.assertEqual(len(events), len(w))
        for e in events:
            self.assertEqual(e.count("\\3c&H0018C5F5&"), 1)  # exactly one active word
        self.assertIn("PlayResX: 1080", ass)
        self.assertIn("PlayResY: 1920", ass)
        self.assertIn("Dialogue: 0,0:00:00.00,", events[0])
        starts = [e.split(",")[1] for e in events]
        self.assertEqual(starts, sorted(starts))

    def test_old_style_names_still_work(self):
        self.assertEqual(build_ass(W("a b", 0), 0, style="karaoke"),
                         build_ass(W("a b", 0), 0, style="bold"))

    def test_pill_and_clean_colour_the_active_word(self):
        for style in ("pill", "cinema", "clean"):
            w = W("a quiet caption line", 0)
            ass = build_ass(w, 0, style=style, highlight="#FF453A")
            events = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
            self.assertEqual(len(events), len(w))
            for e in events:
                self.assertEqual(e.count("\\c&H003A45FF&"), 1)

    def test_position_and_size(self):
        top = build_ass(W("hi there", 0), 0, position="top", size_scale=1.5)
        style = next(l for l in top.splitlines() if l.startswith("Style:")).split(",")
        self.assertEqual(style[18], "8")           # top-centre alignment
        self.assertEqual(int(style[2]), round(80 * 1.5))

    def test_other_aspects_and_brand_layers(self):
        ass = build_ass(W("hi there", 0), 0, 8.0, width=1920, height=1080,
                        brand={"name": "@me", "watermark": True, "corner": "bl",
                               "chapter": "01/02  Title", "chapter_tag": True,
                               "progress": True, "color": "#F5C518"})
        self.assertIn("PlayResX: 1920", ass)
        self.assertIn("{\\an1}@me", ass)
        self.assertIn("01/02  Title", ass)
        self.assertIn("\\t(0,8000,\\fscx100)", ass)
        self.assertIn("pos(0,1071)", ass)

    def test_braces_and_backslashes_cannot_inject_tags(self):
        ass = build_ass([{"w": "{\\fs200}evil\\N", "start": 0, "end": 1}], 0)
        ev = [l for l in ass.splitlines() if l.startswith("Dialogue:")][0]
        self.assertNotIn("\\fs200", ev)
        self.assertIn("FS200EVILN", ev)

    def test_grouping_breaks_on_punctuation_and_gaps(self):
        w = W("stop. listen to me", 0) + W("later words", 10)
        groups = group_words(relative_words(w, 0), 3, 40)
        self.assertEqual([len(g) for g in groups], [1, 3, 2])

    def test_retime_words_covers_span(self):
        out = retime_words("fixed caption text here", 2.0, 6.0)
        self.assertEqual(out[0]["start"], 2.0)
        self.assertAlmostEqual(out[-1]["end"], 6.0, places=2)

    def test_validate_words(self):
        raw = [{"w": "b", "start": 3, "end": 3.5}, {"w": "a", "start": -5, "end": 1},
               {"w": "", "start": 1, "end": 2}, {"w": "x", "start": "bad", "end": 1},
               {"w": "late", "start": 99, "end": 120}, "junk"]
        out = validate_words(raw, 0.0, 10.0)
        self.assertEqual([w["w"] for w in out], ["a", "b", "late"])
        self.assertEqual(out[0]["start"], 0.0)
        self.assertLessEqual(out[-1]["end"], 10.0)

    def test_plain_text(self):
        self.assertEqual(plain_text(W("Hello , world !", 0)), "Hello, world!")


if __name__ == "__main__":
    unittest.main()
