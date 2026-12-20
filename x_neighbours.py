#!/usr/bin/env python3
"""X Neighbours: who replied, quoted, liked, and reposted, plus an occasional picture.

Settings come from config.json. CLI flags override it. The script does not call X.
It reads raw JSON saved from X tool calls (see README.md) in the data folder:

  posts_*.json         get_users_posts pages (expansions=author_id)
  mentions_*.json      get_users_mentions pages (expansions=author_id)
  likes_<postid>.json  get_posts_liking_users
  reposts_<postid>.json get_posts_reposted_by
  quotes_<postid>.json get_posts_quoted_posts
  latest_<userid>.json get_users_posts for one neighbour (their latest posts)
  my_likes_*.json      get_users_liked_posts (posts the owner already liked)
  my_posts_*.json      get_users_posts for the owner, including replies and reposts

  Followers and following come from Echo's daily snapshot (--snapshot-dir /
  config snapshot_dir). Newest YYYY-MM-DD.json is either a JSON list of
  follower user objects, or an object with a followers list
  ({"date": "...", "followers": [...]}). following/YYYY-MM-DD.json is an
  id-to-user dict. If that file is missing, pages/YYYY-MM-DD/following_*.json
  then pages/following/YYYY-MM-DD/*.json are merged. Missing following across
  those places leaves following empty.
  counts.csv is daily totals; a missing file skips the trend section with
  one line.

  When --snapshot-dir is absent, the offline fallback is:
  followers_*.json     saved follower pages
  following_*.json     saved following pages

Usage:
  python3 x_neighbours.py --handle your_handle --user-id your_user_id
                      [--data data] [--snapshot-dir PATH] [--out .]
                      [--now 2026-11-04T18:00:00Z]
                      [--rings 3] [--top 10]
                      [--report likes|replies|both] [--per-post] [--per-day]
                      [--good-neighbours PATH] [--version]
"""
import argparse
import csv
import glob
import json
import math
import os
import re
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import version as xn_version


def load(pattern):
    out = []
    for f in sorted(glob.glob(pattern)):
        with open(f, encoding="utf-8") as fh:
            try:
                out.append((f, json.load(fh)))
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{f} is not JSON ({exc})") from exc
    return out


def load_soft(pattern):
    """Engagement files are optional. A missing file is ignored.

    A file that cannot be read, or that is not JSON, is skipped. The skipped
    names come back with the loaded documents so the report can name them.
    """
    out = []
    skipped = []
    for f in sorted(glob.glob(pattern)):
        try:
            with open(f, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, json.JSONDecodeError):
            skipped.append(os.path.basename(f))
            continue
        if isinstance(doc, dict):
            out.append(doc)
    return out, skipped


def page_has_next_token(doc):
    """True when a saved page still names another page to fetch."""
    if not isinstance(doc, dict):
        return False
    meta = doc.get("meta")
    if not isinstance(meta, dict):
        return False
    token = meta.get("next_token")
    if token is None:
        return False
    return str(token).strip() != ""


_PAGE_TAIL = re.compile(r"^(?P<stem>.+?)_(?:p|page)(?P<sub>\d+)$", re.I)
_POSTS_OR_MENTIONS = re.compile(
    r"^(?P<series>(?:posts|mentions)(?:_[a-z]+)?)_(?P<page>\d+)$"
)
_LIKES_OR_LATEST = re.compile(r"^(?P<series>(?:likes|latest)_\d+)$")


def saved_page_series(filename):
    """Group a saved file with the other pages of the same fetch.

    posts_1 / posts_2 and mentions_day_1 / mentions_day_2 are one series.
    likes_<id>_p2 and latest_<id>_p2 continue that id's first page.
    """
    stem = filename[:-5] if filename.endswith(".json") else filename
    sub = 0
    tail = _PAGE_TAIL.match(stem)
    if tail:
        stem = tail.group("stem")
        sub = int(tail.group("sub"))
    numbered = _POSTS_OR_MENTIONS.match(stem)
    if numbered:
        return numbered.group("series"), (int(numbered.group("page")), sub)
    named = _LIKES_OR_LATEST.match(stem)
    if named:
        return named.group("series"), (sub or 1, 0)
    return stem, (sub or 1, 0)


DATE_JSON = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")
SNAPSHOT_STALE_DAYS = 7
COUNT_METRICS = (
    ("followers_total", "followers"),
    ("followers_verified", "verified"),
    ("following_total", "following"),
    ("mutuals", "mutuals"),
)
COUNT_FIELDS = tuple(key for key, _label in COUNT_METRICS)
COUNT_WINDOWS = (7, 30)


def as_idset_doc(payload):
    """Turn a JSON list or id-to-user dict into the {data: [...]} shape _idset reads."""
    if isinstance(payload, list):
        users = payload
    elif isinstance(payload, dict):
        users = [user for user in payload.values() if isinstance(user, dict)]
    else:
        users = []
    return {"data": users}


def newest_snapshot_date(folder):
    dates = []
    try:
        names = os.listdir(folder)
    except OSError as exc:
        raise SystemExit(f"snapshot folder not readable: {folder} ({exc})") from exc
    for name in names:
        match = DATE_JSON.match(name)
        if match and os.path.isfile(os.path.join(folder, name)):
            dates.append(match.group(1))
    if not dates:
        raise SystemExit(f"no YYYY-MM-DD.json snapshots in {folder}")
    return max(dates)


def echo_follower_list(payload, path):
    """Users from one dated Echo snapshot.

    A file is a JSON list of user objects, or an object with a followers
    list ({"date": "...", "followers": [...]}). Anything else is an error.
    """
    if isinstance(payload, dict) and isinstance(payload.get("followers"), list):
        payload = payload["followers"]
    if isinstance(payload, list):
        return payload
    raise SystemExit(
        f"{path} must be a JSON list of users, or an object with a followers list"
    )


def following_page_users(payload):
    """Users from one following page, or None when the shape is not usable.

    A page may be {"data": [...]}, a JSON list of user objects, or an
    {id: user} dict. Entries without an id are skipped.
    """
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        rows = payload["data"]
    elif isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        rows = payload.values()
    else:
        return None
    users = []
    for row in rows:
        if isinstance(row, dict) and row.get("id") not in (None, ""):
            users.append(row)
    return users


def load_following_pages(paths):
    """Merge following page files into an {id: user} dict.

    Unreadable or invalid files are skipped. None when no file could be read.
    """
    merged = {}
    read_any = False
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        users = following_page_users(payload)
        if users is None:
            continue
        read_any = True
        for user in users:
            merged[str(user["id"])] = user
    if not read_any:
        return None
    return merged


def following_page_paths(folder, day):
    """Following page files for day, first pages/<day>/ then pages/following/<day>/."""
    first = [
        path for path in sorted(glob.glob(os.path.join(folder, "pages", day, "following_*.json")))
        if os.path.isfile(path)
    ]
    if first:
        return first
    return [
        path for path in sorted(glob.glob(os.path.join(folder, "pages", "following", day, "*.json")))
        if os.path.isfile(path)
    ]


def load_echo_snapshot(folder):
    """Newest Echo daily snapshot as (date, followers_doc, following_doc or None).

    following/<day>.json is used when present. Otherwise following pages for
    that day are merged. following_doc is None when no following file could
    be read.
    """
    day = newest_snapshot_date(folder)
    followers_path = os.path.join(folder, f"{day}.json")
    loaded = load(followers_path)
    if not loaded:
        raise SystemExit(f"no YYYY-MM-DD.json snapshots in {folder}")
    _, payload = loaded[0]
    payload = echo_follower_list(payload, followers_path)
    following_path = os.path.join(folder, "following", f"{day}.json")
    following_doc = None
    if os.path.isfile(following_path):
        _, following_payload = load(following_path)[0]
        if not isinstance(following_payload, dict):
            raise SystemExit(f"{following_path} must be a JSON object of id to user")
        following_doc = as_idset_doc(following_payload)
    else:
        merged = load_following_pages(following_page_paths(folder, day))
        if merged is not None:
            following_doc = as_idset_doc(merged)
    return day, as_idset_doc(payload), following_doc


def snapshot_age_days(snapshot_date, now):
    day = date.fromisoformat(str(snapshot_date))
    return (now.astimezone(timezone.utc).date() - day).days


def snapshot_age_line(snapshot_date, now, following_missing=False):
    """Same follower-list age wording as content_analytics, plus missing following."""
    day = date.fromisoformat(str(snapshot_date))
    stamp = f"{day.day} {day.strftime('%b')}"
    line = f"Followers (list from {stamp})"
    age = snapshot_age_days(snapshot_date, now)
    if age > SNAPSHOT_STALE_DAYS:
        line += f" (follower list is {age} days old, so refresh it for accurate numbers)"
    if following_missing:
        line += (
            f". No following snapshot for {stamp}; "
            "👤? and mutuals treat following as empty"
        )
    return line


def note_missing_follower_baseline():
    if note_missing_follower_baseline.done:
        return
    note_missing_follower_baseline.done = True
    print(
        "No follower snapshot at or before the week start. New-follower credit is 0.",
        file=sys.stderr,
    )


note_missing_follower_baseline.done = False


def followers_new_this_week(folder, week_start):
    """Ids in the newest snapshot and not in the snapshot on or before week_start.

    None when no snapshot file is dated on or before week_start.
    """
    if not folder or not os.path.isdir(folder):
        return None
    import followers_welcome as fw
    snaps = sorted(fw.snapshots(folder), key=lambda pair: pair[0])
    if not snaps:
        return None
    limit = week_start.isoformat()
    baseline = [users for day, users in snaps if day <= limit]
    if not baseline:
        return None
    return set(snaps[-1][1]) - set(baseline[-1])


def load_counts_csv(path):
    """Parse snapshot counts.csv. Missing or unreadable returns None."""
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            rows = []
            for raw in csv.DictReader(fh):
                row = _parse_count_row(raw)
                if row:
                    rows.append(row)
    except (OSError, csv.Error, UnicodeDecodeError):
        return None
    rows.sort(key=lambda row: row["date"])
    return rows


def _optional_count(raw, key):
    text = str(raw.get(key) or "").strip()
    if text == "":
        return None
    return int(text)


def _parse_count_row(raw):
    try:
        day = date.fromisoformat((raw.get("date") or "").strip())
        followers_total = _optional_count(raw, "followers_total")
        followers_verified = _optional_count(raw, "followers_verified")
        following_total = _optional_count(raw, "following_total")
        mutuals = _optional_count(raw, "mutuals")
    except (TypeError, ValueError, AttributeError):
        return None
    return {
        "date": day,
        "followers_total": followers_total,
        "followers_verified": followers_verified,
        "following_total": following_total,
        "mutuals": mutuals,
    }


def _follow_ratio(row):
    following = row.get("following_total")
    followers = row.get("followers_total")
    if following is None or following <= 0 or followers is None:
        return None
    return followers / following


def _fmt_count(n):
    if n is None:
        return "unknown"
    return f"{int(n):,}"


def _fmt_ratio(value):
    if value is None:
        return "n/a"
    return f"{value:.2f}"


def _fmt_delta(n):
    if n is None:
        return "unknown"
    n = int(n)
    if n > 0:
        return f"+{_fmt_count(n)}"
    if n < 0:
        return f"-{_fmt_count(-n)}"
    return "0"


def _count_stamp(day):
    return f"{day.day} {day.strftime('%b')}"


def _now_metric(value, label):
    return f"{_fmt_count(value)} {label}"


def _metric_delta(latest, then, key):
    now = latest.get(key)
    before = then.get(key)
    if now is None or before is None:
        return None
    return now - before


def _ratio_text(row):
    if row.get("followers_total") is None or row.get("following_total") is None:
        return "unknown"
    return _fmt_ratio(_follow_ratio(row))


def counts_section_lines(rows):
    """Plain-text following vs followers trend. None or empty is one skip line."""
    if not rows:
        return ["No counts.csv in the snapshot folder."]
    latest = rows[-1]
    stamp = _count_stamp(latest["date"])
    mutuals = latest.get("mutuals")
    if mutuals is None:
        mutuals_bit = "unknown mutuals"
    else:
        noun = "mutual" if mutuals == 1 else "mutuals"
        mutuals_bit = f"{_fmt_count(mutuals)} {noun}"
    now_bits = [
        _now_metric(latest.get("followers_total"), "followers"),
        _now_metric(latest.get("followers_verified"), "verified"),
        _now_metric(latest.get("following_total"), "following"),
        mutuals_bit,
        f"ratio {_ratio_text(latest)}",
    ]
    lines = [
        "### Following vs followers",
        "",
        f"Now ({stamp}): " + " · ".join(now_bits),
    ]
    by_date = {row["date"]: row for row in rows}
    oldest = rows[0]["date"]
    for days in COUNT_WINDOWS:
        target = latest["date"] - timedelta(days=days)
        if oldest > target:
            lines.append(f"{days} days: not enough history")
            continue
        then = by_date.get(target)
        if then is None:
            lines.append(f"{days} days: no counts for {_count_stamp(target)}")
            continue
        bits = [
            f"followers {_fmt_delta(_metric_delta(latest, then, 'followers_total'))}",
            f"verified {_fmt_delta(_metric_delta(latest, then, 'followers_verified'))}",
            f"following {_fmt_delta(_metric_delta(latest, then, 'following_total'))}",
            f"mutuals {_fmt_delta(_metric_delta(latest, then, 'mutuals'))}",
        ]
        ratio = (
            f". Ratio {_ratio_text(latest)} now vs {_ratio_text(then)} then"
        )
        lines.append(f"{days} days: " + " · ".join(bits) + ratio)
    return lines


ADELAIDE = ZoneInfo("Australia/Adelaide")


def adelaide_snapshot_date(day_str):
    day = date.fromisoformat(day_str)
    return datetime(day.year, day.month, day.day, 12, tzinfo=ADELAIDE).date()


def count_row_from_snapshot(folder, day, followers):
    verified = sum(1 for user in followers.values() if user.get("verified"))
    row = {
        "date": adelaide_snapshot_date(day),
        "followers_total": len(followers),
        "followers_verified": verified,
        "following_total": None,
        "mutuals": None,
    }
    path = os.path.join(folder, "following", f"{day}.json")
    if not os.path.isfile(path):
        return row
    _, payload = load(path)[0]
    following = {}
    if isinstance(payload, dict):
        following = {str(key): user for key, user in payload.items() if isinstance(user, dict)}
    row["following_total"] = len(following)
    row["mutuals"] = len(set(followers) & set(following))
    return row


def write_counts_csv(path, rows):
    fields = ("date",) + COUNT_FIELDS
    folder = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".counts-", suffix=".csv", dir=folder)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            for row in rows:
                writer.writerow({
                    "date": row["date"].isoformat(),
                    **{key: "" if row[key] is None else row[key] for key in COUNT_FIELDS},
                })
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def backfill_counts(folder):
    """Add one counts.csv row per snapshot date that is not already present."""
    import followers_welcome as fw
    path = os.path.join(folder, "counts.csv")
    by_date = {row["date"]: row for row in (load_counts_csv(path) or [])}
    for day, users in fw.snapshots(folder):
        stamped = adelaide_snapshot_date(day)
        if stamped in by_date:
            continue
        by_date[stamped] = count_row_from_snapshot(folder, day, users)
    write_counts_csv(path, [by_date[day] for day in sorted(by_date)])
    return path


def ts(s):
    if isinstance(s, datetime):
        when = s
    else:
        when = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when


def iso_utc(value):
    """Format a datetime or ISO string as UTC Z time via ts(). Empty if missing."""
    if not value:
        return ""
    return ts(value).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_num(n):
    n = n or 0
    if n >= 1_000_000:
        return f"{n/1e6:.1f}M"
    if n >= 1_000:
        return f"{n/1e3:.1f}K"
    return str(n)


def as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return [str(part).strip() for part in value if str(part).strip()]


def as_bool(value):
    if isinstance(value, str):
        return value.strip().lower() not in ("0", "false", "no", "off", "")
    return bool(value)


def referenced(obj):
    """Prefer referenced_tweets; fall back to referenced_posts. Ids are strings."""
    if not isinstance(obj, dict):
        return []
    refs = obj.get("referenced_tweets")
    if not refs:
        refs = obj.get("referenced_posts")
    out = []
    for ref in refs or []:
        if not isinstance(ref, dict):
            continue
        ref = dict(ref)
        if ref.get("id") is not None:
            ref["id"] = str(ref["id"])
        out.append(ref)
    return out


def set_referenced(obj):
    """Store referenced posts under referenced_tweets so later reads share one key."""
    refs = referenced(obj)
    if refs:
        obj["referenced_tweets"] = refs
    return obj


def counted(n, singular, plural):
    return f"{n} {singular if n == 1 else plural}"


