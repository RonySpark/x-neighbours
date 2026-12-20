#!/usr/bin/env python3
"""A broken my_likes file is named, and engagement is not treated as complete.

Every handle, name, and id in here is fictional. Nothing is a real X account.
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
SKIPPED = "skipped broken file"
LIKED = "50"
NEIGHBOUR = {"id": "601", "username": "done_yard", "name": "Done Yard"}


def dump(folder, name, doc):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def dump_text(folder, name, text):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        fh.write(text)


def user(uid, username):
    return {"id": uid, "name": username.title(), "username": username}


def post(pid, created, text="hello", author="1"):
    return {
        "id": pid,
        "author_id": author,
        "created_at": created,
        "text": text,
        "conversation_id": pid,
        "public_metrics": {
            "like_count": 0,
            "reply_count": 0,
            "repost_count": 0,
            "quote_count": 0,
        },
    }


def prepare_liked_original(folder, likes_text=None, likes_doc=None):
    dump(folder, "posts_1.json", {
        "data": [post("10", "2026-11-16T08:00:00Z")],
        "includes": {"users": [user("1", "owner")]},
    })
    dump(folder, "likes_10.json", {
        "data": [user("601", "done_yard")],
    })
    dump(folder, "latest_601.json", {
        "data": [post(
            LIKED, "2026-11-16T09:00:00Z",
            text="Liked and done.", author="601",
        )],
        "includes": {"users": [user("601", "done_yard")]},
    })
    if likes_doc is not None:
        dump(folder, "my_likes_1.json", likes_doc)
    if likes_text is not None:
        dump_text(folder, "my_likes_1.json", likes_text)


def run_report(prepare):
    tmp = tempfile.mkdtemp(prefix="xn-broken-likes-")
    data = os.path.join(tmp, "data")
    out = os.path.join(tmp, "out")
    os.makedirs(data)
    os.makedirs(out)
    prepare(data)
    path = os.path.join(tmp, "good_neighbours.json")
    dump(tmp, "good_neighbours.json", {"version": 1, "neighbours": [NEIGHBOUR]})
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
        "--good-neighbours", path,
    ]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    payload = json.loads(result.stdout)["day"]
    with open(payload["report_md"], encoding="utf-8") as fh:
        report = fh.read()
    loaded = xn.Data(data, "1")
    return report, payload, loaded


class BrokenMyLikesTest(unittest.TestCase):
    def test_valid_my_likes_hides_already_liked_post(self):
        def prepare(folder):
            prepare_liked_original(folder, likes_doc={"data": [{"id": LIKED}]})

        report, payload, loaded = run_report(prepare)
        self.assertIn(LIKED, loaded.engaged)
        self.assertNotIn("Liked and done.", report)
        self.assertIn("You're all caught up with your good neighbours", report)
        self.assertNotIn(SKIPPED, report)
        self.assertEqual(
            [note for note in payload["notes"] if SKIPPED in note],
            [],
        )
        self.assertTrue(loaded.engagement_complete)

    def test_broken_my_likes_is_noted_and_engagement_is_incomplete(self):
        def prepare(folder):
            prepare_liked_original(folder, likes_text='{"data": [{"id": "50"')

        report, payload, loaded = run_report(prepare)
        self.assertNotIn(LIKED, loaded.engaged)
        self.assertIn("Liked and done.", report)
        self.assertIn("my_likes_1.json", report)
        self.assertIn(SKIPPED, report)
        self.assertTrue(
            any("my_likes_1.json" in note and SKIPPED in note for note in payload["notes"]),
            payload["notes"],
        )
        self.assertFalse(loaded.engagement_complete)
        self.assertNotIn("You're all caught up with your good neighbours", report)

    def test_broken_my_likes_does_not_call_an_empty_list_caught_up(self):
        def prepare(folder):
            dump(folder, "posts_1.json", {
                "data": [post("10", "2026-11-16T08:00:00Z")],
                "includes": {"users": [user("1", "owner")]},
            })
            dump(folder, "likes_10.json", {
                "data": [user("601", "done_yard")],
            })
            reply = post(
                "6011", "2026-11-16T09:00:00Z",
                text="Only a reply.", author="601",
            )
            reply["conversation_id"] = "1"
            reply["referenced_posts"] = [{"type": "replied_to", "id": "1"}]
            dump(folder, "latest_601.json", {
                "data": [reply],
                "includes": {"users": [user("601", "done_yard")]},
            })
            dump_text(folder, "my_likes_1.json", "{not json")

        report, payload, loaded = run_report(prepare)
        self.assertFalse(loaded.engagement_complete)
        self.assertIn("my_likes_1.json", report)
        self.assertIn(SKIPPED, report)
        self.assertTrue(
            any("my_likes_1.json" in note and SKIPPED in note for note in payload["notes"]),
            payload["notes"],
        )
        self.assertNotIn("You're all caught up with your good neighbours", report)


if __name__ == "__main__":
    unittest.main()
