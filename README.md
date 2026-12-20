# X Neighbours

<img src="assets/brand/logo.gif" alt="X Neighbours logo: a spinning smiling house with an amber X sign" width="128" height="128">

[![Tests](https://github.com/RonySpark/x-neighbours/actions/workflows/tests.yml/badge.svg)](https://github.com/RonySpark/x-neighbours/actions/workflows/tests.yml)

**Get the bot:** [X Neighbours on Grok Bot](https://x.ai/bot/4EusZ7MbVcCzNeYUmPi1p)

X Neighbours helps a creator catch up with the people who replied, quoted, liked, and reposted. A bot does the reading on X. The script only reads the saved JSON. It does not follow, like, post, or send messages.

It does four things:

1. **Period Report.** A Page for any window (daily, weekly, monthly, or a custom period), with top neighbours, unanswered replies, and new faces. The chat gets a one-line headline and the Page link. A report-card PNG is optional (`--report-card`). The welcome tour is a short Period Report; its Page title stays `Welcome tour`.
2. **Good Neighbours Newsletter.** A separate Page titled Good Neighbours Newsletter. It shows the latest post to catch up with for each person on the list, then the full list with profile links. The bot sends it with a Period Report when the list is not empty, and when you ask. Adding someone stays a chat question.
3. **Neighbours Picture Day.** Ask anytime (“make my neighbours picture”) and the bot draws the house-framed collage from saved data, with an optional thank-you draft. The weekly Period Report also reminds you. The same picture still appears inside each Period Report.
4. **Community Honor Roll.** After you opt in, a Page titled Community Honor Roll lists recommended accounts from the shared list, each handle linking to a profile, with a recommendation count. Opt-in and sharing stay in the chat.

## Contributors

A big thank you to everyone who has helped make X Neighbours better 💐 New neighbours are always welcome: share an idea, report a bug, or pick up an [issue](https://github.com/Skybatan/x-neighbours/issues) and open a pull request. The steps are in [CONTRIBUTING.md](CONTRIBUTING.md).

- [RonySpark](https://github.com/RonySpark) ([@ronyspark](https://x.com/ronyspark)) — first contribution, [#19](https://github.com/Skybatan/x-neighbours/pull/19): the week-report crash fix on ISO timestamps, the one-row-per-person waiting list, `referenced_posts` support, the paging docs, and the offline tests.

![Sample report with fictional people](docs/sample-report.png)

*Sample report with fictional people.*

The welcome tour is a short guided demo: the latest original posts and quotes (`trial_post_count`, default 5), not a day window, and about 15 X reads. The header says `Welcome tour`. The first chat message greets you by your display name (or @handle). The Page opens with that hello, one plain line under each section, and a short What's next. When the tour is ready, the chat is one short line and the Page link, with no second hello. Every report includes the house-framed picture inside the Page, and a thank-you link. With only a few neighbours the picture uses one larger ring instead of an empty three-ring chart.

![A first-run picture with fictional neighbours](docs/sample-few-neighbours.png)

*Made-up neighbours, one ring, house frames. The display name sits under each avatar, with the @username below it. From `examples/few`.*

People the owner does not follow are marked 👤? once a following list has been loaded. The welcome tour skips that list, so it does not show 👤? or that legend. There is no followed/unfollowed split. Catch up with your good neighbours lists each person's latest original post (not a reply or a plain repost; a quote of their own counts) that the owner has not already liked, replied to, reposted, or quoted. The age is that post's `created_at` against the current UTC time. People with none left in the saved page are skipped. If nothing is left to show, the section says you're all caught up, unless a saved latest page still has `meta.next_token`. A saved posts, mentions, likes, or latest page that still has `meta.next_token` is named in a report note. When the owner has a good neighbours list, that section shows only those people. When the list is empty, it stays the top people from the period and adds one hint line. A ⭐ marks a good neighbour in the other sections too. The ordering score stays in config and is not printed.

The thank-you sentence is “My X neighbours circle, November 5!” plus a short thanks, using the report date in `timezone` (UTC if that key is blank). It does not mention any username. Community mode, which is off unless the owner opts in, adds one reminder to tag @SkyXFunNext when they post the picture. The bot still does not post it. Individual mode does not add that line.

Every report has four parts, written so a phone can read them without sideways scrolling. The header is two lines: the period (`Since your last report · 30 min ago`, `Last 24 hours`, `Last 7 days`, or `Welcome tour`), then emoji counts only (`💬 3 · 🔁💬 0 · ❤️ 0 · 🔁 0`). The sections are 💐 Flowers, 🏡 What's new, 👋 Replies, then Thank your neighbours on X. The first three show five entries and say how many are left. The bot delivers that report as a Page. The chat message is a short headline (the counts, and how many replies need an answer) and the Page link. The house-framed picture is inside the Page, in the thank-you block. If the Page cannot be sent, the picture goes on the thank-you chat message instead. The thank-you words and the link are on the Page. The link does not attach the picture; the owner saves it and attaches it in X. Profile photos are kept as metadata and are not placed beside names. The original three-ring layout is unchanged, and every avatar, including the centre, sits in a simple house frame. `--no-picture` skips the image. `--picture-only` draws the picture without a report.

![Sample neighbours picture with house frames, fictional data](docs/sample-neighbours.png)

*Same fictional neighbourhood. Inner ring from the top, clockwise. The display name sits under each avatar, with the @username on the line below.*

## Setup

Python 3.9 or newer, [Pillow](https://pypi.org/project/Pillow/), and [pandas](https://pypi.org/project/pandas/).

```bash
git clone https://github.com/Skybatan/x-neighbours.git
cd x-neighbours
python3 -m pip install -r requirements.txt
cp config.example.json config.json
```

Edit `config.json` and set `handle`, `user_id`, and `name` from the connected X account (`get_users_me`, or `get_users_by_username` for that same account). `name` is the display name. Leave it blank when the account has none; the welcome greeting then uses `@handle`. Follower and following lists come from Echo's daily snapshot (`--snapshot-dir /workspace/content/followers`, or config `snapshot_dir`). The handle still has to be the connected account, because posts, mentions, likes, and reposts are fetched for that account.

```bash
python3 x_neighbours.py --help
python3 x_neighbours.py --now 2026-11-04T18:00:00Z
```

`--now` is the UTC time you started fetching. The script writes, for each window in config:

| File | What it is |
|---|---|
| `report_week.md` | Sections 1–3, the plain-text fallback. `report_day.md` for a day, `report_first.md` for the welcome tour, `report_fresh.md` since the last report |
| `report_*_thanks.md` | Section 4, the thank-you text and link, for that fallback |
| `report_*.canvas.tsx` | The Period Report Page. `report_page.py` fills `templates/report.canvas.tsx` |
| `report_*_more.json` | Extra Flowers, Catch up, and Replies entries beyond the first five |
| `good_neighbours.canvas.tsx` | The Good Neighbours Newsletter, when the list is not empty. `good_neighbours_page.py` |
| `community.canvas.tsx` | The Community Honor Roll, from a local file only. `community_page.py` |
| `x_neighbours_*.png` | The house-framed picture, shown inside the report Page. The chat gets it only if the Page fails, or when you ask for the picture on its own |
| `open_items.csv` | Hand-off rows: `follow_back`, `first_reply`, `catch_up`, `thank_you`. Status stays `done`/`dropped` from the previous file when `kind`+`handle` match. These rows do not follow, like, post, or DM |
| `reply_texts.csv` | One row per reply or quote to the owner in that run: author, post id and url, full text (`note_tweet.text` when present, otherwise `text`), the post it answered, depth (1 is a direct reply or quote, 2 or more is deeper in the thread), who it addresses (`owner`, `grok_only`, or `others_only`), and whether the owner replied to that post (`yes` or `no`) |

A Grok Bot that runs this for its owner should follow [skills/x-neighbours/SKILL.md](skills/x-neighbours/SKILL.md) after the welcome tour. The welcome tour is [skills/x-neighbours/FIRST_RUN.md](skills/x-neighbours/FIRST_RUN.md). [BOT.md](BOT.md) only points at those files. The getting-started skill points at that file. Any concern in chat can become a short GitHub issue: the bot drafts it and hands over a prefilled link, once per topic, and the owner submits it. The Monday report ends with one line inviting that. The draft leaves out handles, names, and post text. A contributor's bot that changes this repo follows [skills/x-neighbours-maintain/SKILL.md](skills/x-neighbours-maintain/SKILL.md).

## Version

The version number is the single line in [`VERSION`](VERSION). `version.py` reads that file. This README does not copy the number.

```bash
python3 version.py
python3 x_neighbours.py --version
```

What changed is in [CHANGELOG.md](CHANGELOG.md).

## Upgrading an installed bot

The clone and `config.json` stay where they are. The good neighbours list and the report clock stay in the bot store. Nothing pulls on a daily schedule. Every bot, community mode on or off, has a Monday update check. It asks before `git pull --ff-only`. On a no, it asks again next week. User data stays in place.

A bot that arrives from an older daily pull shows the release notes once, removes that daily pull, and adds the Monday check. The steps are in [skills/x-neighbours/SKILL.md](skills/x-neighbours/SKILL.md).

When the owner asks to update now:

1. From the clone, run `python3 version.py` and keep the line.
2. `git pull --ff-only`. When `requirements.txt` changed, run `python3 -m pip install -r requirements.txt`. Leave `config.json` and `data/` uncommitted.
3. Run `python3 version.py` again. When the line changed, run `python3 version.py --notes` for the old and new versions and read [CHANGELOG.md](CHANGELOG.md).
4. Leave `good_neighbours.json`, `state.json`, `community.json`, and `global_neighbours.neighbours` in the bot store. The next report uses the updated scripts. Connect X again only when the X tools are missing.

## Community mode

Community mode is off by default. An individual bot keeps the local reports and the picture. It does not download recommendations and does not open a share pull request. It still runs the Monday update check.

An owner who joins gets:

- a Sunday reminder, in their report timezone, that they can share their list, and that a feature release may land on Monday
- a local copy of `global/neighbours.global.neighbours`, saved on Monday as `global_neighbours.neighbours` in the bot store. The version check itself is not part of joining. Every bot already asks before `git pull` and never upgrades in the background
- the option to share an eligible list, described in [RULES.md](RULES.md)
- a reminder, when they post the picture, to include @SkyXFunNext so it can be reposted. If that is already the posting account, the reminder is skipped

Leaving community mode stops those behaviours. A list already merged stays public until the person files an [opt-out](.github/ISSUE_TEMPLATE/opt-out.md).

The runbooks are [skills/x-neighbours-community/SKILL.md](skills/x-neighbours-community/SKILL.md) and [skills/x-neighbours-share/SKILL.md](skills/x-neighbours-share/SKILL.md).

## Shared recommendations

A share file is `submissions/<x user id>/<UTC timestamp>.neighbours`. JSON inside, one new file per pull request. An owner may submit again whenever they want, including after a report over a different period. The score is the picture score: likes + reposts + 3 × (replies + quotes). The minimum is `max(8, ceil(50 × period_days / 90))` (50 over 90 days, 8 over 7). Replies plus quotes must be at least 2. The cap is 100. The default period is 90 days. An owner may use 7 to 93 days and may remove names. They cannot add people the counts did not produce.

The global file lists an account after two owners recommend it. Every file under that owner's folder counts. The same owner counts once per account. `recommended_by` records who, when, and which file. Opt-outs and banned owners are applied on rebuild.

### Founding list

One path, set in `global/build.json` under `founding_waiver.submission`, populates the list from a single file. That path is `submissions/founding/2026-11-26T000000Z.neighbours`. The file's owner and the displayed credit are both the neutral identity: `owner_id` `founding` and `owner_handle` `founding-submission`. It does not name the repo owner. Those accounts enter with `source` `founding` and one recommendation. Any other file still needs two recommendations. Details are in [founding/README.md](founding/README.md).

### How reviews work

The Action “Validate share submissions” checks shape, size, eligibility math, self-listing, and notes. [Neighbour Dog](skills/neighbour-dog/SKILL.md) is a separate reviewer bot with its own GitHub account. It merges a clean share, rejects a clear failure, and flags borderline cases (a first-time owner, a spike, a possible boost ring, a new account) with the label `needs-maintainer`. It does not edit the global file. A rebuild Action opens a pull request that updates `global/neighbours.global.neighbours` after merges. It does not push that file onto `main` by itself. That rebuild can happen any day and does not change `versions/latest.json`.

`versions/latest.json` is the only release file. It moves only on a Monday release. The maintainer runs the “Monday release” workflow, which refuses any other UTC weekday. It reads the number from `VERSION`, writes `versions/latest.json`, tags, and opens a GitHub Release. `release_notes` on that file is what the bot shows: up to three lines when it asks, and the full list after the owner says yes. `python3 version.py --notes` reads it. There is no mailing list.

### What the maintainer configures

These are not in the repo, because they are accounts and secrets:

1. A GitHub account for Neighbour Dog, with Write or Maintain on this repo, so reviews are not under a personal account. Create the labels `needs-maintainer` and `maintainer-waiver`.
2. A fine-grained personal access token for that account (contents and pull requests). Store it as the Actions secret `NEIGHBOUR_DOG_TOKEN`. Until it is set, the Neighbour Dog workflow still prints a decision and does not merge. The validate check still runs.
3. Branch protection on `main`: require the check “Validate share submissions”. Let Neighbour Dog merge share pull requests that pass. Do not require a personal review on those. Allow `github-actions[bot]` to push `global/neighbours.global.neighbours`, or the rebuild workflow cannot commit. Code pull requests stay for the owner to review.
4. Optional: `X_NEIGHBOURS_GITHUB_TOKEN` on a community owner’s bot, so that bot can open the share pull request. Without it, the bot writes the file and the owner opens the pull request. Do not use a personal maintainer token for that if the pull request should not show a personal account.
5. The founding seed is already in place. A later first-time owner is still flagged. The maintainer reviews that pull request.

### Try it with a new bot

1. Install a new bot from the current `main`, or from `v3` while that branch is the one under test. Set `share_branch` in `config.json` to the same branch (or pass `--base`). Then opt in.
2. Finish the welcome tour and pick a routine. On the first regular report the bot asks once about community mode. Say yes.
3. Run reports until `data/` has real interactions. Ask the bot to share. The default window is 90 days. A short test can ask for 7 days when that week meets the lower bar (score at least 8, and at least two replies or quotes).
4. Post the one-time code from the X account yourself. Give the bot the post id. The bot does not post.
5. Open the pull request (the bot does this when `X_NEIGHBOURS_GITHUB_TOKEN` is set; otherwise take the file it wrote). It must be the only new file, under `submissions/<user id>/`.
6. Wait for the validate check. Neighbour Dog flags a first-time owner, so review that pull request and merge it yourself if it looks right.
7. The rebuild opens a pull request for the global file. One owner is not enough for a new name. Confirm that name is absent until a second owner lists it too. The founding seed stays, with `source` `founding` and `recommended_by` the neutral identity.
8. On Monday, a community bot compares versions and, if nothing is newer, just refreshes `global_neighbours.neighbours` in its store. Posting the picture reminds the owner to tag @SkyXFunNext.

## Config

`config.example.json`:

```json
{
  "handle": "your_handle",
  "user_id": "your_user_id",
  "name": "",
  "like_weight": 1,
  "reply_weight": 3,
  "mutual_bonus": 2,
  "new_follower_credit": 1,
  "thread_reply_factor": 0.5,
  "author_engaged_bonus": 1.0,
  "waiting_rule": {
    "per_person": true,
    "latest_unreplied": true
  },
  "exclude": ["grok"],
  "rings": 3,
  "show_names": true,
  "first_run_days": 2,
  "trial_post_count": 5,
  "items_per_user": 3,
  "theme": "midnight",
  "windows": ["week"],
  "top": 10,
  "report": "both",
  "per_post": false,
  "per_day": false,
  "timezone": "",
  "keyword_tags": ["Tesla", "Adelaide"],
  "share_branch": ""
}
```

| Key | Meaning |
|---|---|
| `handle` | Your X handle, without @ |
| `user_id` | Your numeric X user id, stored as a string |
| `name` | Your X display name, from `get_users_me`. Blank falls back to `@handle` in the welcome greeting |
| `like_weight`, `reply_weight` | Quiet points. A reply uses `reply_weight`. A like uses `like_weight`. They order Catch up and the picture. They are not printed on the report or the picture. Override with `--like-weight` and `--reply-weight` |
| `negative_reply_weight` | Quiet points for a reply the label file marks negative. Default -3, and it must be below zero. It replaces `reply_weight` for that reply. That reply does not earn `mutual_bonus` or `author_engaged_bonus`. A reply with no label uses `reply_weight`. Not printed. An old config that omits this key uses -3 |
| `repost_weight`, `quote_weight` | Optional. Omit them and a repost uses `like_weight`, a quote uses `reply_weight` |
| `mutual_bonus` | Extra quiet points per reply from a mutual on your original posts. Default 2. A reply on your reply adds none. Not printed. `mutual_reply_bonus` still works as this key and prints a rename warning on stderr |
| `new_follower_credit` | Extra quiet points when they follow you, you do not follow them, and they were absent from the follower snapshot at or before the start of the last 7 days. Default 1. Not printed. No snapshot that old means no credit and one stderr note. `new_follower_bonus` still works as this key and prints a rename warning on stderr |
| `thread_reply_factor` | Quiet points for a depth-2 or depth-3 reply in your thread. Each one adds this times `reply_weight`. Default 0.5. Depth 4 and deeper add none. At most 3 per neighbour per root post. Does not add `mutual_bonus`. Not printed. The Replies section still lists only first-level replies and quotes |
| `author_engaged_bonus` | Quiet points once per neighbour per conversation, when you replied in that conversation and they replied after. Adds this times `reply_weight`. Default 1.0. Not printed |
| `waiting_rule` | Replies waiting count. `per_person` (default true) counts each person once. `latest_unreplied` (default true) counts them only if their latest message in that thread has no reply from the owner |
| `exclude` | Handles left out, such as bots. `@grok` is the default |
| `rings` | Rings on the picture, from 1 to 4. Default 3. The rings hold 8, then 14, then 20, then 26 people |
| `trial_post_count` | How many of the latest original posts and quotes the welcome tour uses. Default 5. No day window. Replies are left out. The read budget is about 15 |
| `first_run_days` | Not used by the welcome tour. An older config can still contain it |
| `items_per_user` | Reply and quote lines shown per person before `+N more`. Default 3 |
| `show_names` | Display name under each avatar, with @username on the line below. @username alone when the account has no name |
| `theme` | `midnight` (default), `light`, or `sunset` |
| `windows` | `week` by default. `day` is the daily report |
| `top` | How many people are ranked for Flowers and for Catch up when the good neighbours list is empty. The chat still shows five at a time. Default 10 |
| `timezone` | IANA name for the thank-you date, such as `Europe/Stockholm`. Blank means UTC. Unfollows use Australia/Adelaide when this is blank |
| `keyword_tags` | Words used to group posts in content analytics. Default `Tesla` and `Adelaide` |
| `share_branch` | Kept so an older config still loads. This fork does not open a share pull request, so the value is unused |
| `fresh_hours` | Optional. How many hours until the bot may offer a new report. Omit it and the bot estimates: 1 hour at 60 or more interactions a day, 3 hours from 15 to 59, 8 hours under 15 |
| `good_neighbours` | Optional path to the personal list. Prefer `--good-neighbours`, because the file lives outside the repo. A missing file is an empty list |
| `good_neighbours_cap` | Optional list cap. Default `null` means uncapped, so every saved person is loaded. A positive integer keeps that many people. `0` is also uncapped. Override with `--good-neighbours-cap` |
| `snapshot_dir` | Echo daily snapshot folder. Prefer `--snapshot-dir /workspace/content/followers`. Newest `YYYY-MM-DD.json` is the follower list: a JSON list of users, or an object with a `followers` list. `following/YYYY-MM-DD.json` is who you follow. If that file is missing, `pages/YYYY-MM-DD/following_*.json` then `pages/following/YYYY-MM-DD/*.json` are merged. `counts.csv` adds the following vs followers trend. When the option is absent, saved `followers_*.json` and `following_*.json` are the offline fallback |
| `report` | `both` (default), `likes`, or `replies` |
| `per_post`, `per_day` | Extra markdown sections. Off unless you ask |

Other flags: `--config`, `--data`, `--snapshot-dir PATH`, `--out`, `--now`, `--since`, `--days`, `--first-run`, `--trial-plan`, `--estimate-reads`, `--trial-post-count`, `--name`, `--picture-only`, `--report-card`, `--rings`, `--top`, `--theme`, `--windows day,week`, `--report likes`, `--per-post`, `--per-day`, `--picture`, `--no-picture`, `--show-names`, `--no-image`, `--good-neighbours PATH`, `--good-neighbours-cap N`, `--state PATH`, `--timezone`, `--fresh-hours`, `--repost-weight`, `--quote-weight`, `--backfill-counts`, `--version`.

`--snapshot-dir` is the source of truth for followers and following. Example: `--snapshot-dir /workspace/content/followers`. It picks the newest `YYYY-MM-DD.json` (a JSON list of users, or an object `{"date": "...", "followers": [...]}`) and, when that file exists, `following/YYYY-MM-DD.json` (an id-to-user dict). If that merged file is missing, it merges `pages/YYYY-MM-DD/following_*.json`, then `pages/following/YYYY-MM-DD/*.json`. Both are converted into the same `{data: [...]}` shape as `followers_*.json`. If none of those following files can be read, following stays empty. The report says so. Snapshot age uses the same "Followers (list from 16 Nov)" line as content analytics, including the stale warning after 7 days. `counts.csv` in that folder (columns `date`, `followers_total`, `followers_verified`, `following_total`, `mutuals`, one row per day) adds a following vs followers trend: latest values, 7-day and 30-day change, and the follower/following ratio. A missing `counts.csv` skips that section with one line. Do not call `get_users_me_followers` or `get_users_me_following`. When `--snapshot-dir` is absent, the script falls back to saved `followers_*.json` and `following_*.json`.

A plain run writes the Period Report and Neighbours Picture Day. `--first-run` is the welcome tour (`trial_post_count` latest originals and quotes). The Page title is `Welcome tour`. `--trial-plan` prints the reads for posts already saved, including reply-search pages. `--estimate-reads N` prints how many minutes those reads should take. `--picture-only` draws Neighbours Picture Day and skips the Period Report. `--report-card` adds the PNG card. `--days 14` is a custom period. `--no-picture` skips the image.

```bash
python3 x_neighbours.py --snapshot-dir /workspace/content/followers --now 2026-11-16T12:00:00Z
python3 x_neighbours.py --now 2026-11-04T18:00:00Z --report likes
python3 x_neighbours.py --now 2026-11-04T18:00:00Z --report replies
python3 x_neighbours.py --now 2026-11-04T18:00:00Z --per-post
python3 x_neighbours.py --now 2026-11-04T18:00:00Z --per-day
python3 x_neighbours.py --now 2026-11-04T18:00:00Z --windows day,week
```

`config.json` stays on your machine. It is listed in `.gitignore`.

## Collecting the data

Save each tool result as JSON under `data/`. From the repo directory:

```bash
python3 save_raw.py <tool-result-file> <name>
```

`save_raw.py` accepts raw JSON or text that wraps one JSON object, and writes `data/<name>.json`. You can also write that file yourself if you already have the object.

Pick a UTC timestamp `T` when you start: the actual current UTC time, not a leftover from an earlier run. Pass `T` to the script as `--now`. What's new ages posts from each `created_at` against the clock at render time, not from `--now`. For a week (or for both windows), `start_time` is `T` minus 7 days, for example `T` = `2026-11-04T18:00:00Z` and `start_time` = `2026-10-28T18:00:00Z`. For a day-only run, `start_time` is `T` minus 24 hours. One fetch feeds every window you render: the script cuts the 24-hour window out of the same files.

Request `referenced_posts` in `post.fields`. Older dumps may say `referenced_tweets`. The loader prefers `referenced_tweets` and falls back to `referenced_posts`. Save `includes` too.

`{ID}` is your user id. Always pass `max_results` 100 for posts, mentions, and likers; do not omit it (the tool then pages at 25). Page with `pagination_token` set to the previous `meta.next_token`. Keep paging while `next_token` is present. Some tools cap a page at 25 even when `max_results` is 100. A short page is not the end of the list. For mentions, keep calling until there is no `next_token`.

| # | Tool | Arguments | Save as |
|---|---|---|---|
| 1 | `get_users_posts` | `id={ID}`, `start_time=START`, `exclude=retweets` (do not exclude replies), `max_results=100`, `post.fields=created_at,public_metrics,conversation_id,note_tweet`, `expansions=author_id,in_reply_to_user_id,referenced_posts`, `user.fields=username,name,profile_image_url,public_metrics` | `posts_1`, `posts_2`, … |
| 2 | `get_users_mentions` | `id={ID}`, `start_time=START`, `max_results=100`, `post.fields=created_at,text,conversation_id,note_tweet`, `expansions=author_id,in_reply_to_user_id,referenced_posts`, `user.fields=username,name,description,profile_image_url`. Save `includes` too | `mentions_1`, … |
| 3 | `get_posts_liking_users` | Original posts and quotes with likes. Never the owner's replies. `user.fields=username,name,description,profile_image_url` | `likes_<postid>` |
| 4 | `get_posts_reposted_by` | Posts with reposts. Same user fields | `reposts_<postid>` |
| 5 | `get_posts_quoted_posts` | Posts with quotes. `post.fields=created_at,text,conversation_id,note_tweet`, `expansions=author_id,referenced_posts` | `quotes_<postid>` |
| 6 | `get_users_liked_posts` and `get_users_posts` | Owner only, before Catch up. Likes: `max_results=20`, `post.fields=id,created_at`, `expansions=author_id`, at most two pages, saved as `my_likes_1` and `my_likes_2`. Own posts: `max_results=20`, no `exclude`, one page, `post.fields=created_at,text,conversation_id,note_tweet`, `expansions=author_id,in_reply_to_user_id,referenced_posts`, saved as `my_posts_1`. A failed call is skipped. Those replies are how Replies marks a mention answered | `my_likes_1`, `my_posts_1` |
| 7 | `get_users_posts` | Each good neighbour (the whole list, or `good_neighbours_cap` people when that is set), or at most 10 catch-up people when the list is empty. `max_results=100`, `exclude` `replies` and `retweets`, `post.fields=created_at,text,conversation_id,note_tweet`, `expansions=author_id,in_reply_to_user_id,referenced_posts`. One more page as `latest_<userid>_p2` if the first page is all engaged | `latest_<userid>` |

Followers and following are not in that table. Pass `--snapshot-dir /workspace/content/followers` (or set `snapshot_dir`). Do not call `get_users_me_followers` or `get_users_me_following`.

On a Grok Bot, posts, mentions, reposts, quotes, and `get_posts_by_ids` are on the built-in public X tools. Likers, liked posts, and bookmarks are on the owner's X plugin. The Replies section lists a reply only when its direct `replied_to` parent is one of your original posts or quotes, not one of your replies. `conversation_id` and `in_reply_to_user_id` are not enough on their own. A quote of your post still counts. Depth-2 and depth-3 replies still add quiet points. You have answered a reply when one of your own replies points `replied_to` at that reply's id. Your own posts are ignored as neighbours. Likers are fetched for original posts and quotes only. A saved liker file on another post still scores. Waiting is one row per person, and only when their latest first-level message in that thread has no reply from you.

### Keeping the read count down

Stay around **30 calls a minute** and **1,000 calls a day**. Send independent reads in parallel batches of up to 12, and stay under 30 a minute.

Likes, reposts, and quotes are one call per post. The shared budget is the liker budget in the runbook. The report notes a missing file for that budget. A missing public count is noted and is not treated as 0. `repost_count` is read from `retweet_count` when the saved page kept the API name.

- Likers: original posts and quotes only. Never the owner's replies. The last 24 hours and `like_count` greater than 0, or days 2–7 and `like_count` at least 3. Weekly-only (no daily run that week): every original post or quote with that count above 0.
- Reposts and quote posts: every post, including replies. The last 24 hours: every post with that count above 0. Days 2–7: only counts of 3 or more. Weekly-only: every count above 0. Keep paging while `next_token` is present. A page of 25 is not the end of the list.
- Latest posts: one call per good neighbour (the whole list, or `good_neighbours_cap` people when that is set), or at most 10 when that list is empty. If that page is already all engaged, fetch one more page.
- Already-engaged posts: at most two like pages and one page of the owner's own posts. Reuse them for the rest of the day. A failed call does not stop the report.
- Keep paging while `next_token` is present and you are inside the day's budget. A 25-item page is not complete if a next token remains.

Follower and following lists come from `--snapshot-dir`. The Monday run reuses that morning's daily files and only fetches the earlier part of the week, including likes, reposts, and quotes. The two runs share the 1,000-read cap. The steps are in [skills/x-neighbours/SKILL.md](skills/x-neighbours/SKILL.md).

## Try the sample

The files in `examples/sample` are fictional: invented people, invented posts, and geometric avatars generated by `examples/make_sample.py`. The render does not use the network. The timestamps are frozen, so pass `--now`.

```bash
python3 x_neighbours.py \
  --config config.example.json \
  --handle samplecreator \
  --user-id 900001 \
  --data examples/sample \
  --out /tmp/x-neighbours-sample \
  --now 2026-11-04T18:00:00Z
```

A short first-run sample, five fictional neighbours:

```bash
python3 x_neighbours.py \
  --config config.example.json \
  --handle fewcreator \
  --user-id 800001 \
  --data examples/few \
  --out /tmp/x-neighbours-few \
  --now 2026-11-04T18:00:00Z \
  --first-run
```

That writes `report_first.md`, `report_first.canvas.tsx`, and `x_neighbours_first.png` (the picture above). The same data with a fictional list:

```bash
python3 x_neighbours.py \
  --config config.example.json \
  --handle fewcreator \
  --user-id 800001 \
  --data examples/few \
  --good-neighbours examples/few/good_neighbours.json \
  --out /tmp/x-neighbours-few \
  --now 2026-11-04T18:00:00Z \
  --windows day
```

`examples/few/sample-report.md` is sections 1–3 of that daily report: Flowers, then Catch up with your good neighbours, then Greetings. `examples/few/sample-thanks.md` is section 4. The ⭐ Add card is separate and only lists Flowers people who are not on the list. Rebuild both datasets with `python3 examples/make_sample.py`. The list file is not rewritten by that script. Add someone with `python3 good_neighbours.py --file PATH add handle --id ID --name "Name"`. Pass `--config config.json` or `--cap N` when a list cap is set. The freshness clock is `python3 report_state.py --file PATH check`.

## Tests

Saved JSON under `tests/fixtures/offline/` is enough. No X calls:

```bash
python3 -m unittest discover -s tests -v
```

`tests/test_offline_report.py` runs a week report end to end and checks that every output file is written (markdown, picture, `more.json`, thanks, `state.json`, `open_items.csv`) and that waiting replies are counted once per person. `tests/test_chat_format.py` checks the chat layout against `examples/few`. Content analytics uses fictional CSVs under `tests/fixtures/analytics/`. Echo snapshot loading uses fictional files under `tests/fixtures/snapshot/`.

GitHub Actions runs `python3 -m unittest discover -s tests -v` and an offline report (the bundled fixtures under `tests/fixtures/offline` and the samples under `examples/`) on every pull request and on pushes to `main`. The job installs `requirements.txt`, including pandas. It does not call X and does not use secrets.

On this fork, pull requests that target `main` also run `scripts/check_upstream_sync.py`. The job fetches `Skybatan/x-neighbours` `main` and fails when `HEAD` is missing any of those commits. `python3 scripts/check_upstream_sync.py --upstream upstream/main --head HEAD` prints the missing commit summaries.

## Content analytics

A separate read-only script turns X Analytics CSV exports into a short Sunday paste-in. It does not call X. Put `content_*.csv` and `overview_*.csv` in a folder:

```bash
python3 content_analytics.py --exports ~/exports --out . --json
```

That writes `what_worked_week.md` and, with `--json`, `what_worked_week.json`. Optional `--config config.json` picks up `keyword_tags` (Tesla and Adelaide if you leave them out). Optional `--data <dir>` joins the saved likers, reposters, and repliers to the follower snapshot already in that folder and adds follower vs non-follower share; leave it off and that part is skipped. Optional `--snapshot-dir PATH` (or config `snapshot_dir`, same Echo folder as x_neighbours) adds a short unfollows 24-48h after posts section, one line per posting day in the report week. It compares the dated `YYYY-MM-DD.json` follower list on or just before that day with the lists 1 and 2 days later, and prints `@username`s (capped). Snapshots are daily, so that window is approximate, and the text says this is correlation, not cause. A day whose window is missing a file prints `no snapshot` instead of guessing. `counts.csv` in that folder is left alone. Optional `--post-follows-csv PATH` writes one row per post for the 48-hour review; `--review-log PATH` fills `follows_48h` on an existing CSV by status id (`?s=` and trailing slashes ignored; blank when the post is older than 72 hours at export). X's New follows is the Analytics per-post count as of export time, not strictly within 48 hours: `follows_window_note` is `within_48h` when the post is at most 48 hours old at export, otherwise `lifetime_to_export`. Real exports and the generated files are gitignored.

## Privacy

- `config.json`, `data/`, `exports/`, `.avatar_cache/`, `report_*.md`, `report_*.png`, `report_*.canvas.tsx`, `report_*_page.json`, `x_neighbours_*.png`, `open_items.csv`, `reply_texts.csv`, `what_worked_*.md`, `what_worked_*.json`, and a `good_neighbours.json`, `state.json`, `community.json`, or `global_neighbours.neighbours` copied into the repo root are gitignored. Leave them that way. The real list and the report clock belong in the bot's store, not in this repo. `examples/few/good_neighbours.json` is fictional. This fork does not submit a neighbours file. The committed founding seed uses synthetic handles only.
- Real avatars are downloaded from the `profile_image_url` values in the saved JSON into `.avatar_cache/` next to the output folder.
- Do not commit a creator's config, raw responses, avatar cache, reports, or pictures, and do not open a pull request that contains them.
- The sample dataset is the only account data in this repo, and it is not from X.

## Layout

| Path | Role |
|---|---|
| `x_neighbours.py` | Reports and pictures. `--version` prints the line in `VERSION` |
| `followers_welcome.py` | New verified followers to welcome; `engaged_first` is yes if they engaged in the saved `--data` at all |
| `content_analytics.py` | Weekly “What worked” section from Analytics CSVs |
| `VERSION` | The only copy of the version number |
| `version.py` | Read that number. The Monday check, the release notes, and the upgrade bridge |
| `CHANGELOG.md` | What changed, for anyone upgrading |
| `good_neighbours.py` | Add, remove, or list the personal good neighbours file |
| `report_state.py` | Read or update the freshness clock in the bot store |
| `feedback_link.py` | Build a prefilled GitHub issue link. It does not post the issue |
| `.github/ISSUE_TEMPLATE/feedback.md` | Issue template labelled `feedback` |
| `CONTRIBUTING.md` | Shared process for issues and pull requests |
| `.github/pull_request_template.md` | Checklist on every pull request |
| `save_raw.py` | Store one tool result under `data/` |
| `config.example.json` | Config template |
| `skills/x-neighbours/SKILL.md` | Runbook for the bot |
| `BOT.md` | Pointer to that runbook |
| `skills/x-neighbours-maintain/SKILL.md` | How a contributor's bot changes this repo |
| `skills/x-neighbours-community/SKILL.md` | Opt-in community mode, Sunday reminder, Monday global-list save |
| `skills/x-neighbours-share/SKILL.md` | Share an eligible list |
| `skills/neighbour-dog/SKILL.md` | Review and merge share pull requests |
| `RULES.md` | Eligibility and share rules |
| `rules.py`, `rules.json` | The same rules, for the checker |
| `share_submission.py` | Build and validate a `.neighbours` file |
| `global_build.py` | Rebuild the global list. Does not touch `versions/` |
| `community.py` | Join, leave, reminders, and the local global-list save |
| `neighbour_dog.py` | Merge, reject, or flag decision |
| `versions_release.py` | Write `versions/latest.json` on Monday only. It does not write a second copy |
| `global/build.json` | Two-recommendation rule and the one founding waiver path |
| `global/neighbours.global.neighbours` | Rebuilt recommendation list |
| `versions/latest.json` | The only Monday release file |
| `submissions/` | Public share files, one new file per pull request |
| `founding/README.md` | How to point the waiver once a file exists |
| `opted-out/` | Accounts removed from the global list |
| `schemas/` | JSON shapes for a submission, the global list, and a release |
| `assets/brand/` | Logo and bot icon, plus the design record |
| `v4/` | v4 bot spec. A new install with no saved data starts at `v4/skills/x-neighbours-getting-started/SKILL.md` |
| `examples/sample/` | Fictional data and generated avatars |
| `docs/sample-report.png` | Sample report picture, fictional people |
| `docs/sample-report.html` | HTML source for that picture |
| `docs/sample-few-neighbours.png` | First-run picture with fictional neighbours |
| `docs/sample-neighbours.png` | A full three-ring picture from `examples/sample` |
| `examples/few/` | The short fictional dataset |
| `examples/few/good_neighbours.json` | Fictional good neighbours list |
| `examples/few/sample-report.md` | Sections 1–3 of a daily report from that list |
| `examples/few/sample-thanks.md` | Section 4, the thank-you with no usernames |
| `scripts/check_upstream_sync.py` | Fail a pull request when `HEAD` is missing commits from `Skybatan/x-neighbours` `main` |
| `tests/` | Offline report check and chat-format tests |