class Data:
    def __init__(self, data_dir, me_id, snapshot_dir=None):
        self.data_dir = data_dir
        self.me = str(me_id)
        self.snapshot_date = None
        self.snapshot_following_missing = False
        self.users = {}
        self.posts = {}
        self.mentions = []
        self._mention_ids = set()
        self.likes = {}
        self.reposts = {}
        self.quotes = {}
        self.latest = {}
        self.originals = {}
        self.engaged = set()
        self.owner_replied_to = set()
        self.owner_replied_in = set()
        self._authors = {}
        self._conversations = {}
        self._my_posts = []
        self.owner_original_ids = set()
        self.owner_reply_ids = set()
        self._expanded_posts = []
        self.likes_truncated = []
        self.incomplete_pages = []
        self.skipped_engagement_files = []
        self.engagement_complete = True
        self._paged_files = []
        for path, doc in load(os.path.join(data_dir, "posts_*.json")):
            self._remember_paged_file(path, doc)
            for post in doc.get("data") or []:
                if not post.get("id"):
                    continue
                post = set_referenced(dict(post))
                post["id"] = str(post["id"])
                if post.get("author_id") is not None:
                    post["author_id"] = str(post["author_id"])
                if post.get("conversation_id") is not None:
                    post["conversation_id"] = str(post["conversation_id"])
                self._index_post(post)
                if post.get("author_id", self.me) == self.me:
                    self.posts[post["id"]] = post
                    self._note_owner_post(post, assume_owner=True)
            self._users((doc.get("includes") or {}).get("users") or [])
            self._expanded_posts.extend(included_posts(doc))
        for path, doc in load(os.path.join(data_dir, "mentions_*.json")):
            self._remember_paged_file(path, doc)
            for mention in doc.get("data") or []:
                mention = set_referenced(dict(mention))
                mid = mention.get("id")
                if mid is not None:
                    mid = str(mid)
                    mention["id"] = mid
                    if mid in self._mention_ids:
                        continue
                    self._mention_ids.add(mid)
                if mention.get("author_id") is not None:
                    mention["author_id"] = str(mention["author_id"])
                if mention.get("in_reply_to_user_id") is not None:
                    mention["in_reply_to_user_id"] = str(mention["in_reply_to_user_id"])
                if mention.get("conversation_id") is not None:
                    mention["conversation_id"] = str(mention["conversation_id"])
                self._index_post(mention)
                self.mentions.append(mention)
            self._users((doc.get("includes") or {}).get("users") or [])
            self._expanded_posts.extend(included_posts(doc))
        for path, doc in load(os.path.join(data_dir, "likes_*.json")):
            self._remember_paged_file(path, doc)
            match = re.search(r"likes_(\d+)", os.path.basename(path))
            if not match:
                raise SystemExit(f"liker file name must contain likes_<post id>: {path}")
            pid = match.group(1)
            users = [self._prepare_user(u) for u in (doc.get("data") or [])]
            self._users(users)
            bucket = self.likes.setdefault(pid, [])
            have = set(bucket)
            for user in users:
                uid = user.get("id")
                if uid and uid not in have:
                    bucket.append(uid)
                    have.add(uid)
        for pid, ids in self.likes.items():
            post = self.posts.get(pid)
            # Reply liker files are not required. A file for an owner reply
            # is ignored, and a missing one is not a short page.
            if post is not None and not is_owner_original_post(post):
                continue
            want = like_count(post or {})
            if want is not None and want > len(ids):
                self.likes_truncated.append((pid, len(ids), want))
        self._load_user_lists("reposts_*.json", self.reposts, "reposts_<post id>")
        self._load_quotes()
        self._load_latest()
        self._finish_incomplete_pages()
        self._load_engagement()
        if snapshot_dir:
            day, followers_doc, following_doc = load_echo_snapshot(snapshot_dir)
            self.snapshot_date = day
            self.followers = self._idset_from_docs([followers_doc])
            if following_doc is None:
                self.following = set()
                self.snapshot_following_missing = True
                # The age line treats a missing following snapshot as an empty list.
                self.following_known = True
            else:
                self.following = self._idset_from_docs([following_doc])
                self.following_known = True
        else:
            self.followers = self._idset("followers_*.json")
            self.following = self._idset("following_*.json")
            # No following file means the first report did not load the list.
            # An empty file still counts as loaded.
            self.following_known = bool(glob.glob(os.path.join(self.data_dir, "following_*.json")))

    def _remember_paged_file(self, path, doc):
        self._paged_files.append((path, doc))

    def _finish_incomplete_pages(self):
        """A series is unfinished only when its last saved page still has next_token."""
        series = {}
        for path, doc in self._paged_files:
            key, order = saved_page_series(os.path.basename(path))
            series.setdefault(key, []).append((order, path, doc))
        unfinished = []
        for pages in series.values():
            pages.sort()
            _order, path, doc = pages[-1]
            if page_has_next_token(doc):
                unfinished.append(os.path.basename(path))
        self.incomplete_pages = sorted(unfinished)

    def _index_post(self, post):
        if not isinstance(post, dict):
            return
        pid = str(post.get("id") or "")
        if not pid:
            return
        if post.get("author_id") is not None:
            self._authors[pid] = str(post["author_id"])
        conv = post.get("conversation_id")
        if conv:
            self._conversations[pid] = str(conv)
        elif is_original_post(post) and pid not in self._conversations:
            self._conversations[pid] = pid

    def _note_owner_reply(self, post):
        if not isinstance(post, dict):
            return
        author = post.get("author_id")
        if author is not None and str(author) != self.me:
            return
        reply_ids = [str(ref["id"]) for ref in referenced(post)
                     if ref.get("type") == "replied_to" and ref.get("id")]
        if not reply_ids and not post.get("in_reply_to_user_id"):
            return
        person = post.get("in_reply_to_user_id")
        person = str(person) if person else None
        conv = post.get("conversation_id")
        conv = str(conv) if conv else None
        for rid in reply_ids:
            self.owner_replied_to.add(rid)
            if not person:
                person = self._authors.get(rid)
            if not conv:
                conv = self._conversations.get(rid) or rid
        if conv and person and person != self.me:
            self.owner_replied_in.add((conv, person))

    def _prepare_user(self, user):
        user = dict(user)
        if user.get("id") is not None:
            user["id"] = str(user["id"])
        url = user.get("profile_image_url") or ""
        if url and not url.startswith(("http://", "https://")):
            local = url[7:] if url.startswith("file://") else url
            if not os.path.isabs(local):
                local = os.path.join(self.data_dir, local)
            if os.path.isfile(local):
                user["profile_image_url"] = os.path.abspath(local)
        return user

    def _users(self, users):
        for user in users:
            user = self._prepare_user(user)
            uid = user.get("id")
            if not uid:
                continue
            old = self.users.get(uid, {})
            fresh = {k: v for k, v in user.items() if v not in (None, "")}
            self.users[uid] = {**old, **fresh}

    def _load_user_lists(self, pattern, dest, label):
        for path, doc in load(os.path.join(self.data_dir, pattern)):
            match = re.search(r"_(\d+)", os.path.basename(path))
            if not match:
                raise SystemExit(f"{label} file name must include an id: {path}")
            pid = match.group(1)
            users = [self._prepare_user(u) for u in (doc.get("data") or [])]
            self._users(users)
            bucket = dest.setdefault(pid, [])
            have = set(bucket)
            for user in users:
                uid = user.get("id")
                if uid and uid not in have:
                    bucket.append(uid)
                    have.add(uid)

    def _load_quotes(self):
        for path, doc in load(os.path.join(self.data_dir, "quotes_*.json")):
            match = re.search(r"quotes_(\d+)", os.path.basename(path))
            if not match:
                raise SystemExit(f"quote file name must contain quotes_<post id>: {path}")
            pid = match.group(1)
            self._users((doc.get("includes") or {}).get("users") or [])
            bucket = self.quotes.setdefault(pid, [])
            have = {item.get("id") for item in bucket}
            for post in doc.get("data") or []:
                post = set_referenced(dict(post))
                if post.get("id") is None:
                    continue
                post["id"] = str(post["id"])
                if post["id"] in have:
                    continue
                if post.get("author_id") is not None:
                    post["author_id"] = str(post["author_id"])
                if post.get("conversation_id") is not None:
                    post["conversation_id"] = str(post["conversation_id"])
                post["_on_post"] = pid
                self._index_post(post)
                bucket.append(post)
                have.add(post["id"])

    def _load_latest(self):
        for path, doc in load(os.path.join(self.data_dir, "latest_*.json")):
            self._remember_paged_file(path, doc)
            match = re.search(r"latest_(\d+)", os.path.basename(path))
            if not match:
                continue
            uid = match.group(1)
            self._users((doc.get("includes") or {}).get("users") or [])
            posts = []
            for post in doc.get("data") or []:
                post = set_referenced(dict(post))
                if post.get("id") is None or not post.get("created_at"):
                    continue
                post["id"] = str(post["id"])
                if post.get("author_id") is not None:
                    post["author_id"] = str(post["author_id"])
                author = post.get("author_id")
                if author not in (None, "") and author != uid:
                    continue
                if post.get("in_reply_to_user_id") is not None:
                    post["in_reply_to_user_id"] = str(post["in_reply_to_user_id"])
                if post.get("conversation_id") is not None:
                    post["conversation_id"] = str(post["conversation_id"])
                if is_original_post(post):
                    posts.append(post)
            if not posts:
                continue
            posts.sort(key=lambda post: ts(post["created_at"]), reverse=True)
            merged = {post["id"]: post for post in self.originals.get(uid, [])}
            for post in posts:
                merged[post["id"]] = post
            ordered = sorted(merged.values(), key=lambda post: ts(post["created_at"]), reverse=True)
            self.originals[uid] = ordered
            self.latest[uid] = ordered[0]

    def _add_owner_targets(self, post):
        if not isinstance(post, dict):
            return
        own = str(post.get("id") or "")
        conversation = post.get("conversation_id")
        if conversation and str(conversation) != own:
            self.engaged.add(str(conversation))
        for key in ("in_reply_to_tweet_id", "in_reply_to_status_id"):
            if post.get(key):
                self.engaged.add(str(post[key]))
        for ref in referenced(post):
            if not isinstance(ref, dict) or ref.get("id") is None:
                continue
            kind = (ref.get("type") or "").lower()
            if kind in ("replied_to", "quoted", "retweeted"):
                self.engaged.add(str(ref["id"]))

    def _note_owner_post(self, post, assume_owner=False):
        """Record an owner post as original or as a reply, and who it answered.

        A direct reply is answered when this post's replied_to id is that reply.
        Expanded parents can be sparse, so a known reply is never reclassified
        as an original.
        """
        if not isinstance(post, dict):
            return
        post = set_referenced(dict(post))
        pid = post.get("id")
        if pid is None:
            return
        pid = str(pid)
        author = post.get("author_id")
        if author is None:
            if not assume_owner:
                return
        elif str(author) != self.me:
            return
        reply_targets = referenced_ids(post, "replied_to")
        for target in reply_targets:
            self.owner_replied_to.add(target)
        if pid in self.owner_reply_ids:
            return
        if reply_targets or not is_owner_original_post(post):
            self.owner_reply_ids.add(pid)
            self.owner_original_ids.discard(pid)
            return
        self.owner_original_ids.add(pid)

    def _note_expanded_posts(self):
        for raw in self._expanded_posts:
            if not isinstance(raw, dict):
                continue
            post = set_referenced(dict(raw))
            if post.get("id") is not None:
                post["id"] = str(post["id"])
            if post.get("author_id") is not None:
                post["author_id"] = str(post["author_id"])
            self._note_owner_post(post, assume_owner=False)

    def owner_post_ids(self):
        return set(self.posts) | self.owner_original_ids | self.owner_reply_ids

    def _load_engagement(self):
        """Post ids the owner already liked, replied to, reposted, or quoted.

        Missing files leave the set empty apart from replies already in posts_*.json.
        Replies in my_posts_*.json also mark those ids answered.
        A broken my_likes or my_posts file is skipped and named. The engagement
        set is then incomplete.
        """
        my_posts = []
        docs, skipped = load_soft(os.path.join(self.data_dir, "my_posts_*.json"))
        self.skipped_engagement_files.extend(skipped)
        for doc in docs:
            for raw in doc.get("data") or []:
                if not isinstance(raw, dict):
                    continue
                post = set_referenced(dict(raw))
                if post.get("id") is not None:
                    post["id"] = str(post["id"])
                if post.get("author_id") is not None:
                    post["author_id"] = str(post["author_id"])
                self._note_owner_post(post, assume_owner=True)
                my_posts.append(post)
            self._expanded_posts.extend(included_posts(doc))
        self._note_expanded_posts()
        self.engaged = set(self.owner_replied_to)
        for post in self.posts.values():
            self._add_owner_targets(post)
        for post in my_posts:
            self._index_post(post)
            self._my_posts.append(post)
            self._add_owner_targets(post)
        docs, skipped = load_soft(os.path.join(self.data_dir, "my_likes_*.json"))
        self.skipped_engagement_files.extend(skipped)
        for doc in docs:
            for post in doc.get("data") or []:
                if isinstance(post, dict) and post.get("id") is not None:
                    self.engaged.add(str(post["id"]))
        for post in list(self.posts.values()) + self._my_posts:
            self._note_owner_reply(post)
        self.engagement_complete = not self.skipped_engagement_files

    def _idset_from_docs(self, docs):
        found = set()
        for doc in docs:
            for user in doc.get("data") or []:
                user = self._prepare_user(user)
                uid = user.get("id")
                if not uid:
                    continue
                found.add(uid)
                self.users.setdefault(uid, user)
        return found

    def _idset(self, pattern):
        return self._idset_from_docs(
            doc for _, doc in load(os.path.join(self.data_dir, pattern)))

    def relation(self, uid):
        follows_you = uid in self.followers
        you_follow = uid in self.following
        status = (self.users.get(uid) or {}).get("connection_status")
        if status:
            if isinstance(status, str):
                status = [status]
            flags = {str(item).lower().replace("-", "_").replace(" ", "_") for item in status}
            if "followed_by" in flags:
                follows_you = True
            if "following" in flags:
                you_follow = True
        if follows_you and you_follow:
            return "mutual"
        if follows_you:
            return "follows-you"
        if you_follow:
            return "you-follow"
        return "neither"

    def _in_window(self, created, since, until):
        if not created:
            return False
        when = ts(created)
        if when < since:
            return False
        if until is not None and when >= until:
            return False
        return True

    def window(self, since, until=None):
        likes, replies = Counter(), Counter()
        for pid, post in self.posts.items():
            if not self._in_window(post.get("created_at"), since, until):
                continue
            for uid in self.likes.get(pid, []):
                if uid != self.me:
                    likes[uid] += 1
        for mention in self.mentions:
            if mention.get("author_id") == self.me:
                continue
            if not self._in_window(mention.get("created_at"), since, until):
                continue
            parent = next(iter(referenced_ids(mention, "replied_to")), None)
            if parent and parent in self.owner_original_ids:
                replies[mention["author_id"]] += 1
        excluded = getattr(self, "exclude", set())
        for counts in (likes, replies):
            for uid in list(counts):
                if self.users.get(uid, {}).get("username", "").lower() in excluded:
                    del counts[uid]
        return likes, replies


def is_plain_repost(post):
    """A repost of someone else's post: RT @ text, or a retweeted reference."""
    if not post:
        return False
    if (post.get("text") or "").startswith("RT @"):
        return True
    for ref in referenced(post):
        kind = (ref.get("type") or "").replace("-", "_").lower()
        if kind in {"retweeted", "retweet", "reposted", "repost"}:
            return True
    return False


def is_original_post(post):
    """A catch-up post is their own writing: not a reply and not a plain repost.

    A quote counts. It is their text, and its conversation id is its own id.
    A quote that is also a reply does not count. A plain repost does not.
    Replies are recognised from in_reply_to_*, a replied_to reference
    (referenced_tweets or referenced_posts), or a conversation_id that is
    not this post's id. The last case is what the API sends when reply
    fields were not requested.
    """
    if not post or is_plain_repost(post):
        return False
    if post.get("in_reply_to_user_id"):
        return False
    for key in ("in_reply_to_tweet_id", "in_reply_to_status_id", "in_reply_to_post_id"):
        if post.get(key):
            return False
    kinds = set()
    for ref in referenced(post):
        kinds.add((ref.get("type") or "").replace("-", "_").lower())
    if kinds & {"replied_to", "reply"}:
        return False
    # A quote is their own post. Some payloads set conversation_id to the
    # quoted post; that must not throw the quote out.
    if kinds & {"quoted", "quote"}:
        return True
    conversation = post.get("conversation_id")
    post_id = post.get("id")
    if conversation is not None and post_id is not None and str(conversation) != str(post_id):
        return False
    return True


def is_owner_original_post(post):
    """Owner post or quote that starts a conversation. Not an owner reply.

    conversation_id is the thread root. On an original post it matches the
    post id (or it is missing). On a reply it stays the root, so it differs,
    even when the saved object has no referenced_tweets of its own.

    A quote starts a conversation too: referenced_tweets or referenced_posts
    has type quoted, and the quote is not itself a reply. Some payloads set
    that quote's conversation_id to the quoted post. It is still a starter,
    and likers are fetched for it. A quote that is also a reply is not.
    """
    if not is_original_post(post):
        return False
    for ref in referenced(post):
        kind = (ref.get("type") or "").replace("-", "_").lower()
        if kind in ("quoted", "quote"):
            return True
    root = post.get("conversation_id")
    if root and str(root) != str(post.get("id")):
        return False
    return True


def direct_reply_parent(post):
    """Id of the direct replied_to parent, or None.

    The id comes from referenced_tweets, or from referenced_posts when that
    is the only list. conversation_id is the thread root, shared by every
    reply in the thread, so it is not this parent. in_reply_to_user_id is
    the parent's author. A nested reply under the owner's own reply still
    has that field set to the owner.
    """
    found = referenced_ids(post, "replied_to")
    return found[0] if found else None


def is_first_level_reply(post, starter_ids):
    """True when this post replies directly to an owner post or quote.

    starter_ids are the owner's conversation starters (original posts and
    quotes), not the owner's replies. Owner posts P, A replies to P (A1),
    the owner replies to A1, and A replies again (A2): only A1 is first-level.
    A2's replied_to parent is the owner's reply, so A2 does not count.
    """
    parent = direct_reply_parent(post)
    return bool(parent) and parent in starter_ids


def should_fetch_likers(post, now):
    """Whether to call get_posts_liking_users for this owner post.

    Replies are never fetched, even when like_count is greater than 0.
    Original posts and quotes keep the existing budget:
    last 24 hours and like_count greater than 0, or days 2–7 and
    like_count at least 3. Older posts are skipped. A missing created_at
    cannot be placed in a window, so it is skipped too.
    """
    if not isinstance(post, dict) or not is_owner_original_post(post):
        return False
    likes = like_count(post)
    created = post.get("created_at")
    if likes is None or not created:
        return False
    age = ts(now) - ts(created)
    if age.total_seconds() < 0:
        return False
    if age <= timedelta(hours=24):
        return likes > 0
    if age <= timedelta(days=7):
        return likes >= 3
    return False


TRIAL_POST_COUNT = 5
TRIAL_READ_BUDGET = 15
# Recent search returns 25 posts a page even when max_results is 100.
SEARCH_PAGE_SIZE = 25
# Reply pages wait on each other. A real tour spent about a minute a page.
SEARCH_PAGE_SECONDS = 60
# The four functions. Page titles use these names. File names, flags, and JSON keys stay.
PERIOD_REPORT = "Period Report"
GOOD_NEIGHBOURS_NEWSLETTER = "Good Neighbours Newsletter"
NEIGHBOURS_PICTURE_DAY = "Neighbours Picture Day"
COMMUNITY_HONOR_ROLL = "Community Honor Roll"
TOUR_TITLE = "Welcome tour"
TOUR_FLOWERS = "Flowers are the people who replied, liked, or reposted you."
TOUR_WHATS_NEW = "What's new is a post you have not caught up with yet."
TOUR_REPLIES = "Replies waiting means they wrote to you and you have not answered yet."
TOUR_THANKS = "The picture is a thank-you you can save and attach on X."
TOUR_NEXT_HEADING = "What's next"
TOUR_NEXT_CHOICE = (
    "You can have the report daily, weekly, or only when you ask. "
    "I'll ask right after this page."
)
TOUR_NEXT_LATER = (
    "Good Neighbours Newsletter, Neighbours Picture Day, and Community Honor Roll come after this tour."
)
PICTURE_NUDGE = "Want a Neighbours Picture Day to post? Ask anytime and I'll make one."


def one_line(value):
    """One display line. Newlines and control characters become spaces."""
    chars = []
    for char in str(value or ""):
        code = ord(char)
        if char in "\r\n\t" or code < 0x20 or code == 0x7F or code in (0x2028, 0x2029):
            chars.append(" ")
        else:
            chars.append(char)
    return re.sub(r"\s+", " ", "".join(chars)).strip()


def greeting_name(name, handle):
    """Display name for the welcome greeting. A blank name falls back to @handle."""
    cleaned = one_line(name)
    if cleaned:
        return cleaned
    handle = one_line(handle).lstrip("@").replace(" ", "")
    if handle:
        return "@" + handle
    return ""


def hello_line(name, handle):
    who = greeting_name(name, handle)
    if who:
        return f"Hi {who}! 👋"
    return "Hi! 👋"


def post_scope(count):
    count = int(count or 0)
    if count == 1:
        return "your latest post"
    if count > 1:
        return f"your {count} latest posts"
    return "your latest posts"


TOUR_HELP = (
    "X Neighbours helps you keep up with and grow the connections around your posts "
    "(the people who reply, like, quote and repost)."
)
TOUR_HELP_CHAT = "X Neighbours helps you keep up with the people around your posts."


def tour_delivery_line(count):
    """Short chat line that goes with the Page link. It does not greet again."""
    return f"Here's a quick welcome tour of {post_scope(count)}."


def trial_intro(count, name=None, handle=None):
    """Opening lines of the welcome tour. The greeting is the first line.

    Three short lines: hello, what X Neighbours helps with, then the tour line.
    No feature list, no picker, and no community ask.
    """
    return "\n".join([
        hello_line(name, handle),
        TOUR_HELP,
        tour_delivery_line(count),
    ])


def tour_next_markdown():
    return (
        f"### {TOUR_NEXT_HEADING}\n\n"
        f"{TOUR_NEXT_CHOICE}\n\n"
        f"{TOUR_NEXT_LATER}\n"
    )
PARALLEL_BATCH = 12
PER_READ_SECONDS = 10
READS_PER_MINUTE = 30


def estimate_minutes(read_count, per_read_seconds=PER_READ_SECONDS, parallelism=PARALLEL_BATCH,
                     sequential_seconds=0):
    """Whole minutes for this many X reads.

    Time is reads × per-read seconds / parallelism, and never faster than
    the 30-read minute cap. Parallelism stays at most 12. Any real run is
    at least one minute. Zero reads is zero minutes.

    `sequential_seconds` is time that cannot overlap, such as reply-search
    pages that each wait on the previous page. It is not divided by the batch.
    """
    reads = int(read_count or 0)
    sequential = max(0.0, float(sequential_seconds or 0))
    if reads <= 0 and sequential <= 0:
        return 0
    if reads <= 0:
        return max(1, int(math.ceil(sequential / 60 - 1e-9)))
    width = max(1, min(int(parallelism), PARALLEL_BATCH, reads))
    seconds = reads * float(per_read_seconds) / width
    rate_seconds = reads / READS_PER_MINUTE * 60
    seconds = max(seconds, rate_seconds, sequential)
    return max(1, int(math.ceil(seconds / 60 - 1e-9)))


