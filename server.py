#!/usr/bin/env python3
"""ClipForge engine entry point: `python server.py` (HOST / PORT env vars).

The engine lives in the `clipforge/` package; this file only starts it and
re-exports the pure functions the tests use.
"""
from clipforge.captions import build_ass, build_srt, retime_words  # noqa: F401
from clipforge.scoring import (auto_title, make_candidates,  # noqa: F401
                               score_window, segment_sentences)
from clipforge.web import main

if __name__ == "__main__":
    main()
