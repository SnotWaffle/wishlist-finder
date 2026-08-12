#!/usr/bin/env python3
"""Find Reddit self-promo posts carrying a Steam store link and measure how many
of them earn "wishlist" comments — i.e. which subreddits actually convert."""

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import praw
import prawcore

SCRIPT_DIR = Path(__file__).parent
CONFIG_PATH = SCRIPT_DIR / "wishlist-finder-config.json"

# Reddit API credentials. Self-serve app registration closed in late 2025; new
# credentials require an approved Data API access request — see README.md.
# Once you have them, export before running:
#   export REDDIT_CLIENT_ID=...
#   export REDDIT_CLIENT_SECRET=...
#   export REDDIT_USER_AGENT="wishlist-finder/1.0 by u/yourusername"
CLIENT_ID = os.environ.get("REDDIT_CLIENT_ID", "YOUR_CLIENT_ID_HERE")
CLIENT_SECRET = os.environ.get("REDDIT_CLIENT_SECRET", "YOUR_CLIENT_SECRET_HERE")
USER_AGENT = os.environ.get("REDDIT_USER_AGENT", "wishlist-finder/1.0 by u/YOUR_USERNAME")

PLACEHOLDERS = {"YOUR_CLIENT_ID_HERE", "YOUR_CLIENT_SECRET_HERE"}

# Matches a Steam store page for a specific app, e.g. store.steampowered.com/app/1234567
STEAM_LINK_RE = re.compile(r"https?://(?:www\.)?store\.steampowered\.com/app/\d+[^\s\)\]\"'<>]*", re.I)
# "wishlist" as a substring also covers "wishlisted", "wishlists", "wishlisting"
WISHLIST_RE = re.compile(r"wishlist", re.I)


def log(message: str) -> None:
    """Progress goes to stderr so stdout stays clean."""
    print(message, file=sys.stderr, flush=True)


def find_steam_link(submission) -> str | None:
    """Return the first Steam store link found in the submission's url, title, or selftext."""
    for field in (submission.url or "", submission.title or "", submission.selftext or ""):
        match = STEAM_LINK_RE.search(field)
        if match:
            return match.group(0)
    return None


def scan_comments(submission, sample_chars: int) -> tuple[int, str]:
    """Count comments mentioning wishlist and return (count, first matching comment)."""
    submission.comments.replace_more(limit=0)
    mentions = 0
    sample = ""
    for comment in submission.comments.list():
        body = getattr(comment, "body", "") or ""
        if WISHLIST_RE.search(body):
            mentions += 1
            if not sample:
                flattened = " ".join(body.split())
                sample = flattened[:sample_chars]
    return mentions, sample


def search_subreddit(reddit, subreddit_name: str, search_term: str, limit: int, sample_chars: int) -> list[dict]:
    """Search one subreddit and return a row per submission carrying a real Steam store link."""
    rows = []
    subreddit = reddit.subreddit(subreddit_name)
    for submission in subreddit.search(search_term, sort="new", limit=limit):
        steam_link = find_steam_link(submission)
        if not steam_link:
            continue

        try:
            mentions, sample = scan_comments(submission, sample_chars)
        except Exception as exc:  # a single unreadable thread shouldn't kill the subreddit
            log(f"    ! could not read comments on {submission.id}: {exc}")
            continue

        created = datetime.fromtimestamp(submission.created_utc, tz=timezone.utc)
        rows.append(
            {
                "subreddit": subreddit_name,
                "title": submission.title,
                "url": f"https://www.reddit.com{submission.permalink}",
                "steam_link": steam_link,
                "score": submission.score,
                "num_comments": submission.num_comments,
                "wishlist_mentions": mentions,
                "sample_wishlist_comment": sample,
                "created_utc": created.strftime("%Y-%m-%d %H:%M:%S"),
            }
        )

        if mentions:
            log(f"    HIT  {mentions:>3} wishlist mention(s) — {submission.title[:70]}")

    return rows