def estimate_message(read_count, per_read_seconds=PER_READ_SECONDS, parallelism=PARALLEL_BATCH,
                     sequential_seconds=0):
    """What to tell the owner before the reads of a later report."""
    minutes = estimate_minutes(
        read_count, per_read_seconds, parallelism, sequential_seconds)
    unit = "minute" if minutes == 1 else "minutes"
    return (
        f"This report is about {minutes} {unit}. "
        "You don't need to wait in the chat. "
        "I'll notify you when it's ready."
    )


def tour_estimate_message(read_count, name=None, handle=None, post_count=TRIAL_POST_COUNT,
                          per_read_seconds=PER_READ_SECONDS, parallelism=PARALLEL_BATCH,
                          sequential_seconds=0):
    """First chat message of the welcome tour. The greeting is already in it."""
    minutes = estimate_minutes(
        read_count, per_read_seconds, parallelism, sequential_seconds)
    unit = "minute" if minutes == 1 else "minutes"
    scope = post_scope(post_count)
    return (
        f"{hello_line(name, handle)} {TOUR_HELP_CHAT} "
        f"I'm putting together a quick welcome tour of {scope}, "
        f"about {minutes} {unit}; I'll let you know when it's ready."
    )


def reply_metric(post):
    return int((post.get("public_metrics") or {}).get("reply_count") or 0)


def reply_pages_for(total):
    """How many recent-search pages `total` replies need, at 25 a page."""
    total = max(0, int(total or 0))
    if total <= 0:
        return 0
    return int(math.ceil(total / SEARCH_PAGE_SIZE))


def select_trial_posts(posts, limit=TRIAL_POST_COUNT):
    """Newest original posts and quotes, at most `limit`. Replies are left out.

    There is no time window. A quote counts even when conversation_id is the
    quoted post. A reply does not, including a quote that is also a reply.
    """
    limit = max(0, int(limit))
    by_id = {}
    for post in posts or []:
        if not isinstance(post, dict) or post.get("id") is None or not post.get("created_at"):
            continue
        row = set_referenced(dict(post))
        row["id"] = str(row["id"])
        if not is_owner_original_post(row):
            continue
        current = by_id.get(row["id"])
        if current is None or ts(row["created_at"]) > ts(current["created_at"]):
            by_id[row["id"]] = row
    ordered = sorted(by_id.values(), key=lambda post: ts(post["created_at"]), reverse=True)
    return ordered[:limit]


def load_saved_posts(data_dir):
    rows = []
    for _path, doc in load(os.path.join(data_dir, "posts_*.json")):
        for post in doc.get("data") or []:
            if isinstance(post, dict):
                rows.append(post)
    return rows


def trial_plan(posts, limit=TRIAL_POST_COUNT, budget=TRIAL_READ_BUDGET, name=None, handle=None):
    """Reads for the welcome tour, capped by `budget`.

    The posts page is one read. Reply search is one page per 25 replies,
    from the chosen posts' reply_count totals, because recent search returns
    25 even when max_results is 100. Those pages are sequential. Likers,
    reposters, and quote posts are one read each, and only when that count
    is greater than 0. Likers are never planned for replies, because replies
    are not in the chosen set. When the list is over the budget, reply pages
    stay, then likers, then reposters, then quote posts, newest posts first.
    """
    limit = max(0, int(limit))
    budget = max(0, int(budget))
    chosen = select_trial_posts(posts, limit)
    reads = []
    skipped = []
    used = 0

    def add(call):
        nonlocal used
        count = int(call.get("count") or 1)
        if used + count > budget:
            skipped.append(call)
            return False
        used += count
        reads.append(call)
        return True

    add({
        "tool": "get_users_posts",
        "count": 1,
        "purpose": "latest original posts and quotes, one page",
        "max_results": 100,
        "exclude": ["replies", "retweets"],
    })
    ids = [str(post["id"]) for post in chosen]
    reply_total = sum(reply_metric(post) for post in chosen)
    pages_needed = reply_pages_for(reply_total) if ids else 0
    search_pages = 0
    if ids and pages_needed:
        room = max(0, budget - used)
        search_pages = min(pages_needed, room)
        paging = (
            "Recent search returns 25 posts a page even when max_results is 100. "
            "Save each page as mentions_1, mentions_2, and so on. "
            "Keep paging while next_token is set, the first-level replies saved "
            f"so far are fewer than the posts' reply_count total ({reply_total}), "
            "and the read budget still has room. Stop when that first-level count "
            "matches those reply metrics or the budget ends. Do not stop after one extra page."
        )
        call = {
            "tool": "search_posts_all",
            "count": search_pages,
            "purpose": "replies to the posts in the welcome tour",
            "query": " OR ".join(f"conversation_id:{pid}" for pid in ids),
            "post_ids": ids,
            "reply_count": reply_total,
            "page_size": SEARCH_PAGE_SIZE,
            "pages_needed": pages_needed,
            "max_results": 100,
            "paging": paging,
            "fallback": (
                "If search is missing, page get_users_mentions the same way, "
                "25 a page, until the first-level replies match reply_count "
                "or the budget ends. Do not page the whole account past that."
            ),
        }
        if search_pages:
            used += search_pages
            reads.append(call)
        if search_pages < pages_needed:
            skipped.append({
                "tool": "search_posts_all",
                "count": pages_needed - search_pages,
                "purpose": "reply pages past the read budget",
                "reply_count": reply_total,
                "page_size": SEARCH_PAGE_SIZE,
            })
    optional = []
    for index, post in enumerate(chosen):
        pid = str(post["id"])
        likes = like_count(post)
        if likes is not None and likes > 0:
            optional.append((0, index, {
                "tool": "get_posts_liking_users",
                "id": pid,
                "count": 1,
                "purpose": "likers",
                "max_results": 100,
            }))
        reposts = repost_count(post)
        if reposts is not None and reposts > 0:
            optional.append((1, index, {
                "tool": "get_posts_reposted_by",
                "id": pid,
                "count": 1,
                "purpose": "reposters",
                "max_results": 100,
            }))
        quotes = quote_count(post)
        if quotes is not None and quotes > 0:
            optional.append((2, index, {
                "tool": "get_posts_quoted_posts",
                "id": pid,
                "count": 1,
                "purpose": "quote posts",
                "max_results": 100,
            }))
    optional.sort()
    for _priority, _index, call in optional:
        add(call)
    summary = []
    for post in chosen:
        summary.append({
            "id": str(post["id"]),
            "created_at": iso_utc(post.get("created_at")),
            "like_count": like_count(post),
            "repost_count": repost_count(post),
            "quote_count": quote_count(post),
            "reply_count": reply_metric(post),
        })
    sequential = search_pages * SEARCH_PAGE_SECONDS
    return {
        "trial_post_count": limit,
        "budget": budget,
        "posts": summary,
        "reads": reads,
        "skipped": skipped,
        "read_count": used,
        "within_budget": not skipped and used <= budget,
        "reply_count": reply_total,
        "reply_page_size": SEARCH_PAGE_SIZE,
        "reply_pages": search_pages,
        "reply_pages_needed": pages_needed,
        "estimate_minutes": estimate_minutes(used, sequential_seconds=sequential),
        "estimate_message": tour_estimate_message(
            used, name=name, handle=handle, post_count=len(chosen),
            sequential_seconds=sequential),
        "parallel_batch": PARALLEL_BATCH,
        "per_read_seconds": PER_READ_SECONDS,
        "search_page_seconds": SEARCH_PAGE_SECONDS,
        "note": (
            "Do not fetch followers or following. "
            "Do not fetch likers for replies. "
            "Recent search returns 25 posts a page even when max_results is 100. "
            "Page the reply search until the first-level reply count matches the "
            "posts' reply_count total or the read budget ends. "
            "Those pages are one after another, about a minute each. "
            "Send other independent reads in parallel batches of up to 12, under 30 a minute."
        ),
    }


def _canonical_ref_type(kind):
    """Normalize a reference type: hyphens become underscores, quote becomes quoted."""
    name = (kind or "").replace("-", "_").lower()
    if name in ("quote", "quoted"):
        return "quoted"
    if name in ("reply", "replied_to"):
        return "replied_to"
    return name


def referenced_ids(post, kind):
    want = _canonical_ref_type(kind)
    found = []
    for ref in referenced(post):
        if _canonical_ref_type(ref.get("type")) == want and ref.get("id"):
            found.append(str(ref["id"]))
    return found


def included_posts(doc):
    """Posts expanded onto a response, under includes.tweets or includes.posts."""
    includes = doc.get("includes") if isinstance(doc, dict) else None
    if not isinstance(includes, dict):
        return []
    rows = []
    for key in ("tweets", "posts"):
        chunk = includes.get(key) or []
        if isinstance(chunk, list):
            rows.extend(item for item in chunk if isinstance(item, dict))
    return rows


def public_metric(post, *keys):
    """Return the first present public count, or None when it was not saved.

    A real 0 stays 0. Missing public_metrics, or a missing field, is unknown.
    """
    if not isinstance(post, dict):
        return None
    metrics = post.get("public_metrics")
    if not isinstance(metrics, dict):
        return None
    for key in keys:
        if key not in metrics:
            continue
        value = metrics[key]
        if value is None:
            continue
        return value
    return None


def like_count(post):
    return public_metric(post, "like_count")


def repost_count(post):
    return public_metric(post, "repost_count", "retweet_count")


def quote_count(post):
    return public_metric(post, "quote_count")


def count_at_least(value, minimum):
    return value is not None and value >= minimum


# A saved list is short only at 10 or more and under 80% saved.
# Smaller gaps are the owner, a suspension, or someone who undid the action.
TRUNCATED_MIN = 10
TRUNCATED_RATIO = 0.8


def saved_list_is_short(have, want):
    return want >= TRUNCATED_MIN and have < want * TRUNCATED_RATIO


def saved_read_notes(data, since, now, scored_ids=()):
    """Notes for liker, reposter, and quote files this window should already have.

    There is no weekly-only setting. A Monday-after-daily week and a
    weekly-only week both pass --windows week, so this uses the overlap:
    the last 24 hours when the count is above 0, and the rest of the 7
    days when the count is at least 3. Posts older than 7 days are not
    checked. A plain repost is not fetched. A file that is present is
    short when saved_list_is_short says so, for likers, reposters, and quotes.
    A missing public count is noted and is not treated as zero.
    """
    recent = now - timedelta(hours=24)
    week = now - timedelta(days=7)
    missing_likes = 0
    missing_reposts = 0
    missing_quotes = 0
    missing_public = 0
    short = []
    for post in data.posts.values():
        if is_plain_repost(post):
            continue
        if not data._in_window(post.get("created_at"), since, now):
            continue
        likes = like_count(post)
        reposts = repost_count(post)
        quotes = quote_count(post)
        if likes is None or reposts is None or quotes is None:
            missing_public += 1
        when = ts(post["created_at"])
        if when >= recent:
            minimum = 1
        elif when >= week:
            minimum = 3
        else:
            continue
        pid = str(post["id"])
        if count_at_least(likes, minimum) and pid not in data.likes:
            missing_likes += 1
        if count_at_least(reposts, minimum) and pid not in data.reposts:
            missing_reposts += 1
        if count_at_least(quotes, minimum) and pid not in data.quotes:
            missing_quotes += 1
        for label, present, have, want in (
            ("likers", pid in data.likes, len(data.likes.get(pid, [])), likes),
            ("reposters", pid in data.reposts, len(data.reposts.get(pid, [])), reposts),
            ("quoters", pid in data.quotes, len(data.quotes.get(pid, [])), quotes),
        ):
            if present and want is not None and saved_list_is_short(have, want):
                short.append((label, pid, have, want))
    lines = []
    if missing_public:
        lines.append(f"public counts missing for {missing_public} posts")
    if missing_likes:
        lines.append(f"likers not fetched for {missing_likes} posts with likes")
    if missing_reposts:
        lines.append(f"reposters not fetched for {missing_reposts} posts with reposts")
    if missing_quotes:
        lines.append(f"quoters not fetched for {missing_quotes} posts with quotes")
    for label, pid, have, want in short:
        lines.append(f"{label} look truncated for post {pid} (saved {have} of {want})")
    lines.extend(stale_latest_lines(data.data_dir, scored_ids))
    lines.extend(incomplete_page_lines(data))
    lines.extend(skipped_engagement_lines(data))
    return lines


def incomplete_page_lines(data):
    """Name the last saved page of each series that still has meta.next_token."""
    return [
        f"saved page is incomplete: {name}"
        for name in getattr(data, "incomplete_pages", [])
    ]


def skipped_engagement_lines(data):
    """Name each my_likes or my_posts file that load_soft skipped."""
    return [
        f"skipped broken file: {name}"
        for name in getattr(data, "skipped_engagement_files", [])
    ]


def stale_latest_lines(data_dir, scored_ids):
    """Note a scored latest file saved on an earlier UTC day than the other files.

    Files for people this report does not score are left over from an earlier
    set and are not fetched again. A file from the same day is kept. With no
    newer saved file, there is no later run to compare against.
    """
    scored = {str(uid) for uid in scored_ids}
    if not scored:
        return []
    paths = [
        path for path in glob.glob(os.path.join(data_dir, "*.json"))
        if os.path.isfile(path)
    ]
    latest = []
    others = []
    for path in paths:
        if os.path.basename(path).startswith("latest_"):
            latest.append(path)
        else:
            others.append(path)
    if not latest or not others:
        return []
    other_day = datetime.fromtimestamp(max(os.path.getmtime(path) for path in others), timezone.utc).date()
    by_user = defaultdict(list)
    for path in latest:
        match = re.search(r"latest_(\d+)", os.path.basename(path))
        if match:
            by_user[match.group(1)].append(path)
    lines = []
    for uid in sorted(by_user, key=int):
        if uid not in scored:
            continue
        newest = max(os.path.getmtime(path) for path in by_user[uid])
        saved = datetime.fromtimestamp(newest, timezone.utc).date()
        if saved < other_day:
            lines.append(f"latest posts look stale for user {uid}")
    return lines


def summary(user):
    metrics = user.get("public_metrics") or {}
    bio = re.sub(r"\s+", " ", (user.get("description") or "").strip())
    bio = re.sub(r"https?://\S+", "", bio).strip()
    if len(bio) > 90:
        bio = bio[:87].rstrip() + "…"
    stats = (f"{fmt_num(metrics.get('followers_count'))} followers · "
             f"{fmt_num(metrics.get('tweet_count'))} posts")
    return f"{bio or '(no bio)'} — {stats}"


def link(user):
    handle = user.get("username", "?")
    return f"[@{handle}](https://x.com/{handle})"


def optional_weight(value, fallback):
    if value is None or value == "":
        return fallback
    return whole_number(value)


def has_weight(cfg, key):
    return key in cfg and cfg.get(key) not in (None, "")


DEPRECATED_WEIGHTS = (
    ("mutual_bonus", "mutual_reply_bonus"),
    ("new_follower_credit", "new_follower_bonus"),
)


def aliased_weight(cfg, kept, old, fallback):
    if has_weight(cfg, old):
        print(f"{old} is deprecated; use {kept}.", file=sys.stderr)
        if not has_weight(cfg, kept):
            return optional_weight(cfg.get(old), fallback)
    return optional_weight(cfg.get(kept), fallback)


def apply_loaded_config(cfg, loaded):
    for kept, old in DEPRECATED_WEIGHTS:
        if has_weight(loaded, old) and not has_weight(loaded, kept):
            cfg.pop(kept, None)
    cfg.update(loaded)
    return cfg


def resolve_weights(cfg):
    like_weight = whole_number(cfg.get("like_weight", 1))
    reply_weight = whole_number(cfg.get("reply_weight", 3))
    return {
        "like_weight": like_weight,
        "reply_weight": reply_weight,
        "repost_weight": optional_weight(cfg.get("repost_weight"), like_weight),
        "quote_weight": optional_weight(cfg.get("quote_weight"), reply_weight),
        "mutual_bonus": aliased_weight(cfg, "mutual_bonus", "mutual_reply_bonus", 0),
        "new_follower_credit": aliased_weight(
            cfg, "new_follower_credit", "new_follower_bonus", 0),
        "thread_reply_factor": optional_weight(cfg.get("thread_reply_factor"), 0.5),
        "author_engaged_bonus": optional_weight(cfg.get("author_engaged_bonus"), 1.0),
        "negative_reply_weight": negative_reply_weight_from(
            cfg.get("negative_reply_weight", NEGATIVE_REPLY_WEIGHT)),
    }


def active_counts(likes, replies, report):
    if report == "likes":
        return likes, Counter()
    if report == "replies":
        return Counter(), replies
    return likes, replies


def append_table(lines, title, counts, unit, ranked, data, top, level=2):
    lines += ["#" * level + f" {title}", "",
              f"| # | Who | {unit} | Score | Relationship |",
              "|---|---|---|---|---|"]
    for index, (uid, count) in enumerate(counts.most_common(top), 1):
        user = data.users.get(uid, {"username": uid})
        lines.append(
            f"| {index} | {user.get('name', '')} {link(user)} | {count} | "
            f"{ranked[uid]} | {data.relation(uid)} |"
        )
    if not counts:
        lines.append("| – | none | – | – | – |")
    lines.append("")


def suggestion_detail(report, likes, replies, uid):
    like_text = counted(likes[uid], "like", "likes")
    reply_text = counted(replies[uid], "reply", "replies")
    if report == "likes":
        return like_text
    if report == "replies":
        return reply_text
    return f"{like_text}, {reply_text}"


def kept_user(data, uid):
    if not uid or uid == data.me:
        return False
    handle = data.users.get(uid, {}).get("username", "")
    return handle.lower() not in getattr(data, "exclude", set())


def display_name(data, uid):
    return "@" + data.users.get(uid, {}).get("username", uid)


def each_utc_day(since, until):
    start = since.astimezone(timezone.utc)
    end = until.astimezone(timezone.utc)
    cursor = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    while cursor <= end:
        day_end = cursor + timedelta(days=1)
        yield cursor.date(), max(start, cursor), min(end + timedelta(seconds=1), day_end)
        cursor = day_end


def snippet(text):
    text = re.sub(r"\s+", " ", (text or "").strip())
    if len(text) > 90:
        return text[:87].rstrip() + "…"
    return text


# A report quote stays in the line while it fits a short block. Past this,
# the line is a link to the post, so a long note does not stretch the card.
QUOTE_LAYOUT_CHARS = 600
READ_THE_POST = "Read the post"
REPLY_TEXT_FIELDS = (
    "author_handle", "author_id", "post_id", "post_url", "text",
    "replied_to_post_id", "depth", "addresses", "owner_replied_back",
)


def collapsed(text):
    return re.sub(r"\s+", " ", (text or "").strip())


def full_text(post):
    """note_tweet.text when that field is present, otherwise text."""
    if not isinstance(post, dict):
        return ""
    note = post.get("note_tweet")
    if isinstance(note, dict):
        note_text = note.get("text")
        if isinstance(note_text, str) and note_text != "":
            return note_text
    return post.get("text") or ""


def quote_for_layout(text):
    """Full collapsed quote, or None when it does not fit the report."""
    flat = collapsed(text)
    if len(flat) <= QUOTE_LAYOUT_CHARS:
        return flat
    return None


def linked_quote(text, url):
    """Markdown quote, or a post link when the text does not fit."""
    shown = quote_for_layout(text)
    if shown is None:
        if url:
            return f"[{READ_THE_POST}]({url})"
        return "“…”"
    body = shown or "Post"
    quoted = f"“{body}”"
    if url:
        return f"[{quoted}]({url})"
    return quoted


def leading_mentions(text):
    """@handles at the start of a post, before the rest of the sentence."""
    mentions = []
    rest = (text or "").lstrip()
    while rest.startswith("@"):
        match = re.match(r"@([A-Za-z0-9_]{1,15})(?![A-Za-z0-9_])", rest)
        if not match:
            break
        mentions.append(match.group(1))
        rest = rest[match.end():].lstrip(" \t,")
        if rest.startswith("\n") and rest.lstrip().startswith("@"):
            rest = rest.lstrip()
    return mentions


