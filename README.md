# Wishlist Finder

Finds Reddit posts where an indie dev shared their own Steam store link, then measures how many of those posts actually earned "wishlist" comments — so you can tell which subreddits convert self-promo into wishlists instead of just eating the post. Writes a CSV of every matching post and prints a per-subreddit conversion table.

What it does, per subreddit:

1. Runs a site search for `steampowered.com`, sorted by new, up to 100 results.
2. Confirms each hit really contains a Steam store page link (`store.steampowered.com/app/<id>`) in its url, title, or selftext — search-result and hub links are discarded.
3. Loads the full comment tree (`replace_more(limit=0)`) and counts comments matching `wishlist` (case-insensitive, so `wishlisted` / `wishlisting` count too).
4. Sleeps 1 second before the next subreddit, and swallows per-subreddit failures so one bad subreddit doesn't kill the run.

## Prerequisites

- Python 3.10+
- A Reddit account
- Approved Reddit Data API credentials (**no longer self-serve** — see below)

## Setup

Create the venv and install PRAW:

```bash
cd wishlist-finder
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

### Getting API credentials

Reddit closed self-service app registration (the old `reddit.com/prefs/apps` flow) in
late 2025. New Data API credentials now require prior approval through a request form
linked from Reddit's [Developer Platform & Accessing Reddit Data](https://support.reddithelp.com/hc/en-us/articles/14945211791892-Developer-Platform-Accessing-Reddit-Data)
help article. Approved non-commercial use gets a free tier (~100 queries/min), which a
full run of this tool fits comfortably.

Expect the approval queue to be slow. Credentials issued before the change were grandfathered and still
work. Note that Reddit's Devvit platform is **not** an alternative path for this tool —
Devvit apps run inside Reddit and can't export data to an external pipeline.

Once you have a `client_id` and `client_secret`, export them before running — the
script reads them from env vars and refuses to start on the placeholder values:

```bash
export REDDIT_CLIENT_ID="your_client_id"
export REDDIT_CLIENT_SECRET="your_client_secret"
export REDDIT_USER_AGENT="wishlist-finder/1.0 by u/yourusername"
```

### Configuration

`wishlist-finder-config.json`:

| Key | Default | Description |
|-----|---------|-------------|
| `subreddits` | 11 indie/gamedev subs | Subreddits to search, in order |
| `search_term` | `steampowered.com` | Term passed to Reddit's site search |
| `result_limit` | `100` | Max search results per subreddit |
| `delay_seconds` | `1` | Pause between subreddit searches (rate limiting) |
| `output_csv` | `wishlist_results.csv` | Output path; relative paths resolve to the tool folder |
| `sample_comment_chars` | `200` | Truncation length for the sample wishlist comment |

## Usage

Run with the defaults:

```bash
./venv/bin/python wishlist_finder.py
```

Narrow the run while testing (fewer subs, fewer results):

```bash
./venv/bin/python wishlist_finder.py --subreddits playmygame,IndieDev --limit 20
```

| Parameter | Overrides | Description |
|-----------|-----------|-------------|
| `--subreddits` | `subreddits` | Comma-separated subreddit names |
| `--limit` | `result_limit` | Max search results per subreddit |
| `--search-term` | `search_term` | Search term used against each subreddit |
| `--output` | `output_csv` | CSV output path |
| `--delay` | `delay_seconds` | Seconds between subreddit searches |

CSV columns: `subreddit`, `title`, `url`, `steam_link`, `score`, `num_comments`, `wishlist_mentions`, `sample_wishlist_comment`, `created_utc`.

Progress, hits, and the summary table go to **stderr**; the CSV is the machine-readable output. To keep a log:

```bash
./venv/bin/python wishlist_finder.py 2> run.log
```

## Notes / limitations

- Reddit's site search only reaches indexed posts, and `result_limit` caps the listing at 100 per subreddit — this is a sample, not an exhaustive crawl. Treat the rates as comparative, not absolute.
- A full comment-tree fetch happens per matching post, so a big subreddit run takes minutes. PRAW handles the API rate limit itself; `delay_seconds` is extra headroom.
- `wishlist_mentions` counts comments, not distinct commenters, and includes the OP's own replies (devs often say "wishlist here" in a comment). Skim `sample_wishlist_comment` before trusting a high count.
- Subreddits that return 0 posts (private, banned, or search-disabled) show as `n/a` in the summary rather than 0%.
- `created_utc` is written as a human-readable UTC timestamp (`YYYY-MM-DD HH:MM:SS`), not a raw epoch.
- Gitignored: `venv/`, `__pycache__/`, and all `.csv` output including `wishlist_results.csv`.
