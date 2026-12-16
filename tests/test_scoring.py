"""Unit tests for ClipForge heuristic scoring. Run: python -m unittest discover tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import (auto_title, build_ass, build_srt, make_candidates,
                    retime_words, score_window, segment_sentences)


def words(text, start=0.0, wps=2.6):
    out, t = [], start
    for tok in text.split():
        span = 1.0 / wps
        out.append({"w": tok, "start": round(t, 3),
                    "end": round(t + span, 3), "p": 0.95})
        t += span
    return out


class TestScoring(unittest.TestCase):
    def test_strong_hook_beats_filler(self):
        strong = words("Why do most people never finish what they start? "
                       "Because a name is a promise, a story, and a "
                       "responsibility you must carry every single day.")
        filler = words("Um so yeah like we were just kind of talking about "
                       "stuff and things and whatever happened next I guess "
                       "it was fine and then we went home after that.")
        s1, parts = score_window(strong, 0.8)
        s2, _ = score_window(filler, 0.3)
        self.assertGreater(s1, s2)
        self.assertEqual(set(parts), {"hook", "coherence", "emotion",
                                      "value", "payoff", "pace", "energy"})
        self.assertTrue(all(0 <= v <= 100 for v in parts.values()))

    def test_empty_window(self):
        self.assertEqual(score_window([]), (0, {}))

    def test_segment_sentences(self):
        w = words("Hello world. How are you? I am fine today")
        sents = segment_sentences(w)
        self.assertEqual(len(sents), 3)

    def test_candidates_non_overlapping_and_selected(self):
        text = " ".join(
            f"Sentence number {i} explains an important idea about "
            f"building systems that help people grow and finish work."
            for i in range(40))
        cands = make_candidates(words(text), 15, 45, 3)
        self.assertTrue(cands)
        self.assertLessEqual(sum(1 for c in cands if c["selected"]), 3)
        for a in cands:
            self.assertGreaterEqual(a["duration"], 14)
            self.assertLessEqual(a["duration"], 46)
            for b in cands:
                if a is not b:
                    self.assertFalse(a["start"] < b["end"] and
                                     b["start"] < a["end"])

    def test_short_video_fallback(self):
        cands = make_candidates(words(" ".join(["word"] * 60)), 20, 60, 2)
        self.assertTrue(cands)

    def test_ass_karaoke_and_srt(self):
        w = words("A name is a promise", start=10.0)
        ass = build_ass(w, 10.0, "bold")
        self.assertIn("\\k", ass)
        self.assertIn("Dialogue:", ass)
        srt = build_srt(w, 10.0)
        self.assertIn("-->", srt)
        self.assertIn("promise", srt)

    def test_retime_edited_text(self):
        w = retime_words("edited caption words here", 5.0, 9.0)
        self.assertEqual(len(w), 4)
        self.assertAlmostEqual(w[0]["start"], 5.0)
        self.assertAlmostEqual(w[-1]["end"], 9.0, places=2)

    def test_auto_title(self):
        self.assertTrue(auto_title("the quick brown fox jumps over"))


if __name__ == "__main__":
    unittest.main()