def addresses_for(text, in_reply_to_user_id, owner_id, owner_handle):
    """owner, grok_only, or others_only.

    Leading @mentions decide when they are present. A reply whose leading
    mentions are only @grok is grok_only. Only other non-owner accounts is
    others_only. Otherwise a reply to the owner, or one with no leading
    mention, is owner.
    """
    owner = (owner_handle or "").lstrip("@").lower()
    mentions = [name.lower() for name in leading_mentions(text)]
    if mentions:
        if owner and owner in mentions:
            return "owner"
        if all(name == "grok" for name in mentions):
            return "grok_only"
        return "others_only"
    if str(in_reply_to_user_id or "") == str(owner_id):
        return "owner"
    if not in_reply_to_user_id:
        return "owner"
    return "others_only"


THEMES = {
    "midnight": dict(top=(10, 14, 39), bot=(3, 5, 18), glow=(45, 60, 140), orbit=(120, 140, 220, 55),
                     ring0=(126, 160, 255, 255), ring=(90, 110, 190, 255), label_bg=(5, 8, 25, 170),
                     label=(225, 232, 255, 255), title=(240, 244, 255, 255), sub=(160, 175, 230, 255)),
    "light": dict(top=(248, 250, 255), bot=(226, 233, 246), glow=(255, 255, 255), orbit=(90, 110, 160, 70),
                  ring0=(59, 105, 230, 255), ring=(150, 170, 215, 255), label_bg=(255, 255, 255, 210),
                  label=(25, 35, 60, 255), title=(15, 25, 50, 255), sub=(80, 95, 130, 255)),
    "sunset": dict(top=(58, 18, 74), bot=(232, 106, 72), glow=(255, 170, 110), orbit=(255, 220, 190, 70),
                   ring0=(255, 200, 120, 255), ring=(250, 150, 120, 255), label_bg=(40, 10, 40, 170),
                   label=(255, 240, 225, 255), title=(255, 246, 236, 255), sub=(255, 215, 190, 255)),
}
FONTS = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    ("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
     "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
    ("/Library/Fonts/Arial Bold.ttf", "/Library/Fonts/Arial.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf",
     "/System/Library/Fonts/Supplemental/Arial.ttf"),
    ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf"),
)
# Used when the UI font has no glyph (Hangul, CJK, kana). First match wins.
CJK_FONTS = (
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKkr-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "C:/Windows/Fonts/malgun.ttf",
    "C:/Windows/Fonts/malgunbd.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msgothic.ttc",
)
# Color emoji fonts are bitmap faces and only load at a fixed pixel size.
EMOJI_FONTS = (
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
    "/System/Library/Fonts/Apple Color Emoji.ttc",
    "C:/Windows/Fonts/seguiemj.ttf",
)
EMOJI_FONT_SIZE = 109
_FONT_CACHE = {}
_GLYPH_CACHE = {}
_PROBE_INK = {}


def font(size, bold=True):
    from PIL import ImageFont
    for bold_path, regular_path in FONTS:
        path = bold_path if bold else regular_path
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
        other = regular_path if bold else bold_path
        if os.path.exists(other):
            return ImageFont.truetype(other, size)
    return ImageFont.load_default()


def _cached_font(path, size):
    key = (path, size)
    loaded = _FONT_CACHE.get(key)
    if loaded is not None:
        return loaded
    from PIL import ImageFont
    try:
        loaded = ImageFont.truetype(path, size)
    except OSError:
        loaded = None
    _FONT_CACHE[key] = loaded
    return loaded


def cjk_font(size):
    for path in CJK_FONTS:
        if os.path.exists(path):
            loaded = _cached_font(path, size)
            if loaded is not None:
                return loaded
    return None


def emoji_font():
    for path in EMOJI_FONTS:
        if not os.path.exists(path):
            continue
        loaded = _cached_font(path, EMOJI_FONT_SIZE)
        if loaded is not None:
            return loaded
    return None


def _font_key(face):
    return (getattr(face, "path", None), getattr(face, "size", None), id(face))


def _font_covers(face, char):
    """True when face can draw char. Whitespace and joiners always count."""
    if not char or char.isspace():
        return True
    if unicodedata.category(char) in ("Mn", "Me", "Mc", "Cf", "Cc"):
        return True
    key = _font_key(face) + (char,)
    cached = _GLYPH_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        bbox = face.getbbox(char)
    except (OSError, ValueError):
        _GLYPH_CACHE[key] = False
        return False
    if bbox[3] <= bbox[1]:
        _GLYPH_CACHE[key] = False
        return False
    missing = _notdef_ink(face)
    covered = _ink_bytes(face, char) != missing
    _GLYPH_CACHE[key] = covered
    return covered


def _notdef_ink(face):
    key = _font_key(face)
    cached = _PROBE_INK.get(key)
    if cached is None:
        cached = _ink_bytes(face, "\uffff")
        _PROBE_INK[key] = cached
    return cached


def _ink_bytes(face, char):
    from PIL import Image, ImageDraw
    size = max(8, int(getattr(face, "size", 16) or 16))
    image = Image.new("L", (size * 3, size * 2), 0)
    try:
        ImageDraw.Draw(image).text((1, 1), char, font=face, fill=255)
    except (OSError, ValueError):
        return b""
    return image.tobytes()


def _cluster_continues(nxt, current):
    if current.endswith("\u200d"):
        return True
    if nxt in ("\u200d", "\ufe0e", "\ufe0f"):
        return True
    if unicodedata.category(nxt) in ("Mn", "Me", "Mc"):
        return True
    return "\U0001F3FB" <= nxt <= "\U0001F3FF"


def text_clusters(text):
    """User-visible pieces. Emoji sequences and combining marks stay together."""
    chars = list(text or "")
    clusters = []
    index = 0
    while index < len(chars):
        piece = chars[index]
        index += 1
        if "\U0001F1E6" <= piece <= "\U0001F1FF" and index < len(chars) and "\U0001F1E6" <= chars[index] <= "\U0001F1FF":
            piece += chars[index]
            index += 1
        while index < len(chars) and _cluster_continues(chars[index], piece):
            piece += chars[index]
            index += 1
        clusters.append(piece)
    return clusters


def _is_emoji(cluster):
    for char in cluster:
        code = ord(char)
        if code >= 0x1F000 or code == 0x20E3:
            return True
        if 0x2300 <= code <= 0x23FF or 0x2600 <= code <= 0x27BF or 0x2B00 <= code <= 0x2BFF:
            return True
        if 0x1F1E6 <= code <= 0x1F1FF:
            return True
    return False


class LabelFace:
    """One label size, with a CJK font and a scaled color-emoji font when present."""

    def __init__(self, size, bold=True):
        self.size = max(1, int(size))
        self.bold = bold
        self.primary = font(self.size, bold=bold)
        self.cjk = cjk_font(self.size)
        self.emoji = emoji_font()
        self._sprites = {}

    def kind(self, cluster):
        if not cluster:
            return None
        if _is_emoji(cluster) and self._emoji_covers(cluster):
            return "emoji"
        if self._covers(self.primary, cluster):
            return "primary"
        if self.cjk is not None and self._covers(self.cjk, cluster):
            return "cjk"
        return None

    def _covers(self, face, cluster):
        return all(_font_covers(face, char) for char in cluster)

    def _emoji_covers(self, cluster):
        if self.emoji is None:
            return False
        try:
            bbox = self.emoji.getbbox(cluster)
        except (OSError, ValueError):
            return False
        return bbox[3] > bbox[1]

    def runs(self, text):
        runs = []
        for cluster in text_clusters(text):
            kind = self.kind(cluster)
            if kind is None:
                continue
            if runs and runs[-1][0] == kind and kind != "emoji":
                runs[-1][1] += cluster
            else:
                runs.append([kind, cluster])
        return runs

    def width(self, text):
        total = 0
        for kind, chunk in self.runs(text):
            total += self._chunk_width(kind, chunk)
        return total

    def _chunk_width(self, kind, chunk):
        if kind == "emoji":
            return sum(self._sprite(cluster).width for cluster in text_clusters(chunk))
        face = self.cjk if kind == "cjk" else self.primary
        try:
            return face.getlength(chunk)
        except (OSError, ValueError, AttributeError):
            return float(len(chunk) * self.size * 0.6)

    def _sprite(self, cluster):
        cached = self._sprites.get(cluster)
        if cached is not None:
            return cached
        from PIL import Image, ImageDraw
        bbox = self.emoji.getbbox(cluster)
        width = max(1, bbox[2] - bbox[0])
        height = max(1, bbox[3] - bbox[1])
        sheet = Image.new("RGBA", (width + 2, height + 2), (0, 0, 0, 0))
        ImageDraw.Draw(sheet).text(
            (1 - bbox[0], 1 - bbox[1]), cluster, font=self.emoji, embedded_color=True)
        target_h = max(8, self.size)
        target_w = max(1, round(sheet.width * target_h / sheet.height))
        sheet = sheet.resize((target_w, target_h), Image.Resampling.LANCZOS)
        self._sprites[cluster] = sheet
        return sheet

    def fit(self, text, limit):
        """Shorten text so it fits on one line. Drop characters no font can draw."""
        clusters = [cluster for cluster in text_clusters(text) if self.kind(cluster)]
        if not clusters:
            return ""
        if limit <= 0:
            return ""
        if self._width_of(clusters) <= limit:
            return "".join(clusters)
        ellipsis = "…" if self.kind("…") else ""
        while clusters:
            body = "".join(clusters).rstrip()
            fitted = body + ellipsis if body else ""
            if fitted and self.width(fitted) <= limit:
                return fitted
            clusters.pop()
            while clusters and clusters[-1].isspace():
                clusters.pop()
        return ""

    def _width_of(self, clusters):
        return self.width("".join(clusters))

    def draw(self, draw, image, text, x, y, fill):
        cursor = x
        for kind, chunk in self.runs(text):
            if kind == "emoji":
                for cluster in text_clusters(chunk):
                    sprite = self._sprite(cluster)
                    if image is not None:
                        _paste(image, sprite, cursor, y)
                    cursor += sprite.width
                continue
            face = self.cjk if kind == "cjk" else self.primary
            draw.text((cursor, y), chunk, font=face, fill=fill)
            cursor += self._chunk_width(kind, chunk)


def _paste(image, sprite, x, y):
    try:
        image.paste(sprite, (int(x), int(y)), sprite)
    except (ValueError, IndexError):
        return


def picture_lines(user):
    """Lines under one avatar: display name, then @username.

    A missing or blank name leaves the @username on its own.
    """
    username = re.sub(r"\s+", "", str((user or {}).get("username") or "").strip().lstrip("@"))
    handle = f"@{username}" if username else ""
    name = re.sub(r"\s+", " ", str((user or {}).get("name") or "").replace("\n", " ").replace("\r", " ")).strip()
    if not name:
        return (handle,) if handle else ()
    if handle:
        return (name, handle)
    return (name,)


def fitted_picture_lines(lines, name_face, handle_face, limit):
    """The lines actually drawn. An unrenderable name falls back to @username."""
    lines = tuple(lines or ())
    if not lines:
        return []
    if len(lines) == 1:
        text = name_face.fit(lines[0], limit)
        return [text] if text else []
    name = name_face.fit(lines[0], limit)
    handle = handle_face.fit(lines[1], limit)
    drawn = []
    if name:
        drawn.append(name)
    if handle:
        drawn.append(handle)
    return drawn


def draw_caption(draw, image, lines, name_face, handle_face, x, y, limit,
                 fill_bg, fill_name, fill_handle, scale):
    """One pill under an avatar. Display name on top, @username smaller below."""
    drawn = fitted_picture_lines(lines, name_face, handle_face, limit)
    if not drawn:
        return
    if len(drawn) == 1:
        specs = [(drawn[0], name_face, fill_name)]
    else:
        specs = [(drawn[0], name_face, fill_name), (drawn[1], handle_face, fill_handle)]
    widths = [face.width(text) for text, face, _fill in specs]
    text_width = max(widths) if widths else 0
    pad_x = 6 * scale
    pad_top = 2 * scale
    # The old one-line pill left about 4*scale under the em square so @ and y fit.
    pad_bottom = 4 * scale
    gap = 2 * scale
    block = sum(face.size for _text, face, _fill in specs) + gap * (len(specs) - 1)
    left = x - text_width / 2
    top = y
    box = (left - pad_x, top - pad_top, left + text_width + pad_x, top + block + pad_bottom)
    radius = max(1, (box[3] - box[1]) / 2)
    draw.rounded_rectangle(box, radius=radius, fill=fill_bg)
    cursor = top
    for text, face, fill in specs:
        face.draw(draw, image, text, x - face.width(text) / 2, cursor, fill)
        cursor += face.size + gap


def fetch_avatar(user, cache_dir, size):
    from PIL import Image, ImageDraw
    url = user.get("profile_image_url") or ""
    path = os.path.join(cache_dir, f"{user.get('id', 'x')}.img")
    img = None
    try:
        if not os.path.exists(path) and url:
            if url.startswith(("http://", "https://")):
                remote = url.replace("_normal", "_400x400")
                req = urllib.request.Request(remote, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    blob = resp.read()
                with open(path, "wb") as fh:
                    fh.write(blob)
            elif os.path.isfile(url):
                with open(url, "rb") as src, open(path, "wb") as fh:
                    fh.write(src.read())
        if os.path.exists(path):
            img = Image.open(path).convert("RGB")
    except Exception:
        img = None
    if img is None:
        img = Image.new("RGB", (400, 400), (60, 70, 110))
        draw = ImageDraw.Draw(img)
        letter = (user.get("username") or "?")[:1].upper()
        face = font(200)
        width = draw.textlength(letter, font=face)
        draw.text(((400 - width) / 2, 80), letter, font=face, fill=(230, 235, 255))
    width, height = img.size
    side = min(width, height)
    img = img.crop(((width - side) // 2, (height - side) // 2,
                    (width + side) // 2, (height + side) // 2))
    img = img.resize((size * 2, size * 2), Image.LANCZOS)
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 2 - 1, size * 2 - 1), fill=255)
    img.putalpha(mask)
    return img.resize((size, size), Image.LANCZOS)


def ring_geometry(rings):
    """The original ring layout. Three rings is the usual full picture."""
    if rings >= 4:
        return {
            "cy": 0.545,
            "centre": 0.118,
            "per_ring": [8, 14, 20, 26],
            "radius": [0.150, 0.248, 0.340, 0.430],
            "size": [0.062, 0.048, 0.038, 0.031],
            "name_width": [1.7, 1.35, 1.15, 1.05],
        }
    return {
        "cy": 0.535,
        "centre": 0.165,
        "per_ring": [8, 14, 20][:rings],
        "radius": [0.19, 0.30, 0.395][:rings],
        "size": [0.085, 0.064, 0.05][:rings],
        "name_width": [1.45, 1.45, 1.45][:rings],
    }


def layout_for_count(count, rings):
    """Use fewer, larger rings when only a handful of neighbours showed up."""
    rings = max(1, min(int(rings), 4))
    if count <= 0:
        return {
            "cy": 0.52, "centre": 0.30,
            "per_ring": [], "radius": [], "size": [], "name_width": [],
        }
    if count <= 8:
        return {
            "cy": 0.56,
            "centre": 0.26 if count <= 3 else 0.22,
            "per_ring": [8],
            "radius": [0.36 if count <= 4 else 0.34],
            "size": [0.16 if count <= 3 else 0.13 if count <= 5 else 0.11],
            "name_width": [1.8],
        }
    if count <= 22 and rings >= 2:
        return {
            "cy": 0.55,
            "centre": 0.18,
            "per_ring": [8, 14],
            "radius": [0.24, 0.40],
            "size": [0.105, 0.078],
            "name_width": [1.55, 1.4],
        }
    return ring_geometry(rings)


def draw_house_frame(draw, x, y, size, color, width, gap, roof=0.32):
    """Thin home-shaped outline (roof peak + walls + flat base) around a round avatar."""
    half = size / 2 + gap
    eave = y - size * 0.18
    peak = y - half - size * roof
    overhang = half + size * 0.10
    walls = [(x - half, eave), (x - half, y + half), (x + half, y + half), (x + half, eave)]
    draw.line(walls, fill=color, width=width, joint="curve")
    draw.line([(x - overhang, eave + size * 0.06), (x, peak), (x + overhang, eave + size * 0.06)],
              fill=color, width=width, joint="curve")


def draw_circle(data, me_user, scores, path, rings=3, show_names=True, width=1200,
                subtitle="Top neighbours of the last 7 days", theme="midnight"):
    theme_colors = THEMES.get(theme, THEMES["midnight"])
    from PIL import Image, ImageDraw, ImageFilter
    cache = os.path.join(os.path.dirname(os.path.abspath(path)), ".avatar_cache")
    os.makedirs(cache, exist_ok=True)
    scale = 2
    canvas_size = width * scale
    background = Image.new("RGB", (canvas_size, canvas_size))
    top, bottom = theme_colors["top"], theme_colors["bot"]
    draw = ImageDraw.Draw(background)
    for y in range(canvas_size):
        blend = y / canvas_size
        color = tuple(int(top[i] + (bottom[i] - top[i]) * blend) for i in range(3))
        draw.line([(0, y), (canvas_size, y)], fill=color)
    glow = Image.new("L", (canvas_size, canvas_size), 0)
    ImageDraw.Draw(glow).ellipse((canvas_size * .18, canvas_size * .18,
                                  canvas_size * .82, canvas_size * .82), fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(canvas_size * .12))
    background = Image.composite(Image.new("RGB", (canvas_size, canvas_size), theme_colors["glow"]),
                                 background, glow)
    canvas = background.convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    ranked = [uid for uid, _points in scores.most_common()
              if uid in data.users and uid != data.me]
    layout = layout_for_count(len(ranked), rings)
    cx, cy = canvas_size // 2, int(canvas_size * layout["cy"])
    per_ring = layout["per_ring"]
    radius = [canvas_size * r for r in layout["radius"]]
    avatar_size = [int(canvas_size * s) for s in layout["size"]]
    for orbit in radius:
        draw.ellipse((cx - orbit, cy - orbit, cx + orbit, cy + orbit),
                     outline=theme_colors["orbit"], width=2 * scale)
    name_faces = []
    handle_faces = []
    for size in avatar_size:
        name_px = max(12, int(size * 0.17))
        name_faces.append(LabelFace(name_px, bold=True))
        handle_faces.append(LabelFace(max(11, int(name_px * 0.72)), bold=False))
    index = 0
    for ring_index in range(len(per_ring)):
        count = min(per_ring[ring_index], max(0, len(ranked) - index))
        if count == 0:
            break
        size = avatar_size[ring_index]
        for slot in range(count):
            uid = ranked[index]
            index += 1
            angle = -math.pi / 2 + 2 * math.pi * slot / count + (ring_index % 2) * math.pi / count
            x = cx + radius[ring_index] * math.cos(angle)
            y = cy + radius[ring_index] * math.sin(angle)
            ring_color = theme_colors["ring0"] if ring_index == 0 else theme_colors["ring"]
            pad = 3 * scale
            draw_house_frame(draw, x, y, size, ring_color, 2 * scale, pad)
            user = data.users[uid]
            avatar = fetch_avatar(user, cache, size)
            canvas.alpha_composite(avatar, (int(x - size / 2), int(y - size / 2)))
            if show_names:
                lines = picture_lines(user)
                wedge = 2 * radius[ring_index] * math.sin(math.pi / max(count, 1))
                limit = min(size * layout["name_width"][ring_index], wedge * 0.92)
                draw_caption(
                    draw, canvas, lines, name_faces[ring_index], handle_faces[ring_index],
                    x, y + size / 2 + pad + 4 * scale, limit,
                    theme_colors["label_bg"], theme_colors["label"], theme_colors["sub"], scale)
    centre = int(canvas_size * layout["centre"])
    draw_house_frame(draw, cx, cy, centre, theme_colors["ring0"], 5 * scale, 4 * scale, roof=0.2)
    canvas.alpha_composite(fetch_avatar(me_user, cache, centre), (cx - centre // 2, cy - centre // 2))
    title_font = font(int(canvas_size * .032))
    subtitle_font = font(int(canvas_size * .016), bold=False)
    title = f"@{me_user.get('username')}'s X Neighbours"
    while title_font.size > 16 and draw.textlength(title, font=title_font) > canvas_size * 0.9:
        title_font = font(title_font.size - 2)
    draw.text(((canvas_size - draw.textlength(title, font=title_font)) / 2, canvas_size * .018),
              title, font=title_font, fill=theme_colors["title"])
    sub_y = canvas_size * .018 + title_font.size + 10 * scale
    while subtitle_font.size > 12 and draw.textlength(subtitle, font=subtitle_font) > canvas_size * 0.9:
        subtitle_font = font(subtitle_font.size - 1, bold=False)
    draw.text(((canvas_size - draw.textlength(subtitle, font=subtitle_font)) / 2, sub_y),
              subtitle, font=subtitle_font, fill=theme_colors["sub"])
    canvas.convert("RGB").resize((width, width), Image.LANCZOS).save(path, optimize=True)


DEFAULTS = {
    "handle": None,
    "user_id": None,
    "name": "",
    "like_weight": 1,
    "reply_weight": 3,
    "negative_reply_weight": -3,
    "mutual_bonus": 2,
    "new_follower_credit": 1,
    "waiting_rule": {
        "per_person": True,
        "latest_unreplied": True,
    },
    "repost_weight": None,
    "quote_weight": None,
    "exclude": ["grok"],
    "rings": 3,
    "show_names": True,
    "first_run_days": 2,
    "trial_post_count": TRIAL_POST_COUNT,
    "items_per_user": 3,
    "theme": "midnight",
    "windows": ["week"],
    "top": 10,
    "report": "both",
    "per_post": False,
    "per_day": False,
    "good_neighbours": None,
    "good_neighbours_cap": None,
    "tone_labels": None,
    "snapshot_dir": None,
    "timezone": "",
    "fresh_hours": None,
    "state": None,
}
OPEN_ITEM_FIELDS = ("kind", "handle", "reason", "link", "status")
OPEN_ITEM_KEEP = {"done", "dropped"}
WINDOWS = {
    "day": ("last 24 hours", 1, "Top neighbours of the last 24 hours"),
    "week": ("last 7 days", 7, "Top neighbours of the last 7 days"),
}
REPORTS = ("likes", "replies", "both")
SUBTITLES = {
    "both": {
        "day": "Top neighbours of the last 24 hours",
        "week": "Top neighbours of the last 7 days",
        "first": "Neighbours from your latest posts",
    },
    "likes": {
        "day": "Top likers of the last 24 hours",
        "week": "Top likers of the last 7 days",
        "first": "Neighbours from your latest posts",
    },
    "replies": {
        "day": "Top repliers of the last 24 hours",
        "week": "Top repliers of the last 7 days",
        "first": "Neighbours from your latest posts",
    },
}


def whole_number(value):
    number = float(value)
    return int(number) if number == int(number) else number


def hidden_user(data, uid):
    if not uid or uid == data.me:
        return True
    return data.users.get(uid, {}).get("username", "").lower() in getattr(data, "exclude", set())


def stranger(data, uid):
    """True when a loaded following list does not include this person.

    With no following file, nobody is marked. The first report skips that
    fetch, and an empty list would otherwise mark every neighbour.
    """
    if not getattr(data, "following_known", False):
        return False
    return uid not in data.following


def ago(when, now):
    seconds = max(0, (now - when).total_seconds())
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))}m ago"
    if seconds < 86400:
        return f"{max(1, int(seconds // 3600))}h ago"
    return f"{max(1, int(seconds // 86400))}d ago"


