#!/usr/bin/env python3
"""Tone labels change the local score. The report does not print them.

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
import rules
import x_neighbours as xn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME = "100"
OWNER = "owner_handle"
SINCE = xn.ts("2026-11-04T00:00:00Z")
NOW = xn.ts("2026-11-04T18:00:00Z")
HOSTILE = "201"
FRIENDLY = "202"
GROK_AUTHOR = "203"


def dump(folder, name, doc):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def user(uid, username, name):
    return {"id": uid, "username": username, "name": name}


def reply(pid, author, created, text, parent, root):
    return {
        "id": pid,
        "author_id": author,
        "created_at": created,
        "text": text,
        "in_reply_to_user_id": ME,
        "conversation_id": root,
        "referenced_tweets": [{"type": "replied_to", "id": parent}],
    }


def build():
    folder = tempfile.mkdtemp(prefix="xn-labels-")
    hostile = [
        reply("6101", HOSTILE, "2026-11-04T10:00:00Z", "nope", "5001", "5001"),
        reply("6102", HOSTILE, "2026-11-04T10:10:00Z", "no thanks", "5001", "5001"),
        reply("6103", HOSTILE, "2026-11-04T12:00:00Z", "still no", "5001", "5001"),
        reply("6104", HOSTILE, "2026-11-04T12:10:00Z", "stop that", "5001", "5001"),
        reply("6105", HOSTILE, "2026-11-04T12:20:00Z", "not this", "5001", "5001"),
        reply("6106", HOSTILE, "2026-11-04T12:30:00Z", "go away", "5003", "5003"),
    ]
    friendly = [
        reply("6201", FRIENDLY, "2026-11-04T13:00:00Z", "glad you posted", "5002", "5002"),
        reply("6202", FRIENDLY, "2026-11-04T13:10:00Z", "thanks for writing", "5002", "5002"),
        reply("6203", FRIENDLY, "2026-11-04T13:20:00Z", "one more note", "5002", "5002"),
    ]
    grok = reply("6301", GROK_AUTHOR, "2026-11-04T14:00:00Z", "@grok hello", "5001", "5001")
    dump(folder, "posts_1.json", {
        "data": [
            {
                "id": "5001",
                "author_id": ME,
                "created_at": "2026-11-04T09:00:00Z",
                "text": "Owner original.",
                "conversation_id": "5001",
            },
            {
                "id": "5002",
                "author_id": ME,
                "created_at": "2026-11-04T09:30:00Z",
                "text": "Another original.",
                "conversation_id": "5002",
            },
            {
                "id": "5003",
                "author_id": ME,
                "created_at": "2026-11-04T09:40:00Z",
                "text": "A third original.",
                "conversation_id": "5003",
            },
            {
                "id": "5101",
                "author_id": ME,
                "created_at": "2026-11-04T11:00:00Z",
                "text": "Owner came back.",
                "conversation_id": "5001",
                "in_reply_to_user_id": HOSTILE,
                "referenced_tweets": [{"type": "replied_to", "id": "6101"}],
            },
        ],
        "includes": {"users": [user(ME, OWNER, "Owner")]},
    })
    dump(folder, "mentions_1.json", {
        "data": hostile + friendly + [grok],
        "includes": {"users": [
            user(HOSTILE, "sample_user_1", "Sample One"),
            user(FRIENDLY, "sample_user_2", "Sample Two"),
            user(GROK_AUTHOR, "sample_user_3", "Sample Three"),
        ]},
    })
    dump(folder, "followers_1.json", {"data": [
        user(HOSTILE, "sample_user_1", "Sample One"),
        user(FRIENDLY, "sample_user_2", "Sample Two"),
    ]})
    dump(folder, "following_1.json", {"data": [
        user(HOSTILE, "sample_user_1", "Sample One"),
        user(FRIENDLY, "sample_user_2", "Sample Two"),
    ]})
    tones = os.path.join(folder, "reply_tones.csv")
    with open(tones, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["post_id", "tone"])
        writer.writeheader()
        for pid in ("6101", "6102", "6103", "6104", "6105", "6106"):
            writer.writerow({"post_id": pid, "tone": "negative"})
        writer.writerow({"post_id": "6201", "tone": "positive"})
        writer.writerow({"post_id": "6202", "tone": "positive"})
        writer.writerow({"post_id": "6301", "tone": "neutral"})
    return folder, tones


class ToneScoreTest(unittest.TestCase):
    def setUp(self):
        self.folder, self.tones = build()
        self.data = xn.Data(self.folder, ME)
        self.labels = xn.load_reply_tones(self.tones)

    def activity(self, **extra):
        weights = dict(
            mutual_bonus=2,
            author_engaged_bonus=1,
            thread_reply_factor=0,
            negative_reply_weight=-3,
            tone_labels=self.labels,
            owner_handle=OWNER,
        )
        weights.update(extra)
        return xn.build_activity(
            self.data, SINCE, NOW, 10, 1, 3, "both", NOW, **weights)

    def test_defaults_and_a_missing_file(self):
        with open(os.path.join(ROOT, "config.example.json"), encoding="utf-8") as fh:
            example = json.load(fh)
        self.assertEqual(example["negative_reply_weight"], -3)
        self.assertLess(example["negative_reply_weight"], 0)
        self.assertEqual(rules.as_dict()["negative_reply_weight"], -3)
        self.assertEqual(xn.resolve_weights({})["negative_reply_weight"], -3)
        self.assertEqual(xn.load_reply_tones(""), {})
        self.assertEqual(xn.load_reply_tones(os.path.join(self.folder, "missing.csv")), {})

    def test_hostile_mutual_ranks_below_and_is_not_suggested(self):
        rows = xn.reply_text_rows(self.data, SINCE, NOW, OWNER)
        missing = xn.unlabelled_reply_ids(rows, self.labels)
        self.assertEqual(missing, ["6203"])
        activity = self.activity()
        # Six negative replies score -3 each. No mutual bonus and no owner-reply bonus.
        self.assertEqual(activity["ranked"][HOSTILE], -18)
        # Two labelled replies and one unlabelled reply, each 3, plus mutual bonus 2.
        self.assertEqual(activity["ranked"][FRIENDLY], 15)
        order = [uid for uid, _score in activity["ranked"].most_common()]
        self.assertLess(order.index(FRIENDLY), order.index(HOSTILE))
        self.assertNotIn(GROK_AUTHOR, activity["ranked"])
        suggestions = xn.suggest_good_neighbours(activity, [])
        suggested = {person["id"] for person in suggestions}
        self.assertIn(FRIENDLY, suggested)
        self.assertNotIn(HOSTILE, suggested)
        self.assertNotIn(GROK_AUTHOR, suggested)
        kept = {row["post_id"] for row in rows}
        self.assertTrue({"6101", "6301", "6203"} <= kept)
        grok = next(row for row in rows if row["post_id"] == "6301")
        self.assertEqual(grok["addresses"], "grok_only")

    def test_without_labels_every_reply_stays_neutral(self):
        activity = self.activity(tone_labels={}, author_engaged_bonus=0)
        # Unlabelled replies use reply_weight. Mutual bonus still applies.
        self.assertEqual(activity["ranked"][HOSTILE], 6 * 3 + 6 * 2)
        self.assertEqual(activity["ranked"][FRIENDLY], 3 * 3 + 3 * 2)

    def test_open_items_skip_negative_replies_and_the_report_hides_labels(self):
        out = tempfile.mkdtemp(prefix="xn-labels-out-")
        result = subprocess.run(
            [
                sys.executable, os.path.join(ROOT, "x_neighbours.py"),
                "--config", os.path.join(ROOT, "config.example.json"),
                "--handle", OWNER,
                "--user-id", ME,
                "--data", self.folder,
                "--tone-labels", self.tones,
                "--out", out,
                "--now", "2026-11-04T18:00:00Z",
                "--windows", "day",
                "--no-picture",
            ],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)["day"]
        self.assertEqual(payload["unlabelled_replies"], ["6203"])
        self.assertIn("1 reply has no label yet", payload["notes"])
        with open(payload["report_md"], encoding="utf-8") as fh:
            report = fh.read()
        with open(payload["page_model"], encoding="utf-8") as fh:
            page = fh.read()
        for text in (report, page, result.stdout):
            self.assertNotIn("-3", text)
            lowered = text.lower()
            self.assertNotIn("negative", lowered)
            self.assertNotIn("positive", lowered)
            self.assertNotIn("neutral", lowered)
            self.assertNotIn("tone", lowered)
        self.assertIn("1 reply has no label yet", report)
        suggestions = {person["id"] for person in payload["suggest_good_neighbours"]}
        self.assertNotIn(HOSTILE, suggestions)
        self.assertIn(FRIENDLY, suggestions)
        with open(payload["open_items"], newline="", encoding="utf-8") as fh:
            waiting = [row for row in csv.DictReader(fh) if row["kind"] == "first_reply"]
        handles = {row["handle"] for row in waiting}
        self.assertIn("sample_user_2", handles)
        self.assertNotIn("sample_user_1", handles)
        with open(payload["reply_texts"], newline="", encoding="utf-8") as fh:
            reply_ids = {row["post_id"] for row in csv.DictReader(fh)}
        self.assertIn("6101", reply_ids)
        self.assertIn("6301", reply_ids)


if __name__ == "__main__":
    unittest.main()
