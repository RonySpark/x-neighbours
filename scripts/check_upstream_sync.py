#!/usr/bin/env python3
"""Fail when HEAD is missing commits from Skybatan/x-neighbours:main.

The GitHub Actions job fetches that branch into a local ref first. This
script only reads git history. It does not call the network.
"""
import argparse
import subprocess
import sys

UPSTREAM_LABEL = "Skybatan/x-neighbours:main"


def git(args):
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Check that HEAD already contains every commit from upstream."
    )
    parser.add_argument("--upstream", default="upstream/main")
    parser.add_argument("--head", default="HEAD")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    range_spec = f"{args.head}..{args.upstream}"

    count_proc = git(["rev-list", "--count", range_spec])
    if count_proc.returncode != 0:
        sys.stderr.write(count_proc.stderr or "git rev-list --count failed\n")
        return 2

    try:
        behind = int((count_proc.stdout or "0").strip() or "0")
    except ValueError:
        sys.stderr.write(
            f"git rev-list --count printed a non-integer: {count_proc.stdout!r}\n"
        )
        return 2

    if behind == 0:
        print(f"{args.head} already contains every commit from {UPSTREAM_LABEL}.")
        return 0

    log_proc = git(["log", "--oneline", range_spec])
    if log_proc.returncode != 0:
        sys.stderr.write(log_proc.stderr or "git log --oneline failed\n")
        return 2

    noun = "commit" if behind == 1 else "commits"
    missing = log_proc.stdout if log_proc.stdout.endswith("\n") else log_proc.stdout + "\n"
    sys.stderr.write(
        f"This branch is {behind} {noun} behind {UPSTREAM_LABEL}.\n"
        f"Missing commits:\n"
        f"{missing}"
        f"Merge {UPSTREAM_LABEL} into this branch, then push.\n"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