def utc_now():
    """Wall clock in UTC. Reply ages use this, not the report window end."""
    return datetime.now(timezone.utc)


def post_text(data, pid):
    text = collapsed(full_text(data.posts.get(pid) or {}))
    return text or "your post"


def status_url(data, uid, post_id):
    handle = data.users.get(uid, {}).get("username", uid)
    return f"https://x.com/{handle}/status/{post_id}"


def resolve_good_neighbours_cap(value):
    """None or 0 means uncapped. A positive integer is the list cap."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("good_neighbours_cap must be a positive integer, 0, or null")
    if isinstance(value, float) and value != int(value):
        raise ValueError("good_neighbours_cap must be a positive integer, 0, or null")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "good_neighbours_cap must be a positive integer, 0, or null"
        ) from exc
    if number < 0:
        raise ValueError("good_neighbours_cap must not be negative")
    if number == 0:
        return None
    return number


def load_good_neighbours(path, cap=None):
    """Personal list. A missing file is an empty list. cap None loads every entry."""
    cap = resolve_good_neighbours_cap(cap)
    if not path or not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("neighbours") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        return []
    people = []
    for item in rows:
        if not isinstance(item, dict) or not item.get("id") or not item.get("username"):
            continue
        people.append({
            "id": str(item["id"]),
            "username": str(item["username"]).lstrip("@"),
            "name": item.get("name") or str(item["username"]).lstrip("@"),
            "added": item.get("added") or "",
        })
        if cap is not None and len(people) >= cap:
            break
    return people


def good_neighbour_ids(neighbours):
    ids = {person["id"] for person in neighbours}
    names = {person["username"].lower() for person in neighbours}
    return ids, names


def is_good_neighbour(uid, username, ids, names):
    return uid in ids or (username or "").lower() in names


def waiting_rule_from(value):
    rule = dict(DEFAULTS["waiting_rule"])
    if isinstance(value, dict):
        for key in rule:
            if key in value:
                rule[key] = as_bool(value[key])
    return rule


THREAD_REPLY_CAP = 3


def reply_text_rows(data, since, until, owner_handle):
    """One row per reply or quote to the owner in the window.

    text is note_tweet.text when present, otherwise text. depth 1 is a
    direct reply or quote of the owner's post. addresses is owner,
    grok_only, or others_only.
    """
    posts = {}

    def add(raw):
        if not isinstance(raw, dict) or raw.get("id") is None:
            return
        post = set_referenced(dict(raw))
        post["id"] = str(post["id"])
        if post.get("author_id") is not None:
            post["author_id"] = str(post["author_id"])
        if post.get("in_reply_to_user_id") is not None:
            post["in_reply_to_user_id"] = str(post["in_reply_to_user_id"])
        if post.get("conversation_id") is not None:
            post["conversation_id"] = str(post["conversation_id"])
        pid = post["id"]
        old = posts.get(pid)
        if old is None or (not full_text(old) and full_text(post)):
            posts[pid] = post
        elif isinstance(post.get("note_tweet"), dict) and post["note_tweet"].get("text"):
            if not (isinstance(old.get("note_tweet"), dict) and old["note_tweet"].get("text")):
                posts[pid] = post

    for source in data.posts.values():
        add(source)
    for source in data.mentions:
        add(source)
    for bucket in data.quotes.values():
        for source in bucket:
            add(source)
    for source in data._my_posts:
        add(source)
    for source in data._expanded_posts:
        add(source)

    roots = {str(pid) for pid in data.owner_original_ids}
    me = str(data.me)
    memo = {}

    def place(pid, seen):
        if pid in memo:
            return memo[pid]
        node = posts.get(pid)
        if node is None or pid in seen:
            return None
        parent = reply_parent_id(node)
        if parent in roots:
            found = (1, parent)
        elif parent and parent in posts:
            seen.add(pid)
            below = place(parent, seen)
            found = (below[0] + 1, below[1]) if below else None
        else:
            found = None
        memo[pid] = found
        return found

    def attach(post):
        pid = str(post.get("id") or "")
        parent = reply_parent_id(post)
        found = place(pid, set())
        if found:
            return found[0], parent or found[1]
        owner_posts = data.owner_post_ids()
        quoted = next(
            (qid for qid in referenced_ids(post, "quoted") if qid in owner_posts),
            None,
        )
        if quoted and not parent:
            return 1, quoted
        if parent and parent in owner_posts:
            return 2, parent
        return None

    rows = []
    seen_ids = set()
    candidates = list(data.mentions)
    for bucket in data.quotes.values():
        candidates.extend(bucket)
    for raw in candidates:
        if not isinstance(raw, dict) or raw.get("id") is None:
            continue
        pid = str(raw["id"])
        if pid in seen_ids:
            continue
        post = posts.get(pid) or raw
        author = str(post.get("author_id") or "")
        if not author or author == me or hidden_user(data, author):
            continue
        if not data._in_window(post.get("created_at"), since, until):
            continue
        attached = attach(post)
        if not attached:
            continue
        depth, replied_to = attached
        seen_ids.add(pid)
        text = full_text(post)
        handle = (data.users.get(author) or {}).get("username") or ""
        rows.append({
            "author_handle": str(handle).lstrip("@"),
            "author_id": author,
            "post_id": pid,
            "post_url": status_url(data, author, pid),
            "text": text,
            "replied_to_post_id": str(replied_to or ""),
            "depth": str(depth),
            "addresses": addresses_for(
                text, post.get("in_reply_to_user_id"), me, owner_handle),
            "owner_replied_back": "yes" if pid in data.owner_replied_to else "no",
        })
    rows.sort(key=lambda row: row["post_id"])
    return rows


def write_reply_texts(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(REPLY_TEXT_FIELDS))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in REPLY_TEXT_FIELDS})
    return path


TONE_VALUES = ("positive", "neutral", "negative")
NEGATIVE_REPLY_WEIGHT = -3


def load_reply_tones(path):
    """post_id to tone. A missing file is an empty map. Unknown tones are ignored."""
    if not path or not os.path.isfile(path):
        return {}
    found = {}
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                pid = str(row.get("post_id") or "").strip()
                tone = str(row.get("tone") or "").strip().lower()
                if pid and tone in TONE_VALUES:
                    found[pid] = tone
    except (OSError, csv.Error, UnicodeDecodeError):
        return {}
    return found


def unlabelled_reply_ids(rows, labels):
    """Reply post ids that still need a label. Already labelled ids are left out."""
    labelled = {
        str(pid) for pid, tone in (labels or {}).items() if tone in TONE_VALUES
    }
    return [str(row["post_id"]) for row in rows if str(row["post_id"]) not in labelled]


def unlabelled_note(count):
    count = int(count or 0)
    if count <= 0:
        return ""
    if count == 1:
        return "1 reply has no label yet"
    return f"{count} replies have no label yet"


def negative_reply_weight_from(value):
    if value is None or value == "":
        return NEGATIVE_REPLY_WEIGHT
    number = whole_number(value)
    if number >= 0:
        raise SystemExit("negative_reply_weight must be below zero")
    return number


def reply_parent_id(post):
    replied = referenced_ids(post, "replied_to")
    if replied:
        return replied[0]
    for key in ("in_reply_to_tweet_id", "in_reply_to_status_id", "in_reply_to_post_id"):
        value = post.get(key)
        if value:
            return str(value)
    return None


def thread_reply_credit(data, replies, since, until, reply_weight, factor, bonus,
                        weight_for=None):
    posts = {}

    def add(raw):
        if not isinstance(raw, dict) or raw.get("id") is None:
            return
        post = set_referenced(dict(raw))
        post["id"] = str(post["id"])
        if post.get("author_id") is not None:
            post["author_id"] = str(post["author_id"])
        if post.get("conversation_id") is not None:
            post["conversation_id"] = str(post["conversation_id"])
        pid = post["id"]
        old = posts.get(pid)
        if old is None or (reply_parent_id(old) is None and reply_parent_id(post)):
            posts[pid] = post

    for source in data.posts.values():
        add(source)
    for source in data.mentions:
        add(source)
    for bucket in data.quotes.values():
        for source in bucket:
            add(source)
    for source in data._my_posts:
        add(source)
    for source in data._expanded_posts:
        add(source)

    roots = {str(pid) for pid in data.owner_original_ids}
    me = str(data.me)
    memo = {}

    def place(pid, seen):
        if pid in memo:
            return memo[pid]
        node = posts.get(pid)
        if node is None or pid in seen:
            return None
        parent = reply_parent_id(node)
        if parent in roots:
            found = (1, parent)
        elif parent and parent in posts:
            seen.add(pid)
            below = place(parent, seen)
            found = (below[0] + 1, below[1]) if below else stopped(node)
        else:
            found = stopped(node)
        memo[pid] = found
        return found

    def stopped(node):
        root = node.get("conversation_id")
        parent = reply_parent_id(node)
        if root not in roots and parent in posts:
            root = posts[parent].get("conversation_id")
        if root in roots and str(node.get("id")) != root:
            return (2, root)
        return None

    rows = []
    seen_ids = set()
    for reply in replies:
        pid = str(reply.get("id") or "")
        if not pid or pid in seen_ids:
            continue
        seen_ids.add(pid)
        post = posts.get(pid) or reply
        author = str(post.get("author_id") or "")
        if hidden_user(data, author):
            continue
        if not data._in_window(post.get("created_at"), since, until):
            continue
        # A missing parent id cannot prove depth. Do not guess depth 2.
        if reply_parent_id(post) is None:
            continue
        found = place(pid, set())
        if not found:
            continue
        depth, root = found
        if post.get("conversation_id") not in (None, root):
            continue
        rows.append((author, root, depth, ts(post["created_at"]), pid))

    credit = defaultdict(float)
    if factor:
        buckets = defaultdict(list)
        for author, root, depth, when, pid in rows:
            if depth not in (2, 3):
                continue
            if weight_for is not None and not weight_for(pid)[0]:
                continue
            buckets[(author, root)].append((when, pid))
        for (author, _root), group in buckets.items():
            group.sort()
            for _when, pid in group[:THREAD_REPLY_CAP]:
                weight = reply_weight if weight_for is None else weight_for(pid)[0]
                credit[author] += factor * weight
    if bonus:
        times = defaultdict(list)
        for post in posts.values():
            author = post.get("author_id")
            if author is not None and str(author) != me:
                continue
            if author is None and str(post.get("id")) not in data.posts:
                continue
            if not post.get("created_at"):
                continue
            found = place(str(post["id"]), set())
            if found and str(post["id"]) != found[1]:
                times[found[1]].append(ts(post["created_at"]))
        grant = bonus * reply_weight
        given = set()
        for author, root, _depth, when, pid in rows:
            if weight_for is not None and not weight_for(pid)[1]:
                continue
            key = (author, root)
            if key in given:
                continue
            if any(when > stamp for stamp in times.get(root, ())):
                given.add(key)
                credit[author] += grant
    return {uid: value for uid, value in credit.items() if value}


def build_activity(data, since, until, top, like_weight, reply_weight, mode, now,
                   good_neighbours=None, mutual_bonus=0, new_follower_credit=0,
                   repost_weight=None, quote_weight=None,
                   thread_reply_factor=0.5, author_engaged_bonus=1.0,
                   only_posts=None, negative_reply_weight=NEGATIVE_REPLY_WEIGHT,
                   tone_labels=None, owner_handle=""):
    if repost_weight is None:
        repost_weight = like_weight
    if quote_weight is None:
        quote_weight = reply_weight
    thread_reply_factor = optional_weight(thread_reply_factor, 0.5)
    author_engaged_bonus = optional_weight(author_engaged_bonus, 1.0)
    items = []
    seen = set()
    allowed = None if only_posts is None else {str(pid) for pid in only_posts}

    def counts_here(pid):
        return allowed is None or (pid is not None and str(pid) in allowed)

    def add_item(kind, post, author, on_id):
        if hidden_user(data, author) or post.get("id") in seen:
            return
        if not data._in_window(post.get("created_at"), since, until):
            return
        seen.add(post["id"])
        when = ts(post["created_at"])
        conversation = post.get("conversation_id")
        items.append({
            "kind": kind,
            "id": post["id"],
            "author_id": author,
            "text": collapsed(full_text(post)) or "(no text)",
            "created_at": when,
            "on_id": on_id,
            "on_text": post_text(data, on_id) if on_id else "your post",
            "url": status_url(data, author, post["id"]),
            "conversation_id": str(conversation) if conversation else str(on_id or post.get("id") or ""),
            "replied": post["id"] in data.owner_replied_to,
        })

    owner_posts = data.owner_post_ids()
    thread_replies = []
    missing_parent = 0
    starters = data.owner_original_ids

    def in_scope(post, parent):
        if allowed is None:
            return True
        root = str(post.get("conversation_id") or "")
        return root in allowed or (parent is not None and str(parent) in allowed)

    for mention in data.mentions:
        author = mention.get("author_id")
        parent = next(iter(referenced_ids(mention, "replied_to")), None)
        # The report lists a reply only when its direct parent is an owner original.
        # Depth 2–3 still score, through thread_replies below.
        if parent and parent in starters and counts_here(parent):
            add_item("reply", mention, author, parent)
            continue
        if parent:
            if in_scope(mention, parent):
                thread_replies.append(mention)
            continue
        quoted = next(
            (pid for pid in referenced_ids(mention, "quoted")
             if pid in owner_posts and counts_here(pid)),
            None,
        )
        if quoted:
            add_item("quote", mention, author, quoted)
        elif str(mention.get("in_reply_to_user_id") or "") == str(data.me):
            if in_scope(mention, None):
                # No parent id: do not invent thread credit. Note it on the report.
                if data._in_window(mention.get("created_at"), since, until):
                    missing_parent += 1
    for pid, quotes in data.quotes.items():
        for quote in quotes:
            parent = next(iter(referenced_ids(quote, "replied_to")), None)
            if parent and parent not in starters:
                if in_scope(quote, parent):
                    thread_replies.append(quote)
                continue
            if parent:
                if counts_here(parent):
                    add_item("reply", quote, quote.get("author_id"), parent)
            elif counts_here(quote.get("_on_post") or pid):
                add_item("quote", quote, quote.get("author_id"), quote.get("_on_post") or pid)

    likes_c, reposts_c = Counter(), Counter()
    reply_c, quote_c = Counter(), Counter()
    seen_at = defaultdict(list)
    for pid, post in data.posts.items():
        if is_plain_repost(post):
            continue
        if not data._in_window(post.get("created_at"), since, until):
            continue
        if not counts_here(pid):
            continue
        when = ts(post["created_at"])
        for uid in data.likes.get(pid, []):
            if not hidden_user(data, uid):
                likes_c[uid] += 1
                seen_at[uid].append(when)
        for uid in data.reposts.get(pid, []):
            if not hidden_user(data, uid):
                reposts_c[uid] += 1
                seen_at[uid].append(when)
    reply_rows = reply_text_rows(data, since, until, owner_handle)
    tone_of = tone_labels or {}
    by_post = {row["post_id"]: row for row in reply_rows}

    def classify(pid):
        tone = tone_of.get(str(pid))
        if tone not in TONE_VALUES:
            tone = "neutral"
        row = by_post.get(str(pid))
        if row is None:
            return "owner", tone
        return row["addresses"], tone

    def weight_for(pid, kind="reply"):
        addresses, tone = classify(pid)
        if addresses in ("grok_only", "others_only"):
            return 0, False
        if tone == "negative":
            return negative_reply_weight, False
        if kind == "quote":
            return quote_weight, True
        return reply_weight, True

    reply_points = defaultdict(float)
    quote_points = defaultdict(float)
    mutual_replies = Counter()
    for item in items:
        author = item["author_id"]
        weight, bonus_ok = weight_for(item["id"], item["kind"])
        if weight or bonus_ok:
            (quote_c if item["kind"] == "quote" else reply_c)[author] += 1
            if author:
                seen_at[author].append(item["created_at"])
        if weight:
            (quote_points if item["kind"] == "quote" else reply_points)[author] += weight
        if not bonus_ok or item["kind"] != "reply":
            continue
        on_id = item.get("on_id")
        on_post = data.posts.get(on_id) if on_id else None
        if on_post and is_original_post(on_post) and data.relation(author) == "mutual":
            mutual_replies[author] += 1

    zone = getattr(data, "score_zone", None) or timezone.utc
    week_start = (now - timedelta(days=7)).astimezone(zone).date()
    fresh = followers_new_this_week(getattr(data, "snapshot_folder", None), week_start)
    if fresh is None:
        if new_follower_credit:
            note_missing_follower_baseline()
        fresh = set()
    credit = thread_reply_credit(
        data, thread_replies, since, until, reply_weight,
        thread_reply_factor, author_engaged_bonus, weight_for=weight_for)

    def points(uid, which):
        likes = likes_c[uid] if which != "replies" else 0
        reposts = reposts_c[uid] if which != "replies" else 0
        if which == "replies":
            likes = reposts = 0
        total = likes * like_weight + reposts * repost_weight
        if which != "likes":
            total += reply_points[uid] + quote_points[uid]
            total += credit.get(uid, 0)
        relation = data.relation(uid)
        if relation == "mutual" and which != "likes":
            total += mutual_replies[uid] * mutual_bonus
        elif relation == "follows-you" and uid in fresh:
            total += new_follower_credit
        return total

    good = good_neighbours or []
    good_ids, good_names = good_neighbour_ids(good)

    def describe(uid, fallback=None):
        user = data.users.get(uid) or fallback or {"id": uid, "username": uid, "name": uid}
        username = user.get("username") or (fallback or {}).get("username") or uid
        name = user.get("name") or (fallback or {}).get("name") or username
        return {
            "id": uid,
            "name": name,
            "username": username,
            "stranger": stranger(data, uid),
            "good": is_good_neighbour(uid, username, good_ids, good_names),
            "user": user if user.get("id") else {**user, "id": uid, "username": username, "name": name},
        }

    people = set(likes_c) | set(reposts_c) | set(reply_c) | set(quote_c)
    people.update(credit)
    ranked = Counter()
    order = sorted(people, key=lambda uid: (-points(uid, "both"), -reply_c[uid] - quote_c[uid], uid))
    for uid in order:
        ranked[uid] = points(uid, "both")
    catch_ranked = sorted(people, key=lambda uid: (-points(uid, mode), -reply_c[uid] - quote_c[uid], uid))

    groups = defaultdict(list)
    for item in items:
        # Replies, waiting rows, and the page list first-level items.
        # A reply labelled negative stays in scoring and is left out here.
        if tone_of.get(str(item["id"])) == "negative":
            continue
        groups[item["author_id"]].append(item)
    threads = []
    for uid, group in groups.items():
        group.sort(key=lambda item: item["created_at"], reverse=True)
        threads.append({
            **describe(uid),
            "items": group,
        })
    threads.sort(key=lambda thread: (
        -len(thread["items"]),
        -thread["items"][0]["created_at"].timestamp(),
        thread["username"],
    ))
    if mode == "likes":
        threads = []

    interactions = []
    for uid in people:
        reply_n = 0 if mode == "likes" else reply_c[uid] + quote_c[uid]
        like_n = 0 if mode == "replies" else likes_c[uid]
        repost_n = 0 if mode == "replies" else reposts_c[uid]
        if mode == "likes" and like_n + repost_n == 0:
            continue
        if mode == "replies" and reply_n == 0:
            continue
        if reply_n + like_n + repost_n <= 0:
            continue
        interactions.append({
            **describe(uid),
            "replies": reply_n,
            "likes": like_n,
            "reposts": repost_n,
        })
    interactions.sort(key=lambda row: (
        -points(row["id"], mode),
        -(row["replies"] + row["likes"] + row["reposts"]),
        -row["replies"],
        -row["likes"],
        -row["reposts"],
        row["username"],
    ))

    share_counts = []
    for uid in sorted(people, key=lambda item: str(item)):
        if likes_c[uid] + reposts_c[uid] + reply_c[uid] + quote_c[uid] <= 0:
            continue
        info = describe(uid)
        times = seen_at.get(uid) or []
        share_counts.append({
            "user_id": str(uid),
            "handle": info["username"],
            "name": info["name"],
            "replies": reply_c[uid],
            "quotes": quote_c[uid],
            "reposts": reposts_c[uid],
            "likes": likes_c[uid],
            "first_seen": (
                min(times).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if times else ""
            ),
            "last_seen": (
                max(times).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if times else ""
            ),
        })

    def catch_person(uid, fallback=None):
        chosen = None
        for post in data.originals.get(uid) or []:
            if not is_original_post(post):
                continue
            if str(post["id"]) in data.engaged:
                continue
            chosen = post
            break
        if chosen is None:
            return None
        return {
            **describe(uid, fallback),
            "latest": chosen,
            "latest_url": status_url(data, uid, chosen["id"]),
        }

    catch_up = []
    if good:
        for neighbour in good:
            person = catch_person(neighbour["id"], neighbour)
            if person:
                catch_up.append(person)
    else:
        for uid in catch_ranked:
            if points(uid, mode) <= 0:
                continue
            person = catch_person(uid)
            if not person:
                continue
            catch_up.append(person)
            if len(catch_up) >= top:
                break

    return {
        "totals": {
            "replies": sum(1 for item in items if item["kind"] == "reply"),
            "quotes": sum(1 for item in items if item["kind"] == "quote"),
            "likes": sum(likes_c.values()),
            "reposts": sum(reposts_c.values()),
        },
        "threads": threads,
        "interactions": interactions,
        "catch_up": catch_up,
        "ranked": ranked,
        "share_counts": share_counts,
        "has_good_neighbours": bool(good),
        "catch_hint": not good,
        "all_caught_up": (
            not catch_up
            and bool(good)
            and not any(name.startswith("latest_") for name in data.incomplete_pages)
            and getattr(data, "engagement_complete", True)
        ),
        "notes": (
            ["mention had no parent id"] if missing_parent else []
        ),
        "owner_replied_in": getattr(data, "owner_replied_in", set()),
        "reply_rows": reply_rows,
    }


def owner_zone(name):
    text = (name or "").strip()
    if not text:
        return timezone.utc
    try:
        return ZoneInfo(text)
    except Exception as exc:
        raise SystemExit(f"Unknown timezone: {name}") from exc


def suggest_good_neighbours(activity, neighbours, limit=5, top=10):
    """Up to five people from Flowers who are not already good neighbours.

    A score at or below zero is left out. The number is not shown.
    """
    ids, names = good_neighbour_ids(neighbours or [])
    ranked = activity.get("ranked") or {}
    picked = []
    for row in activity["interactions"][:top]:
        if ranked.get(row["id"], 0) <= 0:
            continue
        if is_good_neighbour(row["id"], row["username"], ids, names):
            continue
        picked.append({
            "id": row["id"],
            "username": row["username"],
            "name": row["name"],
            "label": suggestion_label(row),
            "avatar": avatar_url(row),
        })
        if len(picked) >= limit:
            break
    return picked


def user_markdown(person):
    star = " ⭐" if person.get("good") else ""
    mark = " 👤?" if person.get("stranger") else ""
    return f"**{person['name']}**{star} [@{person['username']}](https://x.com/{person['username']}){mark}"


def on_post_line(text):
    text = text or "your post"
    if not text.endswith("…"):
        text += "…"
    return f"↳ on your post: “{text}”"


CHAT_SHOW = 5
THANK_YOU_NOTE = "Save the picture and attach it in X before posting."


def elapsed_phrase(since, now):
    """Compact elapsed time. Uses the clock difference, not a calendar date."""
    seconds = max(0, (now - since).total_seconds())
    minutes = int(round(seconds / 60))
    if minutes < 60:
        minutes = max(minutes, 1 if seconds else 0)
        if minutes == 1:
            return "1 min ago"
        return f"{minutes} min ago"
    hours, mins = divmod(minutes, 60)
    if hours < 48:
        hr = "1 hr" if hours == 1 else f"{hours} hr"
        if mins == 0:
            return f"{hr} ago"
        mn = "1 min" if mins == 1 else f"{mins} min"
        return f"{hr} {mn} ago"
    days, rem_h = divmod(hours, 24)
    if rem_h == 0:
        return "1 day ago" if days == 1 else f"{days} days ago"
    hr = "1 hr" if rem_h == 1 else f"{rem_h} hr"
    day = "1 day" if days == 1 else f"{days} days"
    return f"{day} {hr} ago"


def period_line(window, since, now, label):
    if window == "fresh":
        return f"Since your last report · {elapsed_phrase(since, now)}"
    if window == "day":
        return "Last 24 hours"
    if window == "week":
        return "Last 7 days"
    if window == "first":
        return TOUR_TITLE
    if window == "custom":
        return label or "Custom period"
    return label or "This report"


def count_line(totals):
    return (
        f"💬 {totals.get('replies') or 0} · "
        f"🔁💬 {totals.get('quotes') or 0} · "
        f"❤️ {totals.get('likes') or 0} · "
        f"🔁 {totals.get('reposts') or 0}"
    )


def avatar_url(person):
    """Profile image from saved user data. Not rendered in the chat text."""
    user = person.get("user") or {}
    url = user.get("profile_image_url") or person.get("profile_image_url") or ""
    return url or None


def suggestion_label(row):
    name = row.get("name") or row.get("username") or ""
    label = f"{name} (@{row['username']})"
    if row.get("good"):
        return f"⭐ {label}"
    return label


def person_marks(person):
    bits = []
    if person.get("good"):
        bits.append("⭐")
    if person.get("stranger"):
        bits.append("👤?")
    return (" " + " ".join(bits)) if bits else ""


def hard_break(line):
    """Two trailing spaces: a Markdown hard line break, not a soft wrap."""
    return line.rstrip() + "  "


def flower_lines(row):
    counts = []
    if row.get("replies"):
        counts.append(counted(row["replies"], "reply", "replies"))
    if row.get("likes"):
        counts.append(counted(row["likes"], "like", "likes"))
    if row.get("reposts"):
        counts.append(counted(row["reposts"], "repost", "reposts"))
    if not counts:
        counts.append("showed up")
    name = f"**[{row['name']}](https://x.com/{row['username']})**{person_marks(row)}"
    return [hard_break(name), " · ".join(counts), ""]


def flower_record(row):
    return {
        "name": row["name"],
        "username": row["username"],
        "good": bool(row.get("good")),
        "stranger": bool(row.get("stranger")),
        "replies": row.get("replies") or 0,
        "likes": row.get("likes") or 0,
        "reposts": row.get("reposts") or 0,
        "avatar": avatar_url(row),
    }


def catch_lines(person, now=None):
    """One What's new block.

    `now` is the report window end passed as `--now`. Ages use utc_now()
    so a stale window cannot show a week-old post as "8h ago". ago() itself
    is unchanged.
    """
    del now
    latest = person.get("latest") or {}
    text = linked_quote(latest.get("text"), person.get("latest_url") or "")
    when = ""
    if latest.get("created_at"):
        when = ago(ts(latest["created_at"]), utc_now())
    tail = f" · {when}" if when else ""
    return [
        hard_break(f"**{person['name']}**{person_marks(person)}"),
        f"{text}{tail}",
        "",
    ]


def catch_record(person):
    latest = person.get("latest") or {}
    return {
        "name": person["name"],
        "username": person["username"],
        "good": bool(person.get("good")),
        "stranger": bool(person.get("stranger")),
        "text": collapsed(full_text(latest)) or latest.get("text") or "Post",
        "url": person.get("latest_url") or "",
        "created_at": iso_utc(latest.get("created_at")),
        "avatar": avatar_url(person),
    }


def thread_key(item):
    """Conversation for the waiting rule.

    Items with no conversation id and no parent id are one thread. That is
    how a flat per-person list decides from the latest message.
    """
    conv = item.get("conversation_id")
    if conv:
        return conv
    on_id = item.get("on_id")
    if on_id:
        return on_id
    return ""


def greeting_rows(threads, waiting_rule=None, owner_replied_in=None):
    """Waiting rows for first-level replies and quotes.

    The caller has already dropped nested replies. Default
    (`waiting_rule.per_person`): one row per person, waiting only if their
    latest message in that thread has no owner reply. Pass a set of
    `(conversation_id, user_id)` as the second argument to emit one row per
    person per conversation.
    """
    per_conversation = False
    if isinstance(waiting_rule, (set, frozenset)):
        owner_replied_in, waiting_rule = waiting_rule, None
        per_conversation = True
    rule = waiting_rule_from(waiting_rule)
    owner_replied_in = owner_replied_in or set()
    unanswered, answered = [], []

    def when_of(item):
        created = item.get("created_at")
        return ts(created) if created else datetime.min.replace(tzinfo=timezone.utc)

    def make_row(thread, item, replied=None):
        created = item.get("created_at")
        if replied is None:
            replied = bool(item.get("replied"))
        return {
            "name": thread["name"],
            "username": thread["username"],
            "good": bool(thread.get("good")),
            "stranger": bool(thread.get("stranger")),
            "kind": item.get("kind") or "reply",
            "text": item.get("text") or "Post",
            "url": item.get("url") or "",
            "on_text": item.get("on_text") or "",
            "created_at": iso_utc(created),
            "replied": replied,
            "avatar": avatar_url(thread),
            "_when": when_of(item),
        }

    for thread in threads:
        items = list(thread.get("items") or [])
        if not items:
            continue
        uid = str(thread.get("id") or "")
        if not rule["per_person"] and not per_conversation:
            for item in items:
                conv = str(thread_key(item) or "")
                replied = (conv, uid) in owner_replied_in or bool(item.get("replied"))
                row = make_row(thread, item, replied)
                (answered if row["replied"] else unanswered).append(row)
            continue
        groups = defaultdict(list)
        for item in items:
            groups[thread_key(item)].append(item)
        waiting, done = [], []
        for conv_key, group in groups.items():
            group.sort(key=when_of, reverse=True)
            conv = str(conv_key or "")
            owner_hit = (conv, uid) in owner_replied_in
            if rule["latest_unreplied"]:
                latest = group[0]
                replied = owner_hit or bool(latest.get("replied"))
                (done if replied else waiting).append((latest, replied))
            else:
                open_items = [
                    item for item in group
                    if not (owner_hit or item.get("replied"))
                ]
                if open_items:
                    waiting.append((open_items[0], False))
                else:
                    done.append((group[0], True))
        if per_conversation:
            for item, replied in waiting:
                unanswered.append(make_row(thread, item, replied))
            for item, replied in done:
                answered.append(make_row(thread, item, replied))
            continue
        if waiting:
            waiting.sort(key=lambda pair: when_of(pair[0]), reverse=True)
            item, replied = waiting[0]
            unanswered.append(make_row(thread, item, replied))
        elif done:
            done.sort(key=lambda pair: when_of(pair[0]), reverse=True)
            item, replied = done[0]
            answered.append(make_row(thread, item, replied))
    unanswered.sort(key=lambda row: row["_when"], reverse=True)
    answered.sort(key=lambda row: row["_when"], reverse=True)
    return unanswered, answered


def greeting_status(row):
    return "Replied" if row.get("replied") else "Not replied yet"


def greeting_lines(row, now=None):
    # `now` is the report window end. Reply ages use the actual UTC clock so a
    # stale --now cannot show a week-old post as minutes ago. What's new does
    # the same from catch_lines.
    del now
    when = ""
    if row.get("created_at"):
        when = ago(ts(row["created_at"]), utc_now())
    kind = "Quote" if row.get("kind") == "quote" else "Reply"
    name = f"**[{row['name']}](https://x.com/{row['username']})**{person_marks(row)}"
    url = (row.get("url") or "").strip()
    preview = linked_quote(row.get("text"), url)
    if when:
        preview += f" · {when}"
    lines = [hard_break(f"{name} · {kind} · {greeting_status(row)}"), preview]
    if row.get("on_text"):
        lines[-1] = hard_break(lines[-1])
        shown = quote_for_layout(row["on_text"])
        if shown is None:
            lines.append("on your post")
        else:
            lines.append(f"on “{shown}”")
    lines.append("")
    return lines


def public_greeting(row, now):
    data = {key: value for key, value in row.items() if key != "_when"}
    data["status"] = greeting_status(row)
    data["markdown"] = "\n".join(greeting_lines(row, now)).strip()
    return data


def unfollow_zone(name):
    text = (name or "").strip() or "Australia/Adelaide"
    return owner_zone(text)


def snapshot_local_date(day_str, zone):
    day = date.fromisoformat(day_str)
    return datetime(day.year, day.month, day.day, 12, tzinfo=zone).date()


def unfollow_lines(snapshot_dir, zone_name, since, now):
    """Who left between follower snapshots, grouped by the later file's local date."""
    if not snapshot_dir:
        return None
    zone = unfollow_zone(zone_name)
    import followers_welcome as fw
    snaps = sorted(fw.snapshots(snapshot_dir), key=lambda pair: pair[0])
    start = since.astimezone(zone).date()
    end = now.astimezone(zone).date()
    grouped = {}
    for (_day, users), (nxt_day, nxt) in zip(snaps, snaps[1:]):
        local = snapshot_local_date(nxt_day, zone)
        if local < start or local > end:
            continue
        names = []
        for uid in fw.ids_gone(users, nxt):
            handle = str((users.get(uid) or {}).get("username") or "").lstrip("@")
            if handle:
                names.append(handle)
        if names:
            grouped.setdefault(local, []).extend(names)
    label = getattr(zone, "key", None) or "Australia/Adelaide"
    lines = [f"### Unfollows ({label})", ""]
    if not grouped:
        lines.append("No unfollows in this stretch.")
        return lines
    for day in sorted(grouped):
        shown = ", ".join(f"@{name}" for name in sorted(set(grouped[day]), key=str.lower))
        lines.append(f"{day.day} {day.strftime('%b')}: {shown}")
    return lines


