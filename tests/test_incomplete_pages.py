#!/usr/bin/env python3
"""Saved pages that still have meta.next_token are unfinished.

Every handle, name, and id in here is fictional. Nothing is a real X account.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = "2026-11-16T12:00:00Z"
INCOMPLETE = "saved page is incomplete"


def dump(folder, name, doc):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def user(uid, username):
    return {"id": uid, "name": username.title(), "username": username}


def post(pid, created, likes=0, text="hello", author="1"):
    return {
        "id": pid,
        "author_id": author,
        "created_at": created,
        "text": text,
        "conversation_id": pid,
        "public_metrics": {
            "like_count": likes,
            "reply_count": 0,
            "repost_count": 0,
            "quote_count": 0,
        },
    }


def run_report(prepare, windows="day", good_neighbours=None):
    tmp = tempfile.mkdtemp(prefix="xn-incomplete-")
    data = os.path.join(tmp, "data")
    out = os.path.join(tmp, "out")
    os.makedirs(data)
    os.makedirs(out)
    prepare(data)
    cmd = [
        sys.executable, os.path.join(ROOT, "x_neighbours.py"),
        "--config", os.path.join(ROOT, "config.example.json"),
        "--handle", "owner",
        "--user-id", "1",
        "--data", data,
        "--out", out,
        "--now", NOW,
        "--windows", windows,
        "--no-picture",
    ]
    if good_neighbours:
        path = os.path.join(tmp, "good_neighbours.json")
        dump(tmp, "good_neighbours.json", {"version": 1, "neighbours": good_neighbours})
        cmd.extend(["--good-neighbours", path])
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    payload = json.loads(result.stdout)[windows]
    with open(payload["report_md"], encoding="utf-8") as fh:
        report = fh.read()
    return report, payload


class IncompletePageNotesTest(unittest.TestCase):
    def test_likes_file_with_next_token_is_noted_even_when_counts_match(self):
        def prepare(folder):
            dump(folder, "posts_1.json", {
                "data": [post("10", "2026-11-16T08:00:00Z", likes=2)],
                "includes": {"users": [user("1", "owner")]},
            })
            dump(folder, "likes_10.json", {
                "data": [user("101", "ada_brook"), user("102", "bea_glen")],
                "meta": {"result_count": 2, "next_token": "page-two"},
            })

        report, payload = run_report(prepare)
        self.assertIn("likes_10.json", report)
        self.assertIn(INCOMPLETE, report)
        self.assertTrue(
            any("likes_10.json" in note and INCOMPLETE in note for note in payload["notes"]),
            payload["notes"],
        )
        self.assertNotIn("likers look truncated", report)

    def test_latest_file_with_next_token_is_not_called_caught_up(self):
        liked = "6011"

        def prepare(folder):
            dump(folder, "posts_1.json", {
                "data": [post("10", "2026-11-16T08:00:00Z", likes=1)],
                "includes": {"users": [user("1", "owner")]},
            })
            dump(folder, "likes_10.json", {
                "data": [user("601", "done_yard")],
            })
            dump(folder, "latest_601.json", {
                "data": [post(
                    liked, "2026-11-16T09:00:00Z",
                    text="Liked and done.", author="601",
                )],
                "includes": {"users": [user("601", "done_yard")]},
                "meta": {"result_count": 1, "next_token": "page-two"},
            })
            dump(folder, "my_likes_1.json", {"data": [{"id": liked}]})

        report, payload = run_report(
            prepare,
            good_neighbours=[{"id": "601", "username": "done_yard", "name": "Done Yard"}],
        )
        self.assertNotIn("You're all caught up with your good neighbours", report)
        self.assertIn("latest_601.json", report)
        self.assertIn(INCOMPLETE, report)
        self.assertTrue(
            any("latest_601.json" in note and INCOMPLETE in note for note in payload["notes"]),
            payload["notes"],
        )

    def test_pages_without_next_token_have_no_incomplete_note(self):
        def prepare(folder):
            dump(folder, "posts_1.json", {
                "data": [post("10", "2026-11-16T08:00:00Z", likes=1)],
                "includes": {"users": [user("1", "owner")]},
                "meta": {"result_count": 1},
            })
            dump(folder, "mentions_1.json", {
                "data": [],
                "meta": {"result_count": 0},
            })
            dump(folder, "likes_10.json", {
                "data": [user("101", "ada_brook")],
                "meta": {"result_count": 1},
            })
            dump(folder, "latest_101.json", {
                "data": [post(
                    "1011", "2026-11-16T09:00:00Z",
                    text="A finished page.", author="101",
                )],
                "includes": {"users": [user("101", "ada_brook")]},
                "meta": {"result_count": 1},
            })

        report, payload = run_report(prepare)
        self.assertNotIn(INCOMPLETE, report)
        self.assertEqual(
            [note for note in payload["notes"] if INCOMPLETE in note],
            [],
        )

    def test_finished_p2_page_clears_the_note_and_allows_caught_up(self):
        liked = "6011"
        later = "6012"

        def prepare(folder):
            dump(folder, "posts_1.json", {
                "data": [post("10", "2026-11-16T08:00:00Z", likes=1)],
                "includes": {"users": [user("1", "owner")]},
            })
            dump(folder, "likes_10.json", {
                "data": [user("601", "done_yard")],
            })
            dump(folder, "latest_601.json", {
                "data": [post(
                    liked, "2026-11-16T09:00:00Z",
                    text="Liked and done.", author="601",
                )],
                "includes": {"users": [user("601", "done_yard")]},
                "meta": {"result_count": 1, "next_token": "page-two"},
            })
            dump(folder, "latest_601_p2.json", {
                "data": [post(
                    later, "2026-11-16T08:00:00Z",
                    text="Also already liked.", author="601",
                )],
                "includes": {"users": [user("601", "done_yard")]},
                "meta": {"result_count": 1},
            })
            dump(folder, "my_likes_1.json", {
                "data": [{"id": liked}, {"id": later}],
            })

        report, payload = run_report(
            prepare,
            good_neighbours=[{"id": "601", "username": "done_yard", "name": "Done Yard"}],
        )
        self.assertNotIn(INCOMPLETE, report)
        self.assertEqual(
            [note for note in payload["notes"] if INCOMPLETE in note],
            [],
        )
        self.assertIn("You're all caught up with your good neighbours", report)

    def test_unfinished_p2_page_is_named_and_blocks_caught_up(self):
        liked = "6011"
        later = "6012"

        def prepare(folder):
            dump(folder, "posts_1.json", {
                "data": [post("10", "2026-11-16T08:00:00Z", likes=1)],
                "includes": {"users": [user("1", "owner")]},
            })
            dump(folder, "likes_10.json", {
                "data": [user("601", "done_yard")],
            })
            dump(folder, "latest_601.json", {
                "data": [post(
                    liked, "2026-11-16T09:00:00Z",
                    text="Liked and done.", author="601",
                )],
                "includes": {"users": [user("601", "done_yard")]},
                "meta": {"result_count": 1, "next_token": "page-two"},
            })
            dump(folder, "latest_601_p2.json", {
                "data": [post(
                    later, "2026-11-16T08:00:00Z",
                    text="Also already liked.", author="601",
                )],
                "includes": {"users": [user("601", "done_yard")]},
                "meta": {"result_count": 1, "next_token": "page-three"},
            })
            dump(folder, "my_likes_1.json", {
                "data": [{"id": liked}, {"id": later}],
            })

        report, payload = run_report(
            prepare,
            good_neighbours=[{"id": "601", "username": "done_yard", "name": "Done Yard"}],
        )
        self.assertNotIn("You're all caught up with your good neighbours", report)
        self.assertIn("latest_601_p2.json", report)
        self.assertIn(INCOMPLETE, report)
        self.assertTrue(
            any(
                "latest_601_p2.json" in note and INCOMPLETE in note
                for note in payload["notes"]
            ),
            payload["notes"],
        )
        self.assertFalse(
            any(
                note.endswith("latest_601.json") and INCOMPLETE in note
                for note in payload["notes"]
            ),
            payload["notes"],
        )


if __name__ == "__main__":
    unittest.main()
