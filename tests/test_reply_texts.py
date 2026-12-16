#!/usr/bin/env python3
"""Reply text file, and report quotes that are no longer cut at 90 characters.

Handles, ids, and post text here are fictional. Nothing in this file is a real account.
"""
import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import x_neighbours as xn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME = "100"
OWNER = "owner_handle"
SINCE = xn.ts("2026-11-04T00:00:00Z")
NOW = xn.ts("2026-11-04T18:00:00Z")
FULL_NOTE = "Full note text that replaces the short preview in the reply file."
LONGISH = (
    "A reply that runs past ninety characters so the report can show "
    "the whole sentence instead of cutting it off here."
)
VERY_LONG = ("alpha " * 150).strip()


def dump(folder, name, doc):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def user(uid, username, name):
    return {"id": uid, "username": username, "name": name}


def build_folder():
    folder = tempfile.mkdtemp(prefix="xn-replies-")
    dump(folder, "posts_1.json", {
        "data": [
            {
                "id": "5001",
                "author_id": ME,
                "created_at": "2026-11-04T09:00:00Z",
                "text": "Owner original post.",
                "conversation_id": "5001",
            },
            {
                "id": "5002",
                "author_id": ME,
                "created_at": "2026-11-04T12:00:00Z",
                "text": "Owner came back.",
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "6001"}],
            },
        ],
        "includes": {"users": [user(ME, OWNER, "Owner")]},
    })
    dump(folder, "mentions_1.json", {
        "data": [
            {
                "id": "6001",
                "author_id": "201",
                "created_at": "2026-11-04T10:00:00Z",
                "text": "Short preview.",
                "note_tweet": {"text": FULL_NOTE},
                "in_reply_to_user_id": ME,
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "5001"}],
            },
            {
                "id": "6002",
                "author_id": "201",
                "created_at": "2026-11-04T13:00:00Z",
                "text": "Deeper in the thread.",
                "in_reply_to_user_id": ME,
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "6001"}],
            },
            {
                "id": "6003",
                "author_id": "202",
                "created_at": "2026-11-04T11:00:00Z",
                "text": "@grok what about this",
                "in_reply_to_user_id": ME,
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "5001"}],
            },
            {
                "id": "6004",
                "author_id": "203",
                "created_at": "2026-11-04T11:10:00Z",
                "text": "@sample_user_1 only you",
                "in_reply_to_user_id": ME,
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "5001"}],
            },
            {
                "id": "6005",
                "author_id": "201",
                "created_at": "2026-11-04T11:20:00Z",
                "text": f"@{OWNER} @grok both",
                "in_reply_to_user_id": "202",
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "6003"}],
            },
            {
                "id": "6006",
                "author_id": "201",
                "created_at": "2026-11-04T14:00:00Z",
                "text": LONGISH,
                "in_reply_to_user_id": ME,
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "5001"}],
            },
            {
                "id": "6007",
                "author_id": "202",
                "created_at": "2026-11-04T14:10:00Z",
                "text": VERY_LONG,
                "in_reply_to_user_id": ME,
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "5001"}],
            },
            {
                "id": "6008",
                "author_id": "203",
                "created_at": "2026-11-04T16:00:00Z",
                "text": LONGISH,
                "in_reply_to_user_id": ME,
                "conversation_id": "5001",
                "referenced_tweets": [{"type": "replied_to", "id": "5001"}],
            },
        ],
        "includes": {"users": [
            user("201", "sample_user_1", "Sample One"),
            user("202", "sample_user_2", "Sample Two"),
            user("203", "sample_user_3", "Sample Three"),
        ]},
    })
    dump(folder, "quotes_5001.json", {
        "data": [{
            "id": "7001",
            "author_id": "203",
            "created_at": "2026-11-04T15:00:00Z",
            "text": "Quoting the original.",
            "conversation_id": "7001",
            "referenced_tweets": [{"type": "quoted", "id": "5001"}],
        }],
        "includes": {"users": [user("203", "sample_user_3", "Sample Three")]},
    })
    return folder