def write_chat_report(activity, path, handle, since, now, label, top=10, items_per_user=3,
                      show=CHAT_SHOW, window="day", waiting_rule=None, snapshot_line=None,
                      counts_lines=None, gone_lines=None, fetch_notes=None, intro=None):
    totals = activity["totals"]
    people = activity["threads"] + activity["interactions"] + activity["catch_up"]
    legend = []
    if any(person["stranger"] for person in people):
        legend.append("👤? = you don't follow them yet")
    if activity.get("has_good_neighbours"):
        legend.append("⭐ = good neighbour")
    counts = count_line(totals)
    lines = [hard_break(period_line(window, since, now, label))]
    lines.append(hard_break(counts) if legend else counts)
    if legend:
        lines.append(" · ".join(legend))
    if snapshot_line:
        lines.append(snapshot_line)
    for note in fetch_notes or []:
        lines.append(note)
    lines.append("")
    tour = window == "first"
    if intro:
        for row in intro.splitlines():
            if row.strip():
                lines.append(row)
        lines.append("")

    def open_section(title, explainer):
        lines.append(f"### {title}")
        lines.append("")
        if explainer:
            lines.append(explainer)
            lines.append("")

    flowers = activity["interactions"]
    if not flowers:
        if tour:
            open_section("💐 Flowers", TOUR_FLOWERS)
            lines.append("No replies, likes, or reposts in this stretch.")
            lines.append("")
        else:
            lines.append("No replies, likes, or reposts in this stretch.")
    else:
        open_section("💐 Flowers", TOUR_FLOWERS if tour else None)
        for row in flowers[:show]:
            lines.extend(flower_lines(row))
        extra = len(flowers) - show
        if extra > 0:
            lines.append(f"+{extra} more in Flowers. Ask to see them.")
            lines.append("")
    catch = activity["catch_up"]
    if not catch:
        if activity.get("all_caught_up"):
            sentence = "You're all caught up with your good neighbours 🎉"
        elif activity.get("catch_hint"):
            sentence = "No one to catch up with in this stretch."
        else:
            sentence = "No recent original posts from your good neighbours."
        if tour:
            open_section("🏡 What's new", TOUR_WHATS_NEW)
            lines.append(sentence)
            lines.append("")
        else:
            lines.append(sentence)
            if activity.get("catch_hint") and not activity.get("all_caught_up"):
                lines.append("Add people to your good neighbours list to keep up with them here.")
    else:
        open_section("🏡 What's new", TOUR_WHATS_NEW if tour else None)
        if activity.get("catch_hint") and not tour:
            lines.append("Add people to your good neighbours list to keep up with them here.")
            lines.append("")
        for person in catch[:show]:
            lines.extend(catch_lines(person))
        extra = len(catch) - show
        if extra > 0:
            lines.append(f"+{extra} more in What's new. Ask to see them.")
            lines.append("")
    unanswered, answered = greeting_rows(
        activity["threads"], waiting_rule,
        owner_replied_in=activity.get("owner_replied_in"))
    if not unanswered and not answered:
        if tour:
            open_section("👋 Replies", TOUR_REPLIES)
            lines.append("No replies or quote posts in this stretch.")
            lines.append("")
        else:
            lines.append("No replies or quote posts in this stretch.")
    else:
        open_section("👋 Replies", TOUR_REPLIES if tour else None)
        if not unanswered:
            lines.append("No replies waiting on you.")
            lines.append("")
        for row in unanswered[:show]:
            lines.extend(greeting_lines(row, now))
        extra = len(unanswered) - show
        if extra > 0:
            lines.append(f"+{extra} more replies. Ask to see them.")
            lines.append("")
        if answered:
            lines.append(f"{len(answered)} already answered. Ask to see them.")
            lines.append("")
    if counts_lines:
        if lines and lines[-1] != "":
            lines.append("")
        lines.extend(counts_lines)
    if gone_lines:
        if lines and lines[-1] != "":
            lines.append("")
        lines.extend(gone_lines)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines).rstrip() + "\n")
    return {
        "flowers": [flower_record(row) for row in flowers[show:]],
        "catch_up": [catch_record(person) for person in catch[show:]],
        "greetings_unanswered": [public_greeting(row, now) for row in unanswered[show:]],
        "greetings_answered": [public_greeting(row, now) for row in answered],
    }


