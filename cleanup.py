#!/usr/bin/env python3
"""Clean up failed imports from Sonarr and Radarr.

Finds downloads that completed but failed to import, removes them from the
download client, adds them to the blocklist, and triggers a new search.

Configuration via environment variables or CLI args:
  SONARR_URL, SONARR_APIKEY, RADARR_URL, RADARR_APIKEY

Examples:
  python cleanup.py              # Dry-run: show queue and what would be cleaned
  python cleanup.py clean        # Actually clean failed imports
  python cleanup.py clean --min-age 30  # Clean items older than 30 minutes
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone
from typing import Any

import requests

API_VERSION = "v3"


# =============================================================================
# API Helpers
# =============================================================================

def api_url(base: str, endpoint: str) -> str:
    return f"{base.rstrip('/')}/api/{API_VERSION}/{endpoint.lstrip('/')}"


def api_get(url: str, api_key: str, params: dict | None = None, timeout: float = 10.0) -> Any:
    try:
        r = requests.get(url, headers={"X-Api-Key": api_key}, params=params, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"  ERROR: {e}")
        return None


def api_delete(url: str, api_key: str, params: dict | None = None, timeout: float = 10.0) -> tuple[bool, str]:
    try:
        r = requests.delete(url, headers={"X-Api-Key": api_key}, params=params, timeout=timeout)
        r.raise_for_status()
        return True, "OK"
    except Exception as e:
        return False, str(e)


def api_post(url: str, api_key: str, payload: dict, timeout: float = 10.0) -> tuple[bool, str]:
    try:
        r = requests.post(url, headers={"X-Api-Key": api_key}, json=payload, timeout=timeout)
        r.raise_for_status()
        return True, "OK"
    except Exception as e:
        return False, str(e)


# =============================================================================
# Utilities
# =============================================================================

def parse_datetime(dt_str: str) -> datetime | None:
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def get_age_minutes(item: dict) -> float | None:
    added = parse_datetime(item.get("added", ""))
    if not added:
        return None
    if added.tzinfo is None:
        added = added.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - added).total_seconds() / 60.0


def get_title(item: dict) -> str:
    return item.get("title") or item.get("movieTitle") or item.get("seriesTitle") or "<unknown>"


def get_error_summary(item: dict) -> str:
    for msg in item.get("statusMessages") or []:
        for m in msg.get("messages") or []:
            return m[:70] + "..." if len(m) > 70 else m
    return ""


# =============================================================================
# Queue & Failed Imports
# =============================================================================

def fetch_queue(base_url: str, api_key: str, timeout: float = 10.0) -> list[dict]:
    data = api_get(
        api_url(base_url, "queue"),
        api_key,
        params={"page": 1, "pageSize": 200, "includeUnknownSeriesItems": "true", "includeUnknownMovieItems": "true"},
        timeout=timeout,
    )
    return data.get("records", []) if isinstance(data, dict) else (data or [])


def filter_failed_imports(items: list[dict]) -> list[dict]:
    failed = []
    for item in items:
        status = (item.get("status") or "").lower()
        state = (item.get("trackedDownloadState") or "").lower()
        tracked = (item.get("trackedDownloadStatus") or "").lower()
        
        is_done = status == "completed" or state in ("importpending", "importblocked", "importfailed")
        has_issue = tracked in ("warning", "error") or state in ("importblocked", "importfailed")
        
        if is_done and has_issue:
            failed.append(item)
    return failed


def print_queue(label: str, items: list[dict]) -> None:
    if not items:
        print(f"{label} Queue: empty")
        return
    
    print(f"{label} Queue ({len(items)} items):")
    for item in items:
        title = get_title(item)
        status = item.get("status") or "-"
        timeleft = item.get("timeleft") or ""
        pct_str = ""
        if item.get("size") and item.get("sizeleft") is not None:
            pct = 100 * (1 - item["sizeleft"] / item["size"])
            pct_str = f" | {pct:.0f}%"
        time_str = f" | {timeleft}" if timeleft else ""
        print(f"  - {title} | {status}{pct_str}{time_str}")


# =============================================================================
# Cleanup Actions
# =============================================================================

def remove_and_blocklist(base_url: str, api_key: str, item_id: int, timeout: float = 10.0) -> tuple[bool, str]:
    return api_delete(
        api_url(base_url, f"queue/{item_id}"),
        api_key,
        params={"removeFromClient": "true", "blocklist": "true"},
        timeout=timeout,
    )


def trigger_search(base_url: str, api_key: str, item: dict, timeout: float = 10.0) -> tuple[bool, str]:
    # Collect episode IDs (Sonarr)
    episode_ids = []
    for ep in item.get("episodes") or []:
        if ep.get("id"):
            episode_ids.append(ep["id"])
    if isinstance(item.get("episode"), dict) and item["episode"].get("id"):
        episode_ids.append(item["episode"]["id"])
    if item.get("episodeId"):
        episode_ids.append(item["episodeId"])
    
    # Get movie ID (Radarr)
    movie_id = None
    if isinstance(item.get("movie"), dict) and item["movie"].get("id"):
        movie_id = item["movie"]["id"]
    elif item.get("movieId"):
        movie_id = item["movieId"]
    
    if episode_ids:
        return api_post(api_url(base_url, "command"), api_key,
                        {"name": "EpisodeSearch", "episodeIds": list(set(episode_ids))}, timeout)
    elif movie_id:
        return api_post(api_url(base_url, "command"), api_key,
                        {"name": "MoviesSearch", "movieIds": [movie_id]}, timeout)
    return False, "No episode/movie ID found"


# =============================================================================
# Main Processing
# =============================================================================

def process_service(label: str, base_url: str, api_key: str, min_age: int,
                    do_clean: bool, timeout: float = 10.0) -> int:
    print(f"\n{'='*60}")
    print(f"{label}")
    print("=" * 60)
    
    # Fetch and display queue
    queue = fetch_queue(base_url, api_key, timeout)
    print_queue(label, queue)
    
    # Find failed imports
    failed = filter_failed_imports(queue)
    
    if not failed:
        print(f"\nNo failed imports.")
        return 0
    
    # Filter by age
    old_items = [(item, get_age_minutes(item)) for item in failed]
    old_items = [(item, age) for item, age in old_items if age is None or age >= min_age]
    
    if not old_items:
        print(f"\nNo failed imports older than {min_age} minutes.")
        return 0
    
    print(f"\nFailed imports older than {min_age} min ({len(old_items)}):\n")
    
    cleaned = 0
    for item, age in old_items:
        title = get_title(item)
        age_str = f"{age:.0f}m" if age else "?"
        error = get_error_summary(item)
        
        if do_clean:
            print(f"  [{age_str}] {title}")
            
            item_id = item.get("id")
            if not item_id:
                print("       ✗ No item ID, skipping")
                continue
            
            ok, msg = remove_and_blocklist(base_url, api_key, item_id, timeout)
            if not ok:
                print(f"       ✗ Remove failed: {msg}")
                continue
            print("       ✓ Removed + blocklisted")
            
            ok, msg = trigger_search(base_url, api_key, item, timeout)
            if ok:
                print("       ✓ Search triggered")
            else:
                print(f"       ⚠ Search failed: {msg}")
            cleaned += 1
        else:
            print(f"  [{age_str}] {title}")
            if error:
                print(f"          {error}")
    
    if not do_clean:
        print(f"\nRun 'clean' command to remove these items.")
    
    return cleaned


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Clean up failed imports from Sonarr/Radarr",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Without 'clean' command, shows queue and what would be cleaned (dry-run).",
    )
    p.add_argument("command", nargs="?", choices=["clean"], help="Use 'clean' to actually remove items")
    p.add_argument("--sonarr-url", default=os.environ.get("SONARR_URL"))
    p.add_argument("--sonarr-api-key", default=os.environ.get("SONARR_APIKEY"))
    p.add_argument("--radarr-url", default=os.environ.get("RADARR_URL"))
    p.add_argument("--radarr-api-key", default=os.environ.get("RADARR_APIKEY"))
    p.add_argument("--min-age", type=int, default=15, metavar="MIN",
                   help="Minimum age in minutes (default: 15)")
    p.add_argument("--timeout", type=float, default=10.0, help=argparse.SUPPRESS)
    return p.parse_args()


def main() -> int:
    args = parse_args()
    do_clean = args.command == "clean"
    
    if not args.sonarr_url and not args.radarr_url:
        print("Error: No Sonarr or Radarr URL configured.")
        print("Set SONARR_URL/RADARR_URL environment variables or use --sonarr-url/--radarr-url")
        return 2
    
    total = 0
    
    if args.sonarr_url:
        if not args.sonarr_api_key:
            print("Warning: Sonarr URL set but no API key provided")
        total += process_service("Sonarr", args.sonarr_url, args.sonarr_api_key or "",
                                 args.min_age, do_clean, args.timeout)
    
    if args.radarr_url:
        if not args.radarr_api_key:
            print("Warning: Radarr URL set but no API key provided")
        total += process_service("Radarr", args.radarr_url, args.radarr_api_key or "",
                                 args.min_age, do_clean, args.timeout)
    
    if do_clean:
        print(f"\nCleaned {total} item(s)")
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
