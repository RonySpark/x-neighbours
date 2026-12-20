#!/usr/bin/env python3
"""Negative tone labels stay out of the Replies section.

Handles, names, ids, and post text here are fictional. Nothing in this file is a real account.
"""
import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME = "900"
OWNER = "demo_owner"
NOW = "2026-11-16T12:00:00Z"

WAITING_NEG = "801"
ANSWERED_NEG = "802"
POSITIVE = "803"
NEUTRAL = "804"
UNLABELLED = "805"
MIXED = "806"

TEXT_WAITING_NEG = "This take misses the point."
TEXT_ANSWERED_NEG = "Still not convinced by this."
TEXT_POSITIVE = "Glad you posted this."
TEXT_NEUTRAL = "Noted for later."
TEXT_UNLABELLED = "Saw this on the step."
TEXT_MIXED_NEG = "Please stop posting that."
TEXT_MIXED_POS = "The earlier note was kind."


def dump(folder, name, doc):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def user(uid, username, name):
    return {"id": uid, "username": username, "name": name}


def reply(pid, author, created, text, parent):
    return {
        "id": pid,
        "author_id": author,
        "created_at": created,
        "text": text,
        "in_reply_to_user_id": ME,
        "conversation_id": parent,
        "referenced_tweets": [{"type": "replied_to", "id": parent}],
    }


def replies_block(report):
    return report.split("### 👋 Replies", 1)[1]


def page_replies_text(page):
    chunks = []
    for block in page.get("blocks") or []:
        if block.get("heading") == "👋 Replies":
            chunks.append(json.dumps(block, ensure_ascii=False))
    return "\n".join(chunks)


class NegativeRepliesSectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="xn-neg-replies-")
        dump(cls.folder, "posts_1.json", {
            "data": [
                {
                    "id": "1001",
                    "author_id": ME,
                    "created_at": "2026-11-15T09:00:00Z",
                    "text": "Morning light on the step.",
                    "conversation_id": "1001",
                },
                {
                    "id": "1102",
                    "author_id": ME,
                    "created_at": "2026-11-15T14:00:00Z",
                    "text": "Thanks for writing.",
                    "conversation_id": "1001",
                    "in_reply_to_user_id": ANSWERED_NEG,
                    "referenced_tweets": [{"type": "replied_to", "id": "702"}],
                },
            ],
            "includes": {"users": [user(ME, OWNER, "Demo Owner")]},
        })
        dump(cls.folder, "mentions_1.json", {
            "data": [
                reply("701", WAITING_NEG, "2026-11-15T10:00:00Z", TEXT_WAITING_NEG, "1001"),
                reply("702", ANSWERED_NEG, "2026-11-15T11:00:00Z", TEXT_ANSWERED_NEG, "1001"),
                reply("703", POSITIVE, "2026-11-15T12:00:00Z", TEXT_POSITIVE, "1001"),
                reply("704", NEUTRAL, "2026-11-15T13:00:00Z", TEXT_NEUTRAL, "1001"),
                reply("705", UNLABELLED, "2026-11-15T15:00:00Z", TEXT_UNLABELLED, "1001"),
                reply("706", MIXED, "2026-11-15T16:00:00Z", TEXT_MIXED_POS, "1001"),
                reply("707", MIXED, "2026-11-15T17:00:00Z", TEXT_MIXED_NEG, "1001"),
            ],
            "includes": {"users": [
                user(WAITING_NEG, "harsh_lane", "Harsh Lane"),
                user(ANSWERED_NEG, "harsh_moss", "Harsh Moss"),
                user(POSITIVE, "glad_brook", "Glad Brook"),
                user(NEUTRAL, "calm_wren", "Calm Wren"),
                user(UNLABELLED, "plain_nia", "Plain Nia"),
                user(MIXED, "mixed_kit", "Mixed Kit"),
            ]},
        })
        cls.tones = os.path.join(cls.folder, "reply_tones.csv")
        with open(cls.tones, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=["post_id", "tone"])
            writer.writeheader()
            writer.writerow({"post_id": "701", "tone": "negative"})
            writer.writerow({"post_id": "702", "tone": "negative"})
            writer.writerow({"post_id": "703", "tone": "positive"})
            writer.writerow({"post_id": "704", "tone": "neutral"})
            writer.writerow({"post_id": "706", "tone": "positive"})
            writer.writerow({"post_id": "707", "tone": "negative"})
        cls.out = tempfile.mkdtemp(prefix="xn-neg-replies-out-")
        result = subprocess.run(
            [
                sys.executable, os.path.join(ROOT, "x_neighbours.py"),
                "--config", os.path.join(ROOT, "config.example.json"),
                "--handle", OWNER,
                "--user-id", ME,
                "--data", cls.folder,
                "--tone-labels", cls.tones,
                "--out", cls.out,
                "--now", NOW,
                "--windows", "week",
                "--no-picture",
            ],
            cwd=ROOT, capture_output=True, text=True,
        )
        if result.returncode != 0:
            raise AssertionError(result.stderr)
        cls.payload = json.loads(result.stdout)["week"]
        with open(cls.payload["report_md"], encoding="utf-8") as fh:
            cls.report = fh.read()
        with open(cls.payload["page_model"], encoding="utf-8") as fh:
            cls.page = json.load(fh)
        with open(cls.payload["more_json"], encoding="utf-8") as fh:
            cls.more = json.load(fh)
        with open(cls.payload["open_items"], newline="", encoding="utf-8") as fh:
            cls.open_items = list(csv.DictReader(fh))
        cls.block = replies_block(cls.report)
        cls.page_replies = page_replies_text(cls.page)

    def test_negative_waiting_and_answered_replies_leave_the_replies_section(self):
        for text in (TEXT_WAITING_NEG, TEXT_ANSWERED_NEG, TEXT_MIXED_NEG):
            self.assertNotIn(text, self.block)
            self.assertNotIn(text, self.page_replies)
        self.assertNotIn("harsh_lane", self.block)
        self.assertNotIn("harsh_moss", self.block)
        self.assertNotIn("Harsh Lane", self.block)
        self.assertNotIn("Harsh Moss", self.block)
        self.assertNotIn("already answered", self.block)
        answered_more = [row["text"] for row in self.more.get("greetings_answered") or []]
        self.assertNotIn(TEXT_ANSWERED_NEG, answered_more)
        waiting_more = [row["text"] for row in self.more.get("greetings_unanswered") or []]
        self.assertNotIn(TEXT_WAITING_NEG, waiting_more)
        self.assertNotIn(TEXT_MIXED_NEG, waiting_more)

    def test_positive_neutral_and_unlabelled_replies_still_appear(self):
        for text in (TEXT_POSITIVE, TEXT_NEUTRAL, TEXT_UNLABELLED, TEXT_MIXED_POS):
            self.assertIn(text, self.block)
            self.assertIn(text, self.page_replies)
        self.assertIn("glad_brook", self.block)
        self.assertIn("calm_wren", self.block)
        self.assertIn("plain_nia", self.block)
        self.assertIn("mixed_kit", self.block)
        self.assertEqual(self.block.count("Not replied yet"), 4)
        self.assertIn("4 replies to answer", self.page["headline"])

    def test_mixed_user_keeps_the_non_negative_reply(self):
        self.assertIn(TEXT_MIXED_POS, self.block)
        self.assertNotIn(TEXT_MIXED_NEG, self.block)
        self.assertIn("Mixed Kit", self.block)
        mixed_waiting = [
            row for row in self.open_items
            if row["kind"] == "first_reply" and row["handle"] == "mixed_kit"
        ]
        self.assertEqual(len(mixed_waiting), 1)
        self.assertIn(TEXT_MIXED_POS, mixed_waiting[0]["reason"])
        self.assertNotIn(TEXT_MIXED_NEG, mixed_waiting[0]["reason"])

    def test_replies_waiting_matches_open_items(self):
        waiting = [row for row in self.open_items if row["kind"] == "first_reply"]
        handles = {row["handle"] for row in waiting}
        self.assertEqual(handles, {"glad_brook", "calm_wren", "plain_nia", "mixed_kit"})
        self.assertNotIn("harsh_lane", handles)
        self.assertNotIn("harsh_moss", handles)
        self.assertEqual(self.block.count("Not replied yet"), len(waiting))


if __name__ == "__main__":
    unittest.main()
