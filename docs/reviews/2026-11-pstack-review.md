# November 2026 review

This is a review of the local report generator on this fork. The smallest change that matches the request is this document. No application code is changed here.

Rank is user impact, then likelihood, then how cheap the fix is. Each item has one job. Evidence is a file and line, or a run against this tree at `bed3069511ef042988060ee6ce5cdd6d4a63cff4`.

## Distance from upstream

This `main` is **24 commits behind** `Skybatan/x-neighbours` `main`.

`git rev-list --count HEAD..upstream/main` printed 24 after a fetch of that branch. The histories have diverged. The merge-base is `b0224cad910c3353af4373ff9b0d684de441c7a6`. This `main` has 51 commits that are not on upstream. Those 24 upstream commits add the community share flow. Merging them would bring that flow back. That is a product decision, and it is not one of the fixes below.

## Tests

`python3 -m unittest discover -s tests -v` on Python 3.12 ran 171 tests in 5.219 seconds and passed.

The four offline commands in `.github/workflows/tests.yml` also exited 0. Each one printed `New-follower credit is 0.` The written report did not contain that sentence. The suite is green while the failures below still happen.

## Ranked fixes

### 1. The follows CSV stamps one fixed account onto every post URL

**Evidence.** `content_analytics.py:1140` builds `post_url` with a fixed account name. `tests/test_post_follows.py:83`, `tests/test_post_follows.py:118`, `tests/test_post_follows.py:119`, `tests/test_post_follows.py:120`, and `tests/test_post_follows.py:147` require that URL. The commit is `7107704b86cd405d0c7c247646217d2db64e5822`. `README.md:11` links an X profile in the contributors list. The commit is `eabd18577d495294ff4776176bf562d6c2145dca`. A scan of the tree found no other X profile literals outside the fictional samples. A scan for live tokens found none. History hits for `ghp_` and `github_pat_` are the detector pattern in `feedback_link.py` at `0c1266ad1de8ebe689a27a59bf63b3bd834a0eea` and `a181c6bbf215c4c2deca1a7a390b492c537eea49`, both on the pattern line.

**Why.** The CSV is generated for whatever posts are in the export. Every row then names one account. The test locks that mistake in. The contributors line is a public credit, which is a separate choice from stamping that account onto other posts. `skills/x-neighbours-maintain/SKILL.md` says real handles stay out of code, fixtures, and docs.

**Smallest fix.** Build `post_url` from the export's post link, or from a handle argument, and change the test to require that. Leave the contributors credit unless the owner wants the profile link removed.

**Size.** S. **Engineering** for the CSV and the test. **Product decision** for the contributors line. **Fork-only.** `post_follows_rows` is not on upstream.

### 2. A missing public count is reported as zero

**Evidence.** `like_count`, `repost_count`, and `quote_count` at `x_neighbours.py:925` use `.get(key, 0) or 0`. A post with no `public_metrics` makes `like_count` return 0. `saved_read_notes` then returns no line. The per-post section prints `0 likes`. The period total for likes is 0. A post with `like_count` 4 and no liker file does get the note `likers not fetched for 1 posts with likes`, and the per-post line for that post still says `0 likes`. A post with `retweet_count` 5 and no `repost_count` also returns 0, so missing reposters are not noted. Fifteen saved likers on a post with no `public_metrics` still leave `saved_read_notes` empty, because the missing count has already become 0 and the truncation rule never runs. Upstream `like_count` at `x_neighbours.py:943` is the same expression and does not read `retweet_count`. `saved_read_notes` and the per-post lines are on this fork.

**Why.** Zero is doing two jobs. It means "the post has no likes" and it means "the file or the field was absent". The fetch note, which is the only warning, fires only after the missing value has already been turned into 0. A long saved list with no public count looks complete. The X API field for reposts is `retweet_count`. The runbook tells the bot to read `repost_count`. A saved page that keeps the API name looks like a post with no reposts.

**Smallest fix.** Make the three helpers return `None` when the field is absent, and read `retweet_count` when `repost_count` is absent. When the value is `None`, omit it from the total and print a note. Add one test with a post that has no `public_metrics`, and one with only `retweet_count`.

**Size.** M. **Engineering.** **Upstream-worthy** for the helper. The note and the per-post line are **fork-only** call sites of the same bug.

### 3. The default report still builds a post link, a feedback URL, and downloads avatars

