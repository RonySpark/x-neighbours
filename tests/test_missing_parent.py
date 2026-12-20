#!/usr/bin/env python3
"""A mention with no parent id is not scored as a guessed thread reply.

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
MISSING_PARENT = "mention had no parent id"


def dump(folder, name, doc):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def user(uid, username):
    return {"id": uid, "name": username.title(), "username": username}


def owner_post():
    return {
        "id": "10",
        "author_id": "1",
        "created_at": "2026-11-16T08:00:00Z",
        "text": "owner original",
        "conversation_id": "10",
        "public_metrics": {
            "like_count": 0,
            "reply_count": 1,
            "repost_count": 0,
            "quote_count": 0,
        },
    }


def mention(with_parent):
    row = {
        "id": "20",
        "author_id": "101",
        "created_at": "2026-11-16T09:00:00Z",
        "text": "a reply to the owner",
        "in_reply_to_user_id": "1",
        "conversation_id": "10",
    }
    if with_parent:
        row["referenced_tweets"] = [{"type": "replied_to", "id": "10"}]
    return row


def prepare(folder, with_parent):
    dump(folder, "posts_1.json", {
        "data": [owner_post()],
        "includes": {"users": [user("1", "owner")]},
    })
    dump(folder, "mentions_1.json", {
        "data": [mention(with_parent)],
        "includes": {"users": [user("101", "ada_brook")]},
    })


def run_report(with_parent):
    tmp = tempfile.mkdtemp(prefix="xn-parent-")
    data = os.path.join(tmp, "data")
    out = os.path.join(tmp, "out")
    os.makedirs(data)
    os.makedirs(out)
    prepare(data, with_parent)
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
    ]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    payload = json.loads(result.stdout)["day"]
    with open(payload["report_md"], encoding="utf-8") as fh:
        report = fh.read()
    activity_data = xn.Data(data, "1")
    since = xn.ts("2026-11-15T12:00:00Z")
    now = xn.ts(NOW)
    activity = xn.build_activity(
        activity_data, since, now, 10, 1, 3, "both", now,
        thread_reply_factor=0.5, author_engaged_bonus=0)
    return report, payload, activity


class MissingParentMentionTest(unittest.TestCase):
    def test_mention_with_parent_id_lists_the_reply_and_scores_full_weight(self):
        report, payload, activity = run_report(with_parent=True)
        self.assertEqual(activity["totals"]["replies"], 1)
        self.assertEqual(activity["ranked"]["101"], 3)
        self.assertIn("a reply to the owner", report)
        self.assertNotIn(MISSING_PARENT, report)
        self.assertEqual(
            [note for note in payload["notes"] if MISSING_PARENT in note],
            [],
        )

    def test_mention_without_parent_id_gets_no_thread_credit_and_a_note(self):
        report, payload, activity = run_report(with_parent=False)
        self.assertEqual(activity["totals"]["replies"], 0)
        self.assertEqual(activity["ranked"].get("101", 0), 0)
        self.assertNotIn("a reply to the owner", report)
        self.assertIn(MISSING_PARENT, report)
        self.assertTrue(
            any(MISSING_PARENT in note for note in payload["notes"]),
            payload["notes"],
        )


if __name__ == "__main__":
    unittest.main()