def _reply_reason_tail(text):
    preview = quote_for_layout(text)
    if not preview:
        return ""
    return f": {preview}"


def load_open_status(path):
    previous = {}
    if not path or not os.path.isfile(path):
        return previous
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                kind = (row.get("kind") or "").strip()
                handle = (row.get("handle") or "").strip().lstrip("@")
                status = (row.get("status") or "").strip().lower()
                if kind and handle and status in OPEN_ITEM_KEEP:
                    previous[(kind, handle.lower())] = status
    except (OSError, csv.Error, UnicodeDecodeError):
        return previous
    return previous


def open_item_rows(data, activity, thanks, handle, waiting_rule=None, skip_post_ids=None):
    rows = []
    seen = set()

    def add(kind, who, reason, link):
        who = (who or "").lstrip("@")
        if not who:
            return
        key = (kind, who.lower())
        if key in seen:
            return
        seen.add(key)
        rows.append({
            "kind": kind,
            "handle": who,
            "reason": reason,
            "link": link or "",
            "status": "open",
        })

    for row in activity.get("interactions") or []:
        uid = row.get("id")
        if uid in data.followers and uid not in data.following:
            add(
                "follow_back",
                row.get("username"),
                "Follows you; you don't follow them",
                f"https://x.com/{row.get('username')}",
            )
    threads = activity.get("threads") or []
    skip = {str(pid) for pid in (skip_post_ids or ())}
    if skip:
        kept = []
        for thread in threads:
            items = [item for item in (thread.get("items") or []) if str(item.get("id")) not in skip]
            if items:
                kept.append({**thread, "items": items})
        threads = kept
    unanswered, _answered = greeting_rows(
        threads, waiting_rule,
        owner_replied_in=activity.get("owner_replied_in"))
    for row in unanswered:
        add(
            "first_reply",
            row.get("username"),
            "Waiting on a first reply" + _reply_reason_tail(row.get("text")),
            row.get("url") or f"https://x.com/{row.get('username')}",
        )
    for person in activity.get("catch_up") or []:
        latest = person.get("latest") or {}
        preview = quote_for_layout(latest.get("text")) if latest else ""
        if preview is None:
            preview = ""
        add(
            "catch_up",
            person.get("username"),
            "Latest original post to catch up on" + (f": {preview}" if preview else ""),
            person.get("latest_url") or "",
        )
    if thanks:
        add("thank_you", handle, "Post the thank-you", thanks.get("intent") or "")
    return rows


def write_open_items(path, rows, previous=None):
    previous = previous or {}
    out = []
    for row in rows:
        key = (row["kind"], row["handle"].lower())
        if key in previous:
            row = dict(row, status=previous[key])
        out.append(row)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(OPEN_ITEM_FIELDS))
        writer.writeheader()
        writer.writerows(out)
    return out


def write_thanks(path, thanks, preface=None, closing=None):
    parts = []
    if preface:
        parts.append(preface.rstrip() + "\n\n")
    if not thanks:
        parts.append("No neighbours to thank in this stretch.\n")
    else:
        parts.append(
            f"{thanks['text']}\n\n"
            f"[Post your thank-you]({thanks['intent']})\n\n"
            f"{thanks.get('note') or THANK_YOU_NOTE}\n"
        )
    if closing:
        parts.append("\n" + closing.rstrip() + "\n")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))


def wrap_text(draw, text, face, width):
    words = (text or "").split()
    if not words:
        return [""]
    lines, current = [], ""
    for word in words:
        trial = word if not current else current + " " + word
        if draw.textlength(trial, font=face) <= width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def render_report(activity, path, handle, since, now, label, top=10, thanks=None,
                  picture_path=None):
    from PIL import Image, ImageDraw
    width = 1100
    margin = 36
    inner = width - margin * 2
    ink = (17, 24, 39)
    muted = (100, 116, 139)
    line = (226, 232, 240)
    blue = (37, 99, 235)
    purple = (109, 40, 217)
    rose = (190, 18, 60)
    green = (4, 120, 87)
    orange = (194, 65, 12)
    ok = (21, 128, 61)
    title_font = font(34)
    sub_font = font(16, bold=False)
    section_font = font(22)
    name_font = font(18)
    body_font = font(15, bold=False)
    small_font = font(13, bold=False)
    stat_font = font(26)
    stat_label = font(13, bold=False)
    dummy = ImageDraw.Draw(Image.new("RGB", (1, 1)))

    blocks = []

    def add(height, painter):
        blocks.append((height, painter))

    def header(_draw, _img, y):
        _draw.text((margin, y), f"X Neighbours  ·  @{handle}", font=title_font, fill=ink)
        end = now.astimezone(timezone.utc)
        start = since.astimezone(timezone.utc)
        _draw.text((margin, y + 46),
                   f"{label}  ·  {start.strftime('%b %-d')} – {end.strftime('%b %-d')}",
                   font=sub_font, fill=muted)

    add(84, header)
    totals = activity["totals"]
    stats = [
        (str(totals["replies"]), "Replies", blue),
        (str(totals["quotes"]), "Quote posts", purple),
        (str(totals["likes"]), "Likes", rose),
        (str(totals["reposts"]), "Reposts", green),
    ]

    def stat_row(_draw, _img, y):
        gap = 14
        box_w = (inner - gap * 3) / 4
        for index, (value, caption, color) in enumerate(stats):
            x = margin + index * (box_w + gap)
            _draw.rounded_rectangle((x, y, x + box_w, y + 78), radius=14, fill=(255, 255, 255),
                                    outline=line, width=2)
            _draw.text((x + 16, y + 10), value, font=stat_font, fill=color)
            _draw.text((x + 16, y + 46), caption, font=stat_label, fill=muted)

    add(96, stat_row)

    def legend(_draw, _img, y):
        _draw.rounded_rectangle((margin, y, margin + 22, y + 22), radius=6, fill=(255, 247, 237),
                                outline=orange, width=2)
        _draw.text((margin + 6, y + 2), "?", font=small_font, fill=orange)
        caption = "you don't follow them yet"
        if activity.get("has_good_neighbours"):
            caption += "      ★ = good neighbour"
        _draw.text((margin + 30, y + 2), caption, font=body_font, fill=muted)

    add(40, legend)

    def draw_name(_draw, x, y, person, face):
        _draw.text((x, y), person["name"], font=face, fill=ink)
        used = dummy.textlength(person["name"], font=face)
        if person.get("good"):
            _draw.text((x + used + 6, y), "★", font=face, fill=(180, 83, 9))
            used += 6 + dummy.textlength("★", font=face)
        return x + used

    def section(title, color):
        def paint(_draw, _img, y, title=title, color=color):
            _draw.rounded_rectangle((margin, y, width - margin, y + 42), radius=10, fill=color)
            _draw.text((margin + 16, y + 8), title, font=section_font, fill=(255, 255, 255))
        add(56, paint)

    section("Flowers", rose)

    def table_head(_draw, _img, y):
        _draw.rectangle((margin, y, width - margin, y + 36), fill=(248, 250, 252))
        columns = [(margin + 16, "User"), (inner * 0.58 + margin, "Replies"),
                   (inner * 0.72 + margin, "Likes"), (inner * 0.86 + margin, "Reposts")]
        for x, caption in columns:
            _draw.text((x, y + 8), caption, font=small_font, fill=muted)

    add(36, table_head)
    table_rows = activity["interactions"][:top]
    if not table_rows:
        def empty_table(_draw, _img, y):
            _draw.text((margin + 16, y + 8), "No replies, likes, or reposts in this window.",
                       font=body_font, fill=muted)
        add(36, empty_table)
    for index, row in enumerate(table_rows):
        def paint_row(_draw, img, y, row=row, index=index):
            fill = (255, 255, 255) if index % 2 == 0 else (248, 250, 252)
            _draw.rectangle((margin, y, width - margin, y + 48), fill=fill)
            avatar = fetch_avatar(row["user"], os.path.join(os.path.dirname(path), ".avatar_cache"), 28)
            img.paste(avatar, (margin + 12, y + 10), avatar)
            draw_name(_draw, margin + 48, y + 6, row, name_font)
            handle_text = "@" + row["username"]
            _draw.text((margin + 48, y + 26), handle_text, font=small_font, fill=muted)
            if row["stranger"]:
                mark_x = margin + 48 + dummy.textlength(handle_text + " ", font=small_font)
                _draw.text((mark_x, y + 24), "?", font=small_font, fill=orange)
            _draw.text((inner * 0.58 + margin, y + 14), str(row["replies"]), font=body_font, fill=ink)
            _draw.text((inner * 0.72 + margin, y + 14), str(row["likes"]), font=body_font, fill=ink)
            _draw.text((inner * 0.86 + margin, y + 14), str(row["reposts"]), font=body_font, fill=ink)
        add(48, paint_row)

    section("What's new", green)

    def catch_intro(_draw, _img, y):
        if activity.get("has_good_neighbours"):
            text = "Latest original posts from your good neighbours"
        else:
            text = "Add people to your good neighbours list to keep up with them here."
        _draw.text((margin, y), text, font=body_font, fill=muted)

    add(28, catch_intro)
    if not activity["catch_up"]:
        def empty_catch(_draw, _img, y):
            if activity.get("all_caught_up"):
                text = "You're all caught up with your good neighbours."
            elif activity.get("has_good_neighbours"):
                text = "No recent original posts from your good neighbours."
            else:
                text = "No one to catch up with in this window."
            _draw.text((margin, y), text, font=body_font, fill=muted)
        add(28, empty_catch)
    for person in activity["catch_up"]:
        latest = person["latest"]
        shown = quote_for_layout(latest.get("text")) if latest else ""
        text = READ_THE_POST if shown is None else (shown or "No latest post saved.")
        lines = wrap_text(dummy, text, body_font, inner - 70)
        block_h = 36 + 22 * len(lines) + 8

        def paint_catch(_draw, img, y, person=person, lines=lines, latest=latest):
            avatar = fetch_avatar(person["user"], os.path.join(os.path.dirname(path), ".avatar_cache"), 36)
            img.paste(avatar, (margin, y), avatar)
            handle_x = draw_name(_draw, margin + 48, y, person, name_font) + 8
            _draw.text((handle_x, y + 2), "@" + person["username"], font=body_font, fill=muted)
            if person["stranger"]:
                mark_x = handle_x + dummy.textlength("@" + person["username"] + " ", font=body_font)
                _draw.text((mark_x, y + 2), "?", font=small_font, fill=orange)
            text_y = y + 28
            for row in lines:
                _draw.text((margin + 48, text_y), row, font=body_font, fill=ink)
                text_y += 22
            if latest and latest.get("created_at"):
                when = ago(ts(latest["created_at"]), utc_now())
                _draw.text((margin + 48, text_y), when + "   ·   Read post", font=small_font, fill=blue)
        add(block_h + 18, paint_catch)

    section("Replies", blue)
    if not activity["threads"]:
        def empty_threads(_draw, _img, y):
            _draw.text((margin, y), "No replies or quote posts in this window.", font=body_font, fill=muted)
        add(32, empty_threads)
    for thread in activity["threads"]:
        def paint_user(_draw, img, y, thread=thread):
            avatar = fetch_avatar(thread["user"], os.path.join(os.path.dirname(path), ".avatar_cache"), 42)
            img.paste(avatar, (margin, y), avatar)
            handle_x = draw_name(_draw, margin + 54, y, thread, name_font) + 8
            _draw.text((handle_x, y + 2), "@" + thread["username"], font=body_font, fill=muted)
            if thread["stranger"]:
                mark_x = handle_x + dummy.textlength("@" + thread["username"] + "   ", font=body_font)
                _draw.rounded_rectangle((mark_x, y + 2, mark_x + 28, y + 22), radius=6,
                                        fill=(255, 247, 237), outline=orange, width=1)
                _draw.text((mark_x + 8, y + 2), "?", font=small_font, fill=orange)
        add(52, paint_user)
        for item in thread["items"]:
            kind = "Reply" if item["kind"] == "reply" else "Quote"
            kind_color = blue if item["kind"] == "reply" else purple
            state = "Replied" if item["replied"] else "Not replied yet"
            state_color = ok if item["replied"] else orange
            shown = quote_for_layout(item["text"])
            body = READ_THE_POST if shown is None else shown
            on_shown = quote_for_layout(item["on_text"])
            on_body = "on your post" if on_shown is None else "on your post: “" + on_shown + "”"
            body_lines = wrap_text(dummy, body, body_font, inner - 150)
            on_lines = wrap_text(dummy, on_body, small_font, inner - 80)
            block_h = 36 + 22 * len(body_lines) + 20 * len(on_lines) + 36

            def paint_item(_draw, _img, y, item=item, kind=kind, kind_color=kind_color,
                           state=state, state_color=state_color, body_lines=body_lines, on_lines=on_lines):
                _draw.rounded_rectangle((margin + 54, y, width - margin, y + block_h - 8),
                                        radius=10, fill=(255, 255, 255), outline=line, width=1)
                _draw.rounded_rectangle((margin + 66, y + 10, margin + 66 + dummy.textlength(kind, font=small_font) + 16, y + 30),
                                        radius=6, fill=kind_color)
                _draw.text((margin + 74, y + 11), kind, font=small_font, fill=(255, 255, 255))
                text_y = y + 36
                for row in body_lines:
                    _draw.text((margin + 66, text_y), row, font=body_font, fill=ink)
                    text_y += 22
                for row in on_lines:
                    _draw.text((margin + 78, text_y), row, font=small_font, fill=muted)
                    text_y += 20
                meta = f"{ago(item['created_at'], utc_now())}   ·   {state}"
                _draw.text((margin + 66, text_y), meta, font=small_font, fill=state_color)
            add(block_h, paint_item)

    section("Thank your neighbours on X", (180, 83, 9))
    thank_text = (thanks or {}).get("text") or "Thank you to my X neighbours."
    thumb = None
    if picture_path and os.path.isfile(picture_path):
        with Image.open(picture_path) as src:
            thumb = src.convert("RGB")
            thumb.thumbnail((220, 220))
    text_width = inner - (thumb.width + 24 if thumb else 0)
    thank_lines = wrap_text(dummy, thank_text, body_font, text_width)
    thank_h = max(thumb.height + 16 if thumb else 0, 22 * len(thank_lines) + 36)

    def paint_thanks(_draw, img, y, thank_lines=thank_lines, thumb=thumb):
        text_x = margin
        if thumb is not None:
            img.paste(thumb, (margin, y))
            text_x = margin + thumb.width + 16
        text_y = y
        for row in thank_lines:
            _draw.text((text_x, text_y), row, font=body_font, fill=ink)
            text_y += 22
        _draw.text((text_x, text_y + 8), "Post your thank-you", font=small_font, fill=blue)

    add(thank_h, paint_thanks)

    height = 28 + sum(block[0] for block in blocks) + 24
    image = Image.new("RGB", (width, height), (241, 245, 249))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((18, 18, width - 18, height - 18), radius=18, fill=(255, 255, 255))
    y = 32
    for block_h, painter in blocks:
        painter(draw, image, y)
        y += block_h
    image.save(path, optimize=True)


WEEKLY_FEEDBACK = (
    "Anything you'd change about X Neighbours? "
    "Tell me and I'll turn it into a feedback link."
)


def thank_you_post(when, zone):
    """Thank-you text with the report date. It never names anyone."""
    local = when.astimezone(zone)
    day = local.strftime("%B %-d")
    text = (
        f"My X neighbours circle, {day}! Thank you all for being here "
        "and taking the time to reply to my posts. I really appreciate it!"
    )
    return text, "https://x.com/intent/post?text=" + urllib.parse.quote(text)