**Evidence.** `thank_you_post` at `x_neighbours.py:3044` returns an `https://x.com/intent/post` URL. `write_thanks` at `x_neighbours.py:2768` writes that link into `report_*_thanks.md`. A default run with the picture on performed one HTTP GET inside `fetch_avatar` (`x_neighbours.py:1536`) and wrote the intent link into the thanks file and into stdout. `--no-image` performed no GET and still wrote the intent link. `feedback_link.py:17` builds `https://github.com/Skybatan/x-neighbours/issues/new`. The runbook tells the bot to send that URL. `README.md:5` says the script does not post or send messages. The CI smoke asserts that the intent URL is present. Upstream still has `urlopen`, `thank_you_post`, and `feedback_link`.

**Why.** This fork's rule is that no send or share path remains. The default command still prepares an X post, still points feedback at the upstream issue form, and still fetches remote avatars when the picture is drawn. The picture is on unless `--no-image` is set. The GET is the only one of the three that opens a socket by itself. The other two become a send when the owner or the bot follows the link. The README states the opposite.

**Smallest fix.** Delete the intent link, delete `feedback_link.py` and the feedback section of `skills/x-neighbours/SKILL.md`, and make `fetch_avatar` use a local file or the letter fallback. Add a test that the tree has no `urlopen`, no `intent/post`, and no `issues/new`. Update `README.md:5` so it matches the code that remains. Do not send that deletion upstream. Upstream still wants the thank-you link, the feedback form, and avatars.

**Size.** M. **Engineering** on this fork. **Fork-only.**

### 4. A saved page with `next_token` is treated as finished

**Evidence.** `Data` loads `posts_*.json` and `likes_*.json` and never reads `meta`. A likes file with `next_token` set, `like_count` 2, and two saved users produced a likes total of 2 and no note about another page. A likes file with `like_count` 3, three saved users, and `next_token` set produced a likes total of 3 and no note. A mentions file with `next_token` set counted one reply and added no note. A latest file whose only original was already liked, with `next_token` still set, left What's new empty and printed "You're all caught up with your good neighbours". `git grep next_token` on this tree's Python files finds nothing. Upstream mentions `next_token` only inside a prompt string at `x_neighbours.py:814`, not in the loader. `skills/x-neighbours/SKILL.md` tells the bot to keep paging until `next_token` is absent, including at lines 20, 75, and 110.

**Why.** The runbook repeats the rule and the loader cannot see it. A short page whose public count matches the saved rows looks complete. The 80% truncation note does not fire for a one-row gap, and it never fires from the token. The caught-up line is then false, because the next latest page was not read.

**Smallest fix.** While loading, if `meta.next_token` is present, add a report note that names the file. Test a likes file whose token is set and whose saved rows equal `like_count`.

**Size.** S. **Engineering.** **Upstream-worthy.** Both trees leave the check as prose.

### 5. A reply with no parent id scores as depth 2 and stays off Replies

**Evidence.** The same mention with `referenced_tweets` type `replied_to` and a parent id produces 1 listed reply and a score of 3. The same mention with `in_reply_to_user_id` set to the owner and no parent id produces 0 listed replies and a score of 1.5. `thread_reply_credit` assigns depth 2 when it cannot walk the parent and the conversation root is an owner post (`x_neighbours.py:1920`). `build_activity` only puts that mention into the scored thread list (`x_neighbours.py:2034`). `thread_reply_credit` does not exist on upstream.

**Why.** Half of `reply_weight` is a guess. A first-level reply whose parent id was not saved is under-scored and hidden. A deeper reply with a missing parent is over-scored. The runbook already says a parent id is required before a reply is listed. The score should not invent a depth the loader could not prove.

**Smallest fix.** When the parent id is missing, do not add thread credit. Add a note that the mention had no parent id. Test the two mentions above.

**Size.** S. **Engineering.** **Fork-only.**

### 6. The new-follower skip is called zero, and the report never says so

**Evidence.** `note_missing_follower_baseline` at `x_neighbours.py:157` prints `New-follower credit is 0.` `build_activity` at `x_neighbours.py:2072` turns a missing baseline into an empty set, so the credit is not added. A reply that would have gained 5 points stayed at 3. The report markdown did not contain the sentence. All four CI smoke commands printed it, because those fixtures have no snapshot baseline. The runbook says no credit, and one note, when the baseline snapshot is missing.

