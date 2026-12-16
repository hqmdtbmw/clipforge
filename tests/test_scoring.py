"""Unit tests for heuristic moment scoring. Run: python -m unittest discover tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipforge import scoring  # noqa: E402
from clipforge.scoring import (BAR, auto_title, make_candidates, preselect,  # noqa: E402
                               score_window, segment_sentences, silent_candidates)


def words(text, start=0.0, wps=2.6, p=0.95):
    out, t = [], start
    for tok in text.split():
        span = 1.0 / wps
        out.append({"w": tok, "start": round(t, 3), "end": round(t + span * 0.9, 3), "p": p})
        t += span
    return out


STRONG = ("Why do most people never finish what they start? Because they wait to "
          "feel ready. Here's the truth: nobody feels ready. I failed 3 times and lost "
          "$40,000 before it worked. So start today, before you feel ready.")
FILLER = ("and um so yeah like we were just kind of talking about stuff and things "
          "and you know whatever happened next I guess it was fine and then uh we "
          "went home after that and it was like okay")


class TestScoring(unittest.TestCase):
    def test_strong_hook_beats_filler(self):
        s1, parts, reasons = score_window(words(STRONG), 0.8)
        s2, _, _ = score_window(words(FILLER), 0.3)
        self.assertGreater(s1, s2 + 20)
        self.assertGreaterEqual(s1, BAR)
        self.assertLess(s2, BAR)
        self.assertEqual(set(parts), {"hook", "coherence", "emotion", "value",
                                      "payoff", "pace", "energy"})
        self.assertTrue(all(0 <= v <= 100 for v in parts.values()))
        self.assertIn("opens with a question", reasons)

    def test_question_raises_hook(self):
        _, q, _ = score_window(words("Why does this keep happening to good people every year?"))
        _, s, _ = score_window(words("It keeps happening to good people every single year."))
        self.assertGreater(q["hook"], s["hook"])

    def test_dangling_opener_hurts_coherence(self):
        _, a, _ = score_window(words("Your habits decide your future. Build one small habit today."))
        _, b, _ = score_window(words("and that decides it. it was one small thing back then."))
        self.assertGreater(a["coherence"], b["coherence"])

    def test_fillers_hurt_pace(self):
        _, a, _ = score_window(words("Build the habit first and the results will follow you."))
        _, b, _ = score_window(words("um like build uh the habit um first you know like yeah"))
        self.assertGreater(a["pace"], b["pace"])

    def test_empty_window(self):
        self.assertEqual(score_window([]), (0, {}, []))

    def test_segment_sentences(self):
        w = words("Hello world. How are you? I am fine today")
        self.assertEqual([len(s) for s in segment_sentences(w)], [2, 3, 4])

    def test_segment_on_pause_and_cap(self):
        w = words("one two three") + words("four five", start=5.0)
        self.assertEqual(len(segment_sentences(w)), 2)
        self.assertEqual(len(segment_sentences(words(" ".join(["x"] * 130)))), 3)

    def test_candidates_are_sentence_aligned_and_non_overlapping(self):
        text = " ".join([STRONG, FILLER] * 8)
        w = words(text)
        cands = make_candidates(w, 15, 45, 3, duration=w[-1]["end"] + 1)
        self.assertTrue(3 <= len(cands) <= 12)
        for c in cands:
            self.assertGreaterEqual(c["duration"], 14.5)
            self.assertLessEqual(c["duration"], 46)
            self.assertTrue(c["title"])
            # starts at a sentence start: first word overall, or the word
            # before it ended a sentence
            k = next(i for i, x in enumerate(w) if x is c["words"][0])
            self.assertTrue(k == 0 or w[k - 1]["w"].endswith((".", "?", "!")))
            # snaps: never cuts inside a word, never swallows a neighbour
            self.assertLessEqual(c["start"], c["words"][0]["start"])
            self.assertGreaterEqual(c["end"], c["words"][-1]["end"])
        spans = sorted((c["start"], c["end"]) for c in cands)
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            self.assertLessEqual(a1, b0)
        sel = [c for c in cands if c["selected"]]
        self.assertTrue(1 <= len(sel) <= 3)
        self.assertTrue(all(not c["below_bar"] for c in sel))

    def test_preselect_never_empty(self):
        cands = [{"score": 30}, {"score": 40}]
        preselect(cands, 2)
        self.assertEqual(sum(c["selected"] for c in cands), 1)
        self.assertTrue(cands[1]["selected"])

    def test_energy_and_scenes_help(self):
        w = words(STRONG)
        lo, _, _ = score_window(w, energy=0.1, scene_rate=0)
        hi, _, _ = score_window(w, energy=0.9, scene_rate=10, energy_var=0.3)
        self.assertGreater(hi, lo)

    def test_auto_title(self):
        self.assertEqual(auto_title("the secret of money is time. more text"),
                         "Secret Money Time")
        self.assertEqual(auto_title(""), "Clip")

    def test_silent_fallback(self):
        energies = [(i * 0.5, i * 0.5 + 0.5, (i % 40) / 40) for i in range(1200)]
        scenes = [10, 50, 95, 140, 200, 260, 330, 400, 480, 540]
        cands = silent_candidates(600, energies, scenes, 20, 40, 3)
        self.assertTrue(cands)
        self.assertEqual(sum(c["selected"] for c in cands), 3)
        for c in cands:
            self.assertEqual(c["words"], [])
            self.assertTrue(20 <= c["duration"] <= 40)

    def test_explain(self):
        self.assertTrue(scoring.explain(80, ["opens with a question"]).endswith("."))


if __name__ == "__main__":
    unittest.main()
