#!/usr/bin/env python3
"""HEAD must contain every commit from the configured upstream ref.

Temporary local git repos only. This file does not call the network.
Commit subjects and identities here are fictional.
"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "check_upstream_sync.py")
UPSTREAM_REF = "upstream/main"
FIRST_MISSING = "Add the first missing upstream note"
SECOND_MISSING = "Add the second missing upstream note"


def git(repo, *args):
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed ({result.returncode}):\n"
            f"{result.stdout}{result.stderr}"
        )
    return result


def write_file(repo, name, text):
    with open(os.path.join(repo, name), "w", encoding="utf-8") as fh:
        fh.write(text)


def commit(repo, name, text, subject):
    write_file(repo, name, text)
    git(repo, "add", name)
    git(repo, "commit", "-m", subject)


def init_repo(repo):
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test User")
    git(repo, "config", "commit.gpgsign", "false")
    commit(repo, "README", "base\n", "Start the local history")
    git(repo, "update-ref", f"refs/remotes/{UPSTREAM_REF}", "HEAD")


def run_check(repo):
    return subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "--upstream",
            UPSTREAM_REF,
            "--head",
            "HEAD",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def advance_upstream(repo):
    git(repo, "checkout", "-b", "upstream-work")
    commit(repo, "one.txt", "one\n", FIRST_MISSING)
    commit(repo, "two.txt", "two\n", SECOND_MISSING)
    git(repo, "update-ref", f"refs/remotes/{UPSTREAM_REF}", "HEAD")
    git(repo, "checkout", "main")


class UpstreamSyncCheckTest(unittest.TestCase):
    def test_up_to_date_branch_exits_zero(self):
        with tempfile.TemporaryDirectory() as repo:
            init_repo(repo)
            result = run_check(repo)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_branch_behind_upstream_by_two_commits_fails(self):
        with tempfile.TemporaryDirectory() as repo:
            init_repo(repo)
            advance_upstream(repo)
            result = run_check(repo)
            output = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn("2", output)
            self.assertIn("Skybatan/x-neighbours:main", output)
            self.assertIn(FIRST_MISSING, output)
            self.assertIn(SECOND_MISSING, output)

    def test_branch_that_merged_upstream_exits_zero(self):
        with tempfile.TemporaryDirectory() as repo:
            init_repo(repo)
            advance_upstream(repo)
            git(repo, "merge", "--no-edit", UPSTREAM_REF)
            result = run_check(repo)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