**Why.** Withholding the points matches the runbook. Calling that case zero makes a missing file look like a checked, empty result. The note is on stderr, so the report the owner reads stays silent. `followers_new_this_week` only looks at `--snapshot-dir`. The data-folder fallback used for mutuals does not feed this credit.

**Smallest fix.** Keep withholding the points. Put one report note on the page, and change the sentence so it says the credit was skipped because the baseline snapshot is missing.

**Size.** S. **Engineering** for the note and the wording. The choice to withhold points is already the **product decision** in the runbook. **Fork-only.**

### 7. A broken `my_likes` file shows an already-liked post in What's new

**Evidence.** With a valid `my_likes_1.json` that contains post `50`, that id is in `engaged` and What's new is empty. With the same file contents replaced by invalid JSON, `50` is not in `engaged` and What's new shows `50`. `load_soft` at `x_neighbours.py:64` swallows `JSONDecodeError`. A broken `likes_*.json` goes through `load` and aborts the report instead. Upstream defines `load_soft`, and the text is not the same as this copy.

**Why.** What's new is supposed to skip a post the owner already liked. A truncated save is treated as "no likes file", so the post comes back as new. The docstring says a broken file is ignored. That ignore is the bug the owner sees.

**Smallest fix.** When `load_soft` skips a file, add a report note that names it. Do not treat the engagement set as complete. Test the valid file and the broken file.

**Size.** S. **Engineering.** **Proven on this fork.** Recheck upstream's `load_soft` before porting the patch. The symptom is **upstream-worthy** if that copy still ignores a broken `my_likes` file.

### 8. A blank analytics cell and a missing follower count become zero

**Evidence.** `to_counts` at `content_analytics.py:110` fills a missing column with 0 and uses `fillna(0)`. A content row with a blank Impressions cell loaded as impressions 0, engagement rate 0.0, and funnel expand rate 0.0. `_int_count` at `content_analytics.py:1119` returns 0 for a missing value. `followers_welcome.as_row` at `followers_welcome.py:65` uses `or 0` for `followers_count`. The same function sets `engaged_first` to `unknown` when no data folder is passed.

**Why.** A blank cell and a real zero then rank the same way. The welcome CSV already has the right pattern for engagement and does not use it for the count. Both modules exist only on this fork.

**Smallest fix.** Leave a blank count as a missing value. Print it as unknown in the markdown and in the welcome CSV. Do not coerce it before `engagement_rate`.

**Size.** S. **Engineering.** **Fork-only.**

### 9. The "7 days" trend counts rows, and a blank row widens the gap

**Evidence.** A 10-row `counts.csv` with one blank `followers_total` parsed as 9 rows. `counts_section_lines` still printed a 7-day line. The two dates it compared were 8 days apart. `load_counts_csv` drops a row that fails parsing (`x_neighbours.py:219`). The comparison row is `rows[-(days + 1)]` at `x_neighbours.py:295`.

**Why.** The label says 7 days. The code means 7 surviving rows. One blank cell, or one day with no snapshot, makes the delta span a different stretch than the heading.

**Smallest fix.** Pick the comparison row by calendar date. Keep a row with a blank metric, and print that metric as unknown.

**Size.** S. **Engineering.** **Fork-only.**

### 10. The tests and CI stay green, and the runbook rules stay prose

**Evidence.** The 171 tests and the smoke pass. The smoke asserts the intent URL from item 3. `tests/test_post_follows.py` asserts the fixed account URL from item 1. Nothing asserts that a missing count stays unknown, that `next_token` produces a note, or that a broken `my_likes` file is visible. `.github/workflows/tests.yml` runs Python 3.12 only, uses `actions/checkout@v4` and `actions/setup-python@v5` as moving tags, and does not check for `urlopen`, `intent/post`, or an X profile literal. The paging rule, the read-only rule, and the ban on real handles live in `skills/x-neighbours/SKILL.md` and `skills/x-neighbours-maintain/SKILL.md`.

**Why.** A green run is currently compatible with every bug above. The prose rules are the ones that failed.

**Smallest fix.** Add one test module that fails on today's tree for items 2, 4, 5, and 7, and a CI step that fails if the send paths in item 3 or a new X profile literal appear. Pin the two actions to a commit. One Python version is enough until a second version is actually needed.

**Size.** M. **Engineering.** The behavior tests are **upstream-worthy** where the bug is shared. The send-path check is **fork-only**.

