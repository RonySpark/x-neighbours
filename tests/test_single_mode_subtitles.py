#!/usr/bin/env python3
"""Single-mode report pictures use the likes or replies subtitle.

Handles, names, and ids in the offline fixtures are fictional.
Nothing in this file is a real account.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import x_neighbours as xn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "offline")
NOW = "2026-11-16T12:00:00Z"


class SingleModeReportSubtitleTest(unittest.TestCase):
    def _run_report(self, mode):
        tmp = tempfile.mkdtemp(prefix="xn-subtitle-")
        data = os.path.join(tmp, "data")
        shutil.copytree(FIXTURES, data)
        out = os.path.join(tmp, "out")
        os.makedirs(out)
        captured = []
        real_draw = xn.draw_circle

        def spy(*args, **kwargs):
            captured.append(kwargs.get("subtitle"))
            return real_draw(*args, **kwargs)

        argv = [
            "x_neighbours.py",
            "--config", os.path.join(data, "offline.json"),
            "--data", data,
            "--out", out,
            "--now", NOW,
            "--windows", "week",
            "--report", mode,
            "--good-neighbours", os.path.join(data, "good_neighbours.json"),
        ]
        with patch.object(xn, "draw_circle", spy), patch.object(sys, "argv", argv):
            buf = io.StringIO()
            with redirect_stdout(buf):
                xn.main()
        payload = json.loads(buf.getvalue())["week"]
        picture = payload["picture"]
        self.assertTrue(os.path.isfile(picture), picture)
        self.assertGreater(os.path.getsize(picture), 0)
        self.assertEqual(len(captured), 1, captured)
        return captured[0]

    def test_report_likes_draws_the_likes_subtitle(self):
        subtitle = self._run_report("likes")
        self.assertEqual(subtitle, xn.SUBTITLES["likes"]["week"])
        self.assertEqual(subtitle, "Top likers of the last 7 days")

    def test_report_replies_draws_the_replies_subtitle(self):
        subtitle = self._run_report("replies")
        self.assertEqual(subtitle, xn.SUBTITLES["replies"]["week"])
        self.assertEqual(subtitle, "Top repliers of the last 7 days")

    def test_report_both_keeps_the_both_subtitle(self):
        subtitle = self._run_report("both")
        self.assertEqual(subtitle, xn.SUBTITLES["both"]["week"])
        self.assertEqual(subtitle, "Top neighbours of the last 7 days")


if __name__ == "__main__":
    unittest.main()