def extra_sections(data, since, now, handle, top, like_weight, reply_weight, per_post, per_day,
                   repost_weight=None, quote_weight=None, mutual_bonus=0,
                   new_follower_credit=0, negative_reply_weight=NEGATIVE_REPLY_WEIGHT,
                   tone_labels=None, owner_handle=""):
    lines = []
    if per_day:
        lines += ["### Per day", ""]
        for day, day_start, day_end in each_utc_day(since, now):
            activity = build_activity(
                data, day_start, day_end, top, like_weight, reply_weight, "both", now,
                mutual_bonus=mutual_bonus, new_follower_credit=new_follower_credit,
                repost_weight=repost_weight, quote_weight=quote_weight,
                negative_reply_weight=negative_reply_weight,
                tone_labels=tone_labels, owner_handle=owner_handle)
            totals = activity["totals"]
            lines.append(
                f"- **{day.isoformat()}** — {totals['replies']} replies, {totals['quotes']} quotes, "
                f"{totals['likes']} likes, {totals['reposts']} reposts"
            )
        lines.append("")
    if per_post:
        lines += ["### Per post", ""]
        posts = []
        for pid, post in data.posts.items():
            if data._in_window(post.get("created_at"), since, now):
                posts.append((ts(post["created_at"]), pid, post))
        posts.sort(reverse=True)
        if not posts:
            lines.append("No posts in this window.")
        for when, pid, post in posts:
            likes = 0
            if is_owner_original_post(post):
                likes = sum(1 for uid in data.likes.get(pid, []) if not hidden_user(data, uid))
            reposts = sum(1 for uid in data.reposts.get(pid, []) if not hidden_user(data, uid))
            like_label = f"{likes} likes"
            if is_owner_original_post(post) and like_count(post) is None and likes == 0:
                like_label = "unknown likes"
            repost_label = f"{reposts} reposts"
            if repost_count(post) is None and reposts == 0:
                repost_label = "unknown reposts"
            shown = quote_for_layout(full_text(post))
            text = READ_THE_POST if shown is None else (shown or "Post")
            lines.append(
                f"- {when.strftime('%Y-%m-%d %H:%M UTC')} — {text} — "
                f"{like_label}, {repost_label} — https://x.com/{handle}/status/{pid}"
            )
        lines.append("")
    return "\n".join(lines)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(
        description="Build a Period Report, and sometimes Neighbours Picture Day."
    )
    parser.add_argument("--version", action="version", version=xn_version.version())
    parser.add_argument("--config", default=os.path.join(here, "config.json"))
    parser.add_argument("--handle")
    parser.add_argument("--user-id", dest="user_id")
    parser.add_argument("--name",
                        help="display name from get_users_me; blank falls back to @handle")
    parser.add_argument("--data", default=os.path.join(here, "data"))
    parser.add_argument(
        "--snapshot-dir", dest="snapshot_dir",
        help="Echo daily snapshot folder (YYYY-MM-DD.json follower list or {followers}, following/YYYY-MM-DD.json, or following page files)")
    parser.add_argument(
        "--backfill-counts", action="store_true",
        help="add missing counts.csv rows from follower snapshots, then exit")
    parser.add_argument("--out", default=here)
    parser.add_argument("--now", help="UTC ISO time the data was fetched (default: now)")
    parser.add_argument("--like-weight", dest="like_weight", type=float)
    parser.add_argument("--reply-weight", dest="reply_weight", type=float)
    parser.add_argument("--repost-weight", dest="repost_weight", type=float)
    parser.add_argument("--quote-weight", dest="quote_weight", type=float)
    parser.add_argument("--exclude", help="comma-separated handles to drop; '' for none")
    parser.add_argument("--rings", type=int)
    parser.add_argument("--top", type=int)
    parser.add_argument("--theme", choices=sorted(THEMES))
    parser.add_argument("--windows", help="comma-separated: day,week")
    parser.add_argument("--report", choices=REPORTS,
                        help="likes, replies, or both (default both)")
    parser.add_argument("--per-post", dest="per_post", action=argparse.BooleanOptionalAction,
                        default=None, help="add a per-post breakdown")
    parser.add_argument("--per-day", dest="per_day", action=argparse.BooleanOptionalAction,
                        default=None, help="add a per-day breakdown to the markdown")
    parser.add_argument("--days", type=int, help="custom period length in days")
    parser.add_argument("--since", help="UTC ISO start for a fresh report since the last one")
    parser.add_argument("--state", help="path to state.json in the bot store")
    parser.add_argument("--timezone", help="IANA timezone for the thank-you date, such as Europe/Stockholm")
    parser.add_argument("--fresh-hours", dest="fresh_hours", type=float,
                        help="owner override for how many hours a report stays fresh")
    parser.add_argument("--first-run", action="store_true",
                        help="welcome tour: the latest original posts and quotes, no day window")
    parser.add_argument("--trial-plan", action="store_true",
                        help="print the welcome-tour reads for posts already saved in --data")
    parser.add_argument("--estimate-reads", type=int, default=None,
                        help="print the minute estimate for this many X reads")
    parser.add_argument("--trial-post-count", dest="trial_post_count", type=int, default=None,
                        help="how many original posts and quotes the welcome tour uses (default 5)")
    parser.add_argument("--picture-only", action="store_true",
                        help="draw Neighbours Picture Day from saved data and skip the Period Report")
    parser.add_argument("--read-budget", dest="read_budget", type=int, default=None,
                        help="cap for --trial-plan (default 15)")
    parser.add_argument("--report-card", action="store_true",
                        help="also write the report card PNG (off by default)")
    parser.add_argument("--picture", dest="picture", action=argparse.BooleanOptionalAction,
                        default=None, help="include Neighbours Picture Day (default: every Period Report)")
    parser.add_argument("--show-names", dest="show_names", action="store_true", default=None)
    parser.add_argument("--hide-names", dest="show_names", action="store_false")
    parser.add_argument("--no-image", action="store_true")
    parser.add_argument("--good-neighbours", dest="good_neighbours",
                        help="path to the personal good neighbours JSON; a missing file is an empty list")
    parser.add_argument("--good-neighbours-cap", dest="good_neighbours_cap", type=int,
                        help="optional good neighbours cap; 0 or omitted means uncapped")
    parser.add_argument("--tone-labels", dest="tone_labels",
                        help="optional CSV of post_id,tone for replies already labelled")
    args = parser.parse_args()
    if args.backfill_counts:
        folder = args.snapshot_dir
        if not folder or not os.path.isdir(folder):
            parser.error("--backfill-counts needs --snapshot-dir pointing at a snapshot folder")
        backfill_counts(folder)
        return
    cfg = dict(DEFAULTS)
    if os.path.exists(args.config):
        with open(args.config, encoding="utf-8") as fh:
            loaded = json.load(fh)
        if not isinstance(loaded, dict):
            parser.error(f"{args.config} must contain a JSON object")
        apply_loaded_config(cfg, loaded)
    for key in DEFAULTS:
        value = getattr(args, key, None)
        if value is not None:
            cfg[key] = as_list(value) if key in ("exclude", "windows") else value
    cfg["exclude"] = [item.lstrip("@") for item in as_list(cfg.get("exclude"))]
    cfg["windows"] = as_list(cfg.get("windows"))
    try:
        cfg["good_neighbours_cap"] = resolve_good_neighbours_cap(cfg.get("good_neighbours_cap"))
    except ValueError as exc:
        parser.error(str(exc))
    if args.estimate_reads is not None and not args.trial_plan:
        minutes = estimate_minutes(args.estimate_reads)
        print(json.dumps({
            "reads": int(args.estimate_reads),
            "estimate_minutes": minutes,
            "parallel_batch": PARALLEL_BATCH,
            "per_read_seconds": PER_READ_SECONDS,
            "per_minute_cap": READS_PER_MINUTE,
            "message": estimate_message(args.estimate_reads),
        }, ensure_ascii=False))
        return
    if args.trial_plan:
        if not os.path.isdir(args.data):
            parser.error(f"data folder not found: {args.data}")
        limit = int(cfg.get("trial_post_count") or TRIAL_POST_COUNT)
        budget = TRIAL_READ_BUDGET if args.read_budget is None else int(args.read_budget)
        if limit < 1:
            parser.error("trial_post_count must be at least 1")
        if budget < 1:
            parser.error("read budget must be at least 1")
        payload = trial_plan(
            load_saved_posts(args.data), limit=limit, budget=budget,
            name=cfg.get("name"), handle=cfg.get("handle"))
        print(json.dumps(payload, ensure_ascii=False))
        return
    if not cfg["handle"] or not cfg["user_id"]:
        parser.error("handle and user_id are required (config.json or --handle/--user-id)")
    cfg["handle"] = str(cfg["handle"]).lstrip("@")
    unknown = [name for name in cfg["windows"] if name not in WINDOWS]
    if unknown:
        parser.error("windows must be day, week, or both")
    rings = int(cfg["rings"])
    if not 1 <= rings <= 4:
        parser.error("rings must be from 1 to 4")
    cfg["rings"] = rings
    top = int(cfg["top"])
    if top < 1:
        parser.error("top must be at least 1")
    cfg["top"] = top
    if cfg["theme"] not in THEMES:
        parser.error("theme must be midnight, light, or sunset")
    cfg["show_names"] = as_bool(cfg["show_names"])
    cfg["per_post"] = as_bool(cfg.get("per_post"))
    cfg["per_day"] = as_bool(cfg.get("per_day"))
    if cfg.get("report") not in REPORTS:
        parser.error("report must be likes, replies, or both")
    needs_pillow = args.report_card or args.picture is not False or args.picture_only
    if needs_pillow and not args.no_image:
        try:
            import PIL  # noqa: F401
        except ImportError:
            sys.exit("Pillow is required to draw the picture. "
                     "Install it with: python3 -m pip install -r requirements.txt")
    if not os.path.isdir(args.data):
        parser.error(f"data folder not found: {args.data}")
    snapshot_dir = cfg.get("snapshot_dir") or None
    if snapshot_dir and not os.path.isdir(snapshot_dir):
        parser.error(f"snapshot folder not found: {snapshot_dir}")
    os.makedirs(args.out, exist_ok=True)
    weights = resolve_weights(cfg)
    like_weight = weights["like_weight"]
    reply_weight = weights["reply_weight"]
    repost_weight = weights["repost_weight"]
    quote_weight = weights["quote_weight"]
    mutual_bonus = weights["mutual_bonus"]
    new_follower_credit = weights["new_follower_credit"]
    thread_reply_factor = weights["thread_reply_factor"]
    author_engaged_bonus = weights["author_engaged_bonus"]
    negative_reply_weight = weights["negative_reply_weight"]
    tone_labels = load_reply_tones(cfg.get("tone_labels"))
    waiting_rule = waiting_rule_from(cfg.get("waiting_rule"))
    me_id = str(cfg["user_id"])
    now = ts(args.now) if args.now else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    data = Data(args.data, me_id, snapshot_dir=snapshot_dir)
    data.snapshot_folder = snapshot_dir
    data.exclude = {handle.lower() for handle in cfg["exclude"]}
    neighbours = load_good_neighbours(
        cfg.get("good_neighbours"), cap=cfg.get("good_neighbours_cap"))
    me = {"id": me_id, "username": cfg["handle"]}
    stored = data.users.get(me_id, {})
    me.update({k: v for k, v in stored.items() if v not in (None, "")})
    output = {}
    mode = cfg["report"]
    trial_ids = None
    if args.since:
        since_at = ts(args.since)
        if since_at.tzinfo is None:
            since_at = since_at.replace(tzinfo=timezone.utc)
        if since_at >= now:
            parser.error("--since must be earlier than --now")
        windows = [("fresh", since_at, "Since your last report")]
    elif args.first_run:
        limit = int(cfg.get("trial_post_count") or TRIAL_POST_COUNT)
        if limit < 1:
            parser.error("trial_post_count must be at least 1")
        chosen = select_trial_posts(data.posts.values(), limit)
        trial_ids = [str(post["id"]) for post in chosen]
        if chosen:
            span_start = min(ts(post["created_at"]) for post in chosen)
        else:
            span_start = now - timedelta(minutes=1)
        windows = [("first", span_start, TOUR_TITLE)]
        if args.picture is None:
            args.picture = True
    elif args.days:
        if args.days < 1:
            parser.error("days must be at least 1")
        custom_label = "Last 24 hours" if args.days == 1 else f"Last {args.days} days"
        windows = [("custom", args.days, custom_label)]
    else:
        windows = [
            (key, days, label) for key, (label, days, _subtitle) in (
                (name, WINDOWS[name]) for name in cfg["windows"]
            )
        ]
    zone = owner_zone(cfg.get("timezone"))
    data.score_zone = zone
    import report_page
    if args.picture_only:
        if args.no_image:
            parser.error("--picture-only draws the picture; do not pass --no-image")
        span_days = int(args.days or 7)
        if span_days < 1:
            parser.error("days must be at least 1")
        since = now - timedelta(days=span_days)
        activity = build_activity(
            data, since, now, cfg["top"], like_weight, reply_weight, mode, now,
            good_neighbours=neighbours,
            mutual_bonus=mutual_bonus, new_follower_credit=new_follower_credit,
            repost_weight=repost_weight, quote_weight=quote_weight,
            thread_reply_factor=thread_reply_factor,
            author_engaged_bonus=author_engaged_bonus,
            negative_reply_weight=negative_reply_weight,
            tone_labels=tone_labels, owner_handle=cfg["handle"])
        picture_path = os.path.join(args.out, "x_neighbours_picture.png")
        if span_days == 7:
            subtitle = SUBTITLES[mode].get("week", "Top neighbours of the last 7 days")
        elif span_days == 1:
            subtitle = SUBTITLES[mode].get("day", "Top neighbours of the last 24 hours")
        else:
            subtitle = f"Top neighbours of the last {span_days} days"
        draw_circle(
            data, me, activity["ranked"], picture_path,
            rings=cfg["rings"], show_names=cfg["show_names"],
            subtitle=subtitle, theme=cfg["theme"])
        text, intent = thank_you_post(now, zone)
        print(json.dumps({
            "picture": picture_path,
            "picture_asset": "asset:" + os.path.basename(picture_path),
            "picture_alt": report_page.PICTURE_ALT,
            "headline": NEIGHBOURS_PICTURE_DAY,
            "days": span_days,
            "thank_you": {
                "text": text,
                "intent": intent,
                "link_label": "Post your thank-you",
                "note": THANK_YOU_NOTE,
            },
            "messages": [{
                "part": "picture",
                "text": NEIGHBOURS_PICTURE_DAY,
                "images": [picture_path],
            }],
        }, ensure_ascii=False))
        return
    for key, span, label in windows:
        since = span if isinstance(span, datetime) else now - timedelta(days=span)
        activity = build_activity(
            data, since, now, cfg["top"], like_weight, reply_weight, mode, now,
            good_neighbours=neighbours,
            mutual_bonus=mutual_bonus, new_follower_credit=new_follower_credit,
            repost_weight=repost_weight, quote_weight=quote_weight,
            thread_reply_factor=thread_reply_factor,
            author_engaged_bonus=author_engaged_bonus,
            negative_reply_weight=negative_reply_weight,
            tone_labels=tone_labels, owner_handle=cfg["handle"],
            only_posts=trial_ids if key == "first" else None)
        md_path = os.path.join(args.out, f"report_{key}.md")
        png_path = os.path.join(args.out, f"report_{key}.png")
        text, intent = thank_you_post(now, zone)
        thanks = {
            "text": text,
            "intent": intent,
            "link_label": "Post your thank-you",
            "note": THANK_YOU_NOTE,
        }
        draw_picture = args.picture is not False and not args.no_image
        picture_path = None
        if draw_picture:
            picture_path = os.path.join(args.out, f"x_neighbours_{key}.png")
            draw_circle(
                data, me, activity["ranked"], picture_path,
                rings=cfg["rings"], show_names=cfg["show_names"],
                subtitle=SUBTITLES["both"].get(key, f"Top neighbours, {label.lower()}"),
                theme=cfg["theme"])
        thanks_path = os.path.join(args.out, f"report_{key}_thanks.md")
        more_path = os.path.join(args.out, f"report_{key}_more.json")
        snapshot_line = None
        counts_lines = None
        if data.snapshot_date:
            snapshot_line = snapshot_age_line(
                data.snapshot_date, now,
                following_missing=data.snapshot_following_missing)
        gone_lines = None
        if snapshot_dir:
            counts_lines = counts_section_lines(
                load_counts_csv(os.path.join(snapshot_dir, "counts.csv")))
            gone_lines = unfollow_lines(snapshot_dir, cfg.get("timezone"), since, now)
        fetch_notes = saved_read_notes(
            data, since, now,
            scored_ids=[person["id"] for person in activity.get("catch_up") or []])
        reply_rows = activity.get("reply_rows") or []
        missing_labels = unlabelled_reply_ids(reply_rows, tone_labels)
        label_note = unlabelled_note(len(missing_labels))
        if label_note:
            fetch_notes.append(label_note)
        fetch_notes.extend(activity.get("notes") or [])
        intro = (
            trial_intro(len(trial_ids or []), name=cfg.get("name"), handle=cfg.get("handle"))
            if key == "first" else None)
        more = write_chat_report(
            activity, md_path, cfg["handle"], since, now, label,
            top=cfg["top"], items_per_user=int(cfg.get("items_per_user") or 3),
            window=key, waiting_rule=waiting_rule, snapshot_line=snapshot_line,
            counts_lines=counts_lines, gone_lines=gone_lines, fetch_notes=fetch_notes,
            intro=intro)
        with open(more_path, "w", encoding="utf-8") as fh:
            json.dump(more, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        write_thanks(
            thanks_path, thanks,
            preface=TOUR_THANKS if key == "first" else None,
            closing=tour_next_markdown() if key == "first" else None)
        open_path = os.path.join(args.out, "open_items.csv")
        write_open_items(
            open_path,
            open_item_rows(
                data, activity, thanks, cfg["handle"], waiting_rule,
                skip_post_ids=[
                    row["post_id"] for row in reply_rows
                    if tone_labels.get(row["post_id"]) == "negative"
                ],
            ),
            load_open_status(open_path),
        )
        reply_path = os.path.join(args.out, "reply_texts.csv")
        write_reply_texts(reply_path, reply_rows)
        if key == "week":
            with open(thanks_path, "a", encoding="utf-8") as fh:
                fh.write("\n" + WEEKLY_FEEDBACK + "\n")
        extra = ""
        if cfg["per_post"] or cfg["per_day"]:
            extra = extra_sections(
                data, since, now, cfg["handle"], cfg["top"], like_weight, reply_weight,
                cfg["per_post"], cfg["per_day"],
                repost_weight=repost_weight, quote_weight=quote_weight,
                mutual_bonus=mutual_bonus,
                new_follower_credit=new_follower_credit,
                negative_reply_weight=negative_reply_weight,
                tone_labels=tone_labels, owner_handle=cfg["handle"])
            with open(md_path, "a", encoding="utf-8") as fh:
                fh.write("\n" + extra + "\n")
        page = report_page.build_page_model(
            activity, since, now, label, window=key, intro=intro, thanks=thanks)
        if extra.strip():
            page["blocks"] = report_page.insert_before_thanks(
                page["blocks"], report_page.blocks_from_extra_markdown(extra))
        if picture_path:
            page = report_page.apply_overrides(
                page, picture_asset_name="asset:" + os.path.basename(picture_path))
        if key == "first":
            page["headline"] = tour_delivery_line(len(trial_ids or []))
        canvas_path = os.path.join(args.out, f"report_{key}.canvas.tsx")
        model_path = os.path.join(args.out, f"report_{key}_page.json")
        report_page.write_page(page, canvas_path, model_path)
        if args.report_card and not args.no_image:
            render_report(
                activity, png_path, cfg["handle"], since, now, label,
                top=cfg["top"], thanks=thanks, picture_path=picture_path)
        output[key] = {
            "replies": activity["totals"]["replies"],
            "quotes": activity["totals"]["quotes"],
            "likes": activity["totals"]["likes"],
            "reposts": activity["totals"]["reposts"],
            "catch_up": ["@" + person["username"] for person in activity["catch_up"]],
            "since": since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "until": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "report_md": md_path,
            "thanks_md": thanks_path,
            "more_json": more_path,
            "open_items": open_path,
            "reply_texts": reply_path,
            "more_counts": {name: len(rows) for name, rows in more.items()},
            "thank_you": thanks,
            "notes": fetch_notes,
            "unlabelled_replies": missing_labels,
            "page_title": page["title"],
            "headline": page["headline"],
            "page_canvas": canvas_path,
            "page_model": model_path,
            "messages": [
                {
                    "part": "page",
                    "text": page["headline"],
                    "page_title": page["title"],
                    "page_canvas": canvas_path,
                    "images": [],
                },
            ],
            "fallback_messages": [
                {"part": "sections_1_to_3", "text_file": md_path, "images": []},
                {
                    "part": "section_4",
                    "text_file": thanks_path,
                    "text": thanks["text"],
                    "link_label": "Post your thank-you",
                    "intent": thanks["intent"],
                    "images": [picture_path] if picture_path else [],
                },
            ],
        }
        if key == "first":
            output[key]["trial"] = {
                "posts": trial_ids or [],
                "post_count": len(trial_ids or []),
                "trial_post_count": int(cfg.get("trial_post_count") or TRIAL_POST_COUNT),
                "read_budget": TRIAL_READ_BUDGET,
            }
            output[key]["intro"] = intro
            output[key]["community_offer"] = False
            output[key]["share_offer"] = False
            output[key]["next_steps"] = {
                "prompt": "Want this as a daily report, a weekly report, or only when you ask?",
                "options": ["Daily report", "Weekly report", "Only when I ask"],
            }
        if cfg.get("state"):
            import report_state
            report_state.record(
                cfg["state"], at=now, since=since, until=now,
                replies=activity["totals"]["replies"],
                quotes=activity["totals"]["quotes"],
                likes=activity["totals"]["likes"],
                reposts=activity["totals"]["reposts"],
                override=cfg.get("fresh_hours"))
        if key == "week":
            output[key]["feedback_line"] = WEEKLY_FEEDBACK
            output[key]["picture_nudge"] = PICTURE_NUDGE
        elif key != "first":
            suggestions = suggest_good_neighbours(
                activity, neighbours, top=cfg["top"])
            if suggestions:
                output[key]["suggest_good_neighbours"] = suggestions
                output[key]["add_question"] = {
                    "label": "⭐ Add",
                    "prompt": "Add to good neighbours?",
                    "options": [person["label"] for person in suggestions],
                    "free_text": "Or name anyone else",
                }
        if args.report_card and not args.no_image:
            output[key]["report_png"] = png_path
        if picture_path:
            output[key]["picture"] = picture_path
            output[key]["picture_asset"] = "asset:" + os.path.basename(picture_path)
            output[key]["picture_alt"] = report_page.PICTURE_ALT
        if data.snapshot_date:
            output[key]["snapshot_date"] = data.snapshot_date
            output[key]["follower_snapshot_age_days"] = snapshot_age_days(
                data.snapshot_date, now)
            if data.snapshot_following_missing:
                output[key]["following_snapshot_missing"] = True
        if key != "first" and neighbours:
            import good_neighbours_page
            gn_canvas = os.path.join(args.out, "good_neighbours.canvas.tsx")
            gn_model_path = os.path.join(args.out, "good_neighbours_page.json")
            gn = good_neighbours_page.build_model(
                neighbours, activity["catch_up"],
                caught_up=activity["all_caught_up"])
            good_neighbours_page.write_page(gn, gn_canvas, gn_model_path)
            output[key]["good_neighbours_page"] = good_neighbours_page.page_output(
                gn, gn_canvas, gn_model_path)
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