def print_summary(rows: list[dict], subreddits: list[str]) -> None:
    """Per-subreddit post count and % of posts with at least one wishlist comment."""
    stats = {name: {"posts": 0, "converted": 0} for name in subreddits}
    for row in rows:
        entry = stats.setdefault(row["subreddit"], {"posts": 0, "converted": 0})
        entry["posts"] += 1
        if row["wishlist_mentions"] > 0:
            entry["converted"] += 1

    ranked = sorted(
        stats.items(),
        key=lambda item: (item[1]["converted"] / item[1]["posts"] if item[1]["posts"] else -1.0),
        reverse=True,
    )

    log("")
    log("=" * 62)
    log("CONVERSION SUMMARY — % of Steam-link posts with a wishlist comment")
    log("=" * 62)
    log(f"{'subreddit':<22}{'posts':>8}{'converted':>12}{'rate':>10}")
    log("-" * 62)
    for name, entry in ranked:
        if entry["posts"] == 0:
            log(f"{name:<22}{0:>8}{'-':>12}{'n/a':>10}")
            continue
        rate = entry["converted"] / entry["posts"] * 100
        log(f"{name:<22}{entry['posts']:>8}{entry['converted']:>12}{rate:>9.1f}%")
    log("-" * 62)

    total_posts = sum(e["posts"] for e in stats.values())
    total_converted = sum(e["converted"] for e in stats.values())
    overall = total_converted / total_posts * 100 if total_posts else 0.0
    log(f"{'TOTAL':<22}{total_posts:>8}{total_converted:>12}{overall:>9.1f}%")


def main():
    config = json.loads(CONFIG_PATH.read_text())

    parser = argparse.ArgumentParser(
        description="Find Reddit posts with Steam store links and count wishlist comments."
    )
    parser.add_argument("--subreddits", help="Comma-separated subreddit list (overrides config)")
    parser.add_argument("--limit", type=int, help="Max search results per subreddit")
    parser.add_argument("--search-term", help="Search term used against each subreddit")
    parser.add_argument("--output", help="CSV output path (relative paths resolve to the tool folder)")
    parser.add_argument("--delay", type=float, help="Seconds to wait between subreddit searches")
    args = parser.parse_args()

    subreddits = (
        [s.strip() for s in args.subreddits.split(",") if s.strip()]
        if args.subreddits
        else config["subreddits"]
    )
    limit = args.limit or config["result_limit"]
    search_term = args.search_term or config["search_term"]
    delay = args.delay if args.delay is not None else config["delay_seconds"]
    sample_chars = config["sample_comment_chars"]

    output_path = Path(args.output or config["output_csv"])
    if not output_path.is_absolute():
        output_path = SCRIPT_DIR / output_path

    if CLIENT_ID in PLACEHOLDERS or CLIENT_SECRET in PLACEHOLDERS:
        raise SystemExit(
            "Reddit credentials not set. API access now requires approval (see README.md); "
            "once granted, export REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, and REDDIT_USER_AGENT."
        )

    reddit = praw.Reddit(
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        user_agent=USER_AGENT,
    )
    reddit.read_only = True

    log(f"Searching {len(subreddits)} subreddit(s) for '{search_term}' (up to {limit} results each)")
    log("")

    all_rows: list[dict] = []
    for index, name in enumerate(subreddits, start=1):
        log(f"[{index}/{len(subreddits)}] r/{name} ...")
        try:
            rows = search_subreddit(reddit, name, search_term, limit, sample_chars)
        except prawcore.exceptions.PrawcoreException as exc:
            log(f"    ! skipping r/{name}: {exc}")
        except Exception as exc:
            log(f"    ! skipping r/{name}: {exc}")
        else:
            hits = sum(1 for r in rows if r["wishlist_mentions"] > 0)
            log(f"    {len(rows)} Steam-link post(s), {hits} with wishlist comments")
            all_rows.extend(rows)

        if index < len(subreddits):
            time.sleep(delay)

    fieldnames = [
        "subreddit",
        "title",
        "url",
        "steam_link",
        "score",
        "num_comments",
        "wishlist_mentions",
        "sample_wishlist_comment",
        "created_utc",
    ]
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    log("")
    log(f"Wrote {len(all_rows)} row(s) to {output_path}")
    print_summary(all_rows, subreddits)


if __name__ == "__main__":
    main()