### 11. An empty timezone is UTC for the thank-you date and Adelaide for unfollows

**Evidence.** `owner_zone("")` returns UTC (`x_neighbours.py:2222`). `unfollow_zone("")` returns `Australia/Adelaide` (`x_neighbours.py:2550`). `count_row_from_snapshot` and `content_analytics.py` also use `Australia/Adelaide`. `config.example.json` leaves `timezone` empty. Upstream has no `Australia/Adelaide` string.

**Why.** One empty setting means two zones. The thank-you date and the unfollow groups can name different days. Adelaide as a default is a choice about who the fork is for. Two defaults at once is not.

**Smallest fix.** Use `owner_zone` for unfollows, snapshot dates, and the analytics week. Keep Adelaide only if `timezone` is set to it, or if one named default is chosen and used everywhere.

**Size.** S. **Engineering** for the split. **Product decision** for which zone is the default. **Fork-only.**

### 12. The types `replied-to` and `quote` score as nothing

**Evidence.** Type `replied_to` produces 1 listed reply and a score of 3. Type `replied-to` produces 0 and 0. Type `quoted` produces 1 listed quote and a score of 3. Type `quote` produces 0 and 0. `is_original_post` normalizes hyphens and accepts both quote names. `referenced_ids` compares the raw type (`x_neighbours.py:903`). That function is identical on upstream, and the upstream copy also does not normalize.

**Why.** The same file already knows the aliases. A payload that uses the other spelling drops the reply or the quote and scores it as 0. The runbook's own spelling is the underscored form, so a careful save avoids this. A renamed tool payload does not.

**Smallest fix.** Normalize the type once, with the same aliases `is_original_post` already uses, and call that from `referenced_ids`. Test the four spellings.

**Size.** S. **Engineering.** **Upstream-worthy.**

### 13. A post with no author id is stored as the owner's

**Evidence.** A `posts_*.json` row with no `author_id`, plus a likes file for that id, is stored on `data.posts` and gives the liker 1 point. The loader uses `author_id` defaulting to `self.me` at `x_neighbours.py:482`.

**Why.** The posts files are the owner's timeline, so a normal save has an author id. A row that lost the field is still scored, and its likers enter the ranking. An unknown author becomes the owner.

**Smallest fix.** Skip a post with no `author_id` and add a note. Test that the liker does not score.

**Size.** S. **Engineering.** **Upstream-worthy** if upstream's loader still defaults a missing author to the owner. Confirm that line before porting.

### 14. `save_raw.py` prints the page meta

**Evidence.** `save_raw.py:49` prints `data.get("meta")`. A run of the script on a one-post page printed the `next_token` field and its value on stdout. The runbook says not to paste API JSON into the chat. This print is how the token gets there. Upstream has `tests/test_save_raw.py`, which this tree does not.

**Why.** The page token is not a password. It is still a piece of the API response, and the runbook's rule is that the response stays on disk.

**Smallest fix.** Print the stem, the row count, and whether another page exists. Do not print `meta`.

**Size.** S. **Engineering.** **Proven on this fork.** Compare upstream's `save_raw.py` before porting.

### 15. `likes_truncated` and `Data.window` are unused by the report

**Evidence.** `likes_truncated` is assigned at `x_neighbours.py:470` and appended at `x_neighbours.py:524`. Nothing reads it. The truncation the report shows comes from `saved_read_notes`. `Data.window` is called from `tests/test_referenced.py` and not from the report path. `summary()` at `x_neighbours.py:1042` has no caller. A user with no `public_metrics` makes `summary()` return a line that says 0 followers and 0 posts, through `fmt_num` at `x_neighbours.py:393`. Upstream also writes `likes_truncated` and has no other reader in that tree.

**Why.** The list looks like the truncation feature. It is a second definition that the report does not use. `Data.window` can drift away from `build_activity` while its test stays green. `summary()` is the same shape of leftover. Its zero line is not on the report today, because nothing calls it.

**Smallest fix.** Delete `likes_truncated` and `summary()`. Point the referenced-post test at `build_activity`, then delete `Data.window` if nothing else calls it.

**Size.** S. **Engineering.** **Upstream-worthy** for the unread list. The `window` test is on this fork's tests.

## Second pass

These five were reproduced after the first list. Each says where it sits. Items 1 to 15 keep their numbers.