class ReplyTextFileTest(unittest.TestCase):
    def test_lengths_used_by_the_report(self):
        self.assertGreater(len(LONGISH), 90)
        self.assertLessEqual(len(LONGISH), xn.QUOTE_LAYOUT_CHARS)
        self.assertGreater(len(VERY_LONG), xn.QUOTE_LAYOUT_CHARS)

    def test_csv_has_one_row_per_reply_or_quote(self):
        data = xn.Data(build_folder(), ME)
        rows = xn.reply_text_rows(data, SINCE, NOW, OWNER)
        by_id = {row["post_id"]: row for row in rows}
        self.assertEqual(
            list(rows[0].keys()) if False else list(xn.REPLY_TEXT_FIELDS),
            ["author_handle", "author_id", "post_id", "post_url", "text",
             "replied_to_post_id", "depth", "addresses", "owner_replied_back"],
        )
        self.assertEqual(
            set(by_id),
            {"6001", "6002", "6003", "6004", "6005", "6006", "6007", "6008", "7001"},
        )
        note = by_id["6001"]
        self.assertEqual(note["author_handle"], "sample_user_1")
        self.assertEqual(note["author_id"], "201")
        self.assertEqual(note["text"], FULL_NOTE)
        self.assertNotEqual(note["text"], "Short preview.")
        self.assertEqual(note["replied_to_post_id"], "5001")
        self.assertEqual(note["depth"], "1")
        self.assertEqual(note["addresses"], "owner")
        self.assertEqual(note["owner_replied_back"], "yes")
        self.assertEqual(note["post_url"], "https://x.com/sample_user_1/status/6001")
        self.assertEqual(by_id["6002"]["depth"], "2")
        self.assertEqual(by_id["6002"]["replied_to_post_id"], "6001")
        self.assertEqual(by_id["6002"]["owner_replied_back"], "no")
        self.assertEqual(by_id["6003"]["addresses"], "grok_only")
        self.assertEqual(by_id["6004"]["addresses"], "others_only")
        self.assertEqual(by_id["6005"]["addresses"], "owner")
        self.assertEqual(by_id["6005"]["depth"], "2")
        self.assertEqual(by_id["7001"]["depth"], "1")
        self.assertEqual(by_id["7001"]["replied_to_post_id"], "5001")
        self.assertEqual(by_id["7001"]["text"], "Quoting the original.")
        self.assertEqual(by_id["7001"]["addresses"], "owner")

    def test_run_writes_reply_texts_beside_the_report(self):
        folder = build_folder()
        out = tempfile.mkdtemp(prefix="xn-reply-out-")
        result = subprocess.run(
            [
                sys.executable, os.path.join(ROOT, "x_neighbours.py"),
                "--config", os.path.join(ROOT, "config.example.json"),
                "--handle", OWNER,
                "--user-id", ME,
                "--data", folder,
                "--out", out,
                "--now", "2026-11-04T18:00:00Z",
                "--windows", "day",
                "--no-picture",
            ],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)["day"]
        path = payload["reply_texts"]
        self.assertEqual(os.path.basename(path), "reply_texts.csv")
        self.assertTrue(path.startswith(os.path.abspath(out)))
        with open(path, newline="", encoding="utf-8") as fh:
            found = list(csv.DictReader(fh))
        self.assertEqual(
            list(found[0].keys()),
            ["author_handle", "author_id", "post_id", "post_url", "text",
             "replied_to_post_id", "depth", "addresses", "owner_replied_back"],
        )
        note = next(row for row in found if row["post_id"] == "6001")
        self.assertEqual(note["text"], FULL_NOTE)


class ReportQuoteTest(unittest.TestCase):
    def test_short_reply_is_quoted_in_full_and_a_long_one_links(self):
        data = xn.Data(build_folder(), ME)
        activity = xn.build_activity(
            data, SINCE, NOW, 10, 1, 3, "both", NOW)
        path = os.path.join(tempfile.mkdtemp(prefix="xn-quote-"), "report.md")
        xn.write_chat_report(activity, path, OWNER, SINCE, NOW, "Last 24 hours", window="day")
        with open(path, encoding="utf-8") as fh:
            report = fh.read()
        self.assertIn(LONGISH, report)
        self.assertNotIn("…", report)
        self.assertNotIn(VERY_LONG, report)
        self.assertIn("[Read the post](https://x.com/sample_user_2/status/6007)", report)


if __name__ == "__main__":
    unittest.main()
