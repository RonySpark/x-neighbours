#!/usr/bin/env python3
"""Missing public counts stay unknown. A real zero stays zero.

Handles, names, and ids here are fictional. Nothing in this file is a real account.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import x_neighbours as xn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = "2026-11-16T12:00:00Z"
MISSING_NOTE = "public counts missing"


def dump(folder, name, doc):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def user(uid, username):
    return {"id": uid, "name": username.title(), "username": username}


def post(pid, created, metrics=None, text="hello"):
    row = {
        "id": pid,
        "author_id": "1",
        "created_at": created,
        "text": text,
        "conversation_id": pid,
    }
    if metrics is not None:
        row["public_metrics"] = metrics
    return row


def run_report(posts, prepare=None, extra=None):
    tmp = tempfile.mkdtemp(prefix="xn-counts-")
    data = os.path.join(tmp, "data")
    out = os.path.join(tmp, "out")
    os.makedirs(data)
    os.makedirs(out)
    dump(data, "posts_1.json", {
        "data": posts,
        "includes": {"users": [user("1", "owner")]},
    })
    if prepare:
        prepare(data)
    cmd = [
        sys.executable, os.path.join(ROOT, "x_neighbours.py"),
        "--config", os.path.join(ROOT, "config.example.json"),
        "--handle", "owner",
        "--user-id", "1",
        "--data", data,
        "--out", out,
        "--now", NOW,
        "--windows", "day",
        "--no-picture",
        "--per-post",
    ]
    if extra:
        cmd.extend(extra)
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    payload = json.loads(result.stdout)["day"]
    with open(payload["report_md"], encoding="utf-8") as fh:
        report = fh.read()
    return report, payload


class PublicCountHelperTest(unittest.TestCase):
    def test_missing_metrics_are_unknown(self):
        self.assertIsNone(xn.like_count({}))
        self.assertIsNone(xn.repost_count({}))
        self.assertIsNone(xn.quote_count({}))
        self.assertIsNone(xn.like_count({"public_metrics": {}}))
        self.assertIsNone(xn.repost_count({"public_metrics": {"like_count": 1}}))
        self.assertIsNone(xn.quote_count({"public_metrics": {"like_count": 1}}))

    def test_retweet_count_fills_in_for_repost_count(self):
        self.assertEqual(
            xn.repost_count({"public_metrics": {"retweet_count": 5}}),
            5,
        )
        self.assertEqual(
            xn.repost_count({"public_metrics": {"repost_count": 2, "retweet_count": 5}}),
            2,
        )
        self.assertEqual(
            xn.repost_count({"public_metrics": {"repost_count": 0, "retweet_count": 5}}),
            0,
        )

    def test_real_zero_stays_zero(self):
        metrics = {"like_count": 0, "repost_count": 0, "quote_count": 0}
        post_row = {"public_metrics": metrics}
        self.assertEqual(xn.like_count(post_row), 0)
        self.assertEqual(xn.repost_count(post_row), 0)
        self.assertEqual(xn.quote_count(post_row), 0)
        self.assertEqual(
            xn.repost_count({"public_metrics": {"retweet_count": 0}}),
            0,
        )


class MissingPublicCountReportTest(unittest.TestCase):
    def test_no_public_metrics_is_noted_and_not_reported_as_zero(self):
        report, payload = run_report([
            post("10", "2026-11-16T08:00:00Z"),
        ])
        self.assertTrue(
            any(MISSING_NOTE in note for note in payload["notes"]),
            payload["notes"],
        )
        self.assertIn(MISSING_NOTE, report)
        self.assertNotIn("0 likes", report)
        self.assertIn("unknown likes", report)

        def prepare(folder):
            dump(folder, "likes_10.json", {
                "data": [user(str(200 + i), f"u{i}") for i in range(15)],
            })

        saved, saved_payload = run_report([
            post("10", "2026-11-16T08:00:00Z"),
        ], prepare)
        self.assertTrue(
            any(MISSING_NOTE in note for note in saved_payload["notes"]),
            saved_payload["notes"],
        )
        self.assertIn(MISSING_NOTE, saved)
        self.assertEqual(saved_payload["likes"], 15)

    def test_retweet_count_notes_missing_reposters(self):
        report, payload = run_report([
            post("10", "2026-11-16T08:00:00Z", {
                "like_count": 0,
                "retweet_count": 5,
                "quote_count": 0,
            }),
        ])
        self.assertIn("reposters not fetched for 1 posts with reposts", report)
        self.assertIn("reposters not fetched for 1 posts with reposts", payload["notes"])
        self.assertFalse(any(MISSING_NOTE in note for note in payload["notes"]))

    def test_real_zero_counts_stay_zero_and_need_no_note(self):
        report, payload = run_report([
            post("10", "2026-11-16T08:00:00Z", {
                "like_count": 0,
                "repost_count": 0,
                "quote_count": 0,
            }),
        ])
        self.assertEqual(payload["notes"], [])
        self.assertNotIn(MISSING_NOTE, report)
        self.assertIn("0 likes, 0 reposts", report)
        self.assertEqual(payload["likes"], 0)
        self.assertEqual(payload["reposts"], 0)


if __name__ == "__main__":
    unittest.main()
