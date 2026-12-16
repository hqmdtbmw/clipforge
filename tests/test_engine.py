"""Engine unit tests that need no network or models: settings hygiene, AI
response parsing and key scrubbing, reframe maths, job-id safety."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipforge import ai, config, jobs, reframe  # noqa: E402


class TestSettings(unittest.TestCase):
    def test_clean_settings_drops_unknown_and_clamps(self):
        s = config.clean_settings({"count": 99, "min_sec": 1, "max_sec": 7,
                                   "api_key": "sk-secret", "whisper_model": "huge",
                                   "language": "../../x"})
        self.assertNotIn("api_key", s)
        self.assertEqual(s["count"], 12)
        self.assertEqual(s["min_sec"], 5)
        self.assertGreaterEqual(s["max_sec"], s["min_sec"] + 5)
        self.assertEqual(s["whisper_model"], config.DEFAULT_SETTINGS["whisper_model"])
        self.assertEqual(s["language"], "auto")


class TestAI(unittest.TestCase):
    def test_parse_json_fenced(self):
        self.assertEqual(ai.parse_json('```json\n{"c":[{"i":"c1","s":80}]}\n```')["c"][0]["s"], 80)

    def test_excerpt_is_short(self):
        long = " ".join(f"w{i}" for i in range(400))
        ex = ai.excerpt(long)
        self.assertLess(len(ex.split()), 40)

    def test_prompt_is_bounded(self):
        cands = [{"id": f"c{i}", "duration": 40, "text": " ".join(["word"] * 300)}
                 for i in range(12)]
        p = ai.build_prompt(cands)
        self.assertLess(len(p), 4000)  # ~1k tokens worst case, typically a few hundred

    def test_scrub_key(self):
        self.assertNotIn("AIzaSECRET", ai.scrub("bad key AIzaSECRET in url?key=AIzaSECRET", "AIzaSECRET"))

    def test_rerank_falls_back_without_key(self):
        cands = [{"id": "c1", "text": "hello", "score": 70, "heuristic_score": 70}]
        usage, note, ok = ai.rerank(cands, {"provider": "openai"})
        self.assertFalse(ok)
        self.assertIsNone(usage)
        self.assertEqual(cands[0]["score"], 70)
        self.assertIn("Heuristic ranking kept", note)

    def test_custom_base_url_must_be_http(self):
        with self.assertRaises(ai.AIError):
            ai.resolve({"provider": "custom", "base_url": "file:///etc", "model": "m", "api_key": "k"})


class TestReframe(unittest.TestCase):
    def test_camera_holds_in_deadzone_and_moves_on_sustained_shift(self):
        samples = [(i / 3, 0.5 + (0.01 if i % 2 else -0.01)) for i in range(15)]
        samples += [(5 + i / 3, 0.8) for i in range(15)]
        keys = reframe.camera_path(samples, 1280, 720)
        xs = [x for _, x in keys]
        self.assertEqual(xs[0], round(0.49 * 1280 - 720 * 9 / 16 / 2))
        self.assertGreater(xs[-1], xs[0])
        self.assertLessEqual(xs[-1], 1280 - 720 * 9 / 16)  # never past the frame edge

    def test_expression_is_piecewise(self):
        expr = reframe.track_expression([(0.0, 100), (2.0, 100), (2.35, 300)])
        self.assertTrue(expr.startswith("if(lt(t,"))
        self.assertNotIn("'", expr)

    def test_vertical_source_is_not_padded(self):
        self.assertIn("crop=1080:1920", reframe.base_filter("blur", 1080, 1920))


class TestJobIds(unittest.TestCase):
    def test_job_dir_rejects_traversal(self):
        for bad in ("../../etc", "abc", "ABCDEF123456", "a" * 13, ""):
            with self.assertRaises(ValueError):
                jobs.job_dir(bad)
        self.assertTrue(str(jobs.job_dir("0123456789ab")).endswith("0123456789ab"))

    def test_safe_name(self):
        self.assertEqual(jobs.safe_name("../../We choose: the Moon!"), "We-choose-the-Moon")
        self.assertEqual(jobs.safe_name("///"), "clip")


if __name__ == "__main__":
    unittest.main()