### 16. A stale latest file is noted only for people already in What's new

Sits after item 4.

**Evidence.** `saved_read_notes` is called with the What's new ids only (`x_neighbours.py:3290`). A liker whose `latest_` file is three days older, and contains only a reply, is not in What's new. The notes list was empty and the like total was 1. The same note does fire when that file contains an original, which is the case in `tests/test_saved_reads.py`. `skills/x-neighbours/SKILL.md` line 178 says a file from a previous day is stale and must be fetched again. `saved_read_notes` is not on upstream.

**Why.** The bot learns whom to refetch from that note. A liker with an old reply-only page was scored, and the note stays quiet, so a newer original on the next page is never requested.

**Smallest fix.** Pass the Flowers ids, not only the What's new ids. Test a liker whose latest file is old and has no original.

**Size.** S. **Engineering.** **Fork-only.**

### 17. The per-post section counts a like on a plain repost

Sits after item 5.

**Evidence.** A post whose text starts with `RT @` and has a `retweeted` reference. The header likes total was 0. With `--per-post`, the per-post line reported 1 like. `build_activity` skips `is_plain_repost` at `x_neighbours.py:2050`. `extra_sections` around `x_neighbours.py:3072` does not. Upstream has `extra_sections` and does not define `is_plain_repost`.

**Why.** The two sections of one report disagree. The runbook says a plain repost does not count. `--per-post` is off unless asked for, so this shows up only on that run.

**Smallest fix.** Skip `is_plain_repost` in `extra_sections`. Test the header and the per-post line on the same post.

**Size.** S. **Engineering.** **Fork-only.**

### 18. A repost counts as an original day in the analytics streak

Sits after item 8.

**Evidence.** `content_analytics.is_original` returns true for text that starts with `RT @`. A one-row export of that text produced a streak of 1 day, and the markdown said "Streak: 1 Adelaide days in a row with an original post." `classify_post` marks a post original when the text does not start with `@`. `x_neighbours.is_plain_repost` already rejects the `RT @` prefix. This module is not on upstream.

**Why.** The streak is the count of original posting days. A repost is not one.

**Smallest fix.** Use the same plain-repost rule before counting a day. Test that text.

**Size.** S. **Engineering.** **Fork-only.**

### 19. An unfollow with no username is reported as none

Sits after item 9.

**Evidence.** One snapshot user had an id and no username, and was absent from the next day's file. `unfollow_lines` printed "No unfollows in this stretch." A name is kept only when `username` is non-empty (`x_neighbours.py:2576`). When that person is the only departure, the group stays empty. This function is not on upstream.

**Why.** A missing name is not the same as nobody leaving.

**Smallest fix.** Count the id. Print the username when it exists, and "unknown" when it does not.

**Size.** S. **Engineering.** **Fork-only.**

### 20. Likes-only and replies-only pictures use the neighbours subtitle

Sits after item 11. The default report mode is both, so this is off the usual path.

**Evidence.** `main` passes `SUBTITLES["both"]` into `draw_circle` at `x_neighbours.py:3273`. A likes run and a replies run both passed "Top neighbours of the last 24 hours". `SUBTITLES["likes"]["day"]` is "Top likers of the last 24 hours". The replies entry is "Top repliers of the last 24 hours". Upstream hardcodes the same `"both"` key at `x_neighbours.py:2871`.

**Why.** The other mode strings are already in the table. The picture never reads them.

**Smallest fix.** Pass `SUBTITLES` for the report mode. Test likes and replies.

**Size.** S. **Engineering.** **Upstream-worthy.**

## Checked and clear

Invalid `likes_*.json` aborts the report. That path does not score the missing likers as a quiet zero.

`followers_welcome` already keeps `engaged_first` as `unknown` when the data folder is absent. Item 8 is the count beside that field.

The chat report shows five rows and puts the rest in the `more` JSON. That matches the runbook.

The fictional samples under `examples/` and `tests/fixtures/` are the account-shaped data in git, apart from the locations in item 1.

A `counts.csv` cell that contains `0` for following is a known zero. The "Now" line shows `0 following`. An empty cell stays off that line. That is the split the loader already makes.

A later pass repeated the missing-count cases, the avatar GET, the new-follower sentence, the depth-2 score, the blank analytics cells, the welcome count, and the fixed account URL. Those runs match items 1, 2, 3, 5, 6, and 8.
