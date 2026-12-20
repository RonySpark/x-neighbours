#!/usr/bin/env python3
"""save_raw.py stdout stays a short summary and never prints raw meta.

Handles, names, ids, and tokens in this file are fictional. Nothing is a real
X account or a live pagination token.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "save_raw.py")
DATA = os.path.join(ROOT, "data")

# Distinct from any live token shape; used only to prove stdout stays clean.
FICTIONAL_TOKEN = "fictional-page-token-9f3a"


def dump(path, doc):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def run_save(src, stem):
    return subprocess.run(
        [sys.executable, SCRIPT, src, stem],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


class SaveRawStdoutTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="xn-save-raw-stdout-")
        self.written = []

    def tearDown(self):
        for path in self.written:
            if os.path.isfile(path):
                os.remove(path)
        shutil.rmtree(self.folder)

    def save(self, payload, stem):
        src = os.path.join(self.folder, stem + "-input.json")
        dump(src, payload)
        out = os.path.join(DATA, stem + ".json")
        self.written.append(out)
        result = run_save(src, stem)
        return result, out

    def assert_clean_stdout(self, stdout, meta):
        self.assertNotIn("next_token", stdout)
        self.assertNotIn(FICTIONAL_TOKEN, stdout)
        self.assertNotIn(json.dumps(meta), stdout)
        self.assertNotIn(str(meta), stdout)
        self.assertNotIn("'meta'", stdout)
        self.assertNotIn('"meta"', stdout)

    def test_next_token_stays_on_disk_and_off_stdout(self):
        payload = {
            "data": [
                {
                    "id": "101",
                    "author_id": "900",
                    "created_at": "2026-11-01T12:00:00Z",
                    "text": "hello from a fictional page",
                },
                {
                    "id": "102",
                    "author_id": "900",
                    "created_at": "2026-11-01T13:00:00Z",
                    "text": "second fictional post",
                },
            ],
            "meta": {"result_count": 2, "next_token": FICTIONAL_TOKEN},
        }
        result, out = self.save(payload, "save_raw_stdout_more")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.isfile(out))
        with open(out, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved, payload)
        self.assertEqual(saved["meta"]["next_token"], FICTIONAL_TOKEN)

        stdout = result.stdout
        self.assert_clean_stdout(stdout, payload["meta"])
        self.assertIn("save_raw_stdout_more", stdout)
        self.assertIn("2", stdout)
        self.assertRegex(stdout, r"has_more\s*[=:]?\s*(True|true|yes|1)\b")

    def test_finished_page_reports_has_more_false_without_meta(self):
        payload = {
            "data": [
                {
                    "id": "201",
                    "author_id": "900",
                    "created_at": "2026-11-02T09:00:00Z",
                    "text": "last fictional page",
                }
            ],
            "meta": {"result_count": 1, "next_token": None},
        }
        result, out = self.save(payload, "save_raw_stdout_done")
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(out, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved, payload)

        stdout = result.stdout
        self.assert_clean_stdout(stdout, payload["meta"])
        self.assertIn("save_raw_stdout_done", stdout)
        self.assertIn("1", stdout)
        self.assertRegex(stdout, r"has_more\s*[=:]?\s*(False|false|no|0)\b")
