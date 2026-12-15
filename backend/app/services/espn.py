"""Player ingestion from ESPN's public site API.

Fetches every NBA and NFL team roster, keeps players that have a college on
record, enriches each college with colors + conference, and upserts the
result into the `players` collection keyed by `espn_id`.
"""

import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from pymongo import UpdateOne

from app.config import get_settings
from app.db import ensure_indexes, ensure_indexes_once, get_players_collection
from app.services import invalidate_college_cache
from app.services.popularity import fetch_depth_ranks, popularity_fields

logger = logging.getLogger(__name__)
from app.observability import traced  # observability

BASE_URL = "https://site.api.espn.com/apis/site/v2/sports"

LEAGUES = {
    "NBA": "basketball/nba",
    "NFL": "football/nfl",
}

# College team lookups. A school's conference can differ by sport (Davidson
# plays Pioneer League football but Atlantic 10 basketball), so each league
# prefers the conference of its own college sport.
COLLEGE_SPORTS = {
    "NFL": "football/college-football",
    "NBA": "basketball/mens-college-basketball",
}

# NFL roster groups that are not part of the active roster
SKIPPED_NFL_GROUPS = {"practiceSquad"}

# Players are considered stale and re-synced after this long
SYNC_MAX_AGE = timedelta(days=7)

# After a failed staleness check (e.g. Mongo unreachable at boot), retry
# sooner than the regular interval.
SYNC_RETRY_AFTER_ERROR = timedelta(minutes=5)

# A sync that returns fewer than this share of the previously active ESPN
# players is treated as partial: players missing from it are NOT retired.
MIN_COMPLETE_SYNC_RATIO = 0.8

# Only one sync may run at a time in this process (startup sync, the
# periodic check and a manual script call all go through sync_players).
_sync_lock = threading.Lock()

# Last-known sync status, reported by the /ready endpoint.
sync_state = {
    "running": False,
    "last_started_at": None,
    "last_finished_at": None,
    "last_error": None,
    "last_player_count": None,
}


class SyncInProgressError(RuntimeError):
    """Raised when sync_players is called while another sync is running."""

# Named colors used to turn ESPN hex values into readable hints
NAMED_COLORS = {
    "Black": (0, 0, 0),
    "White": (255, 255, 255),
    "Gray": (128, 128, 128),
    "Silver": (192, 192, 192),
    "Red": (220, 20, 30),
    "Crimson": (158, 27, 50),
    "Maroon": (110, 20, 40),
    "Orange": (255, 120, 0),
    "Burnt Orange": (191, 87, 0),
    "Gold": (200, 160, 50),
    "Yellow": (255, 210, 0),
    "Green": (0, 128, 60),
    "Dark Green": (0, 70, 40),
    "Navy": (0, 34, 85),
    "Royal Blue": (0, 60, 160),
    "Light Blue": (100, 170, 230),
    "Purple": (80, 40, 130),
    "Brown": (100, 60, 30),
    "Teal": (0, 128, 128),
}


def _get_json(url: str, retries: int = 2, timeout: Optional[float] = None) -> Optional[dict]:
    """GET a JSON document, returning None on 404 or repeated failure.

    Every attempt has a socket timeout (ESPN_TIMEOUT_SECONDS, default 10 s),
    so a hung ESPN connection can't stall the sync indefinitely. Client
    errors other than 429 aren't retried since they won't change.
    """
    timeout = timeout or get_settings().espn_timeout_seconds
    req = urllib.request.Request(url, headers={"User-Agent": "WhereDid/0.1"})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if 400 <= e.code < 500 and e.code != 429:
                logger.warning("ESPN request failed", extra={"url": url, "status": e.code})
                return None
        except (OSError, http.client.HTTPException, ValueError):
            # OSError covers URLError, timeouts and connection resets;
            # ValueError covers bad JSON / bad UTF-8.
            pass
        if attempt < retries:
            time.sleep(0.5 * (attempt + 1))
    logger.warning("ESPN request gave up after %d attempts", retries + 1, extra={"url": url})
    return None


def _color_name(hex_value: Optional[str]) -> Optional[str]:
    """Map a hex color like 'e00122' to the nearest named color."""
    if not hex_value or not re.fullmatch(r"[0-9a-fA-F]{6}", hex_value):
        return None
    rgb = tuple(int(hex_value[i:i + 2], 16) for i in (0, 2, 4))
    return min(
        NAMED_COLORS,
        key=lambda name: sum((a - b) ** 2 for a, b in zip(rgb, NAMED_COLORS[name])),
    )


def _parse_conference(standing_summary: Optional[str]) -> Optional[str]:
    """'1st in SEC - East' -> 'SEC'"""
    if not standing_summary or " in " not in standing_summary:
        return None
    conference = standing_summary.split(" in ", 1)[1]
    return conference.split(" - ")[0].strip() or None


@traced("espn.fetch_team_ids", root=False)  # observability
def fetch_team_ids(league: str) -> list:
    data = _get_json(f"{BASE_URL}/{LEAGUES[league]}/teams") or {}
    teams = data.get("sports", [{}])[0].get("leagues", [{}])[0].get("teams", [])
    return [t["team"]["id"] for t in teams]


def fetch_roster(league: str, team_id: str) -> Optional[list]:
    """Return raw athlete dicts (with team name attached) for one team.

    Returns None if the roster couldn't be fetched, so the sync knows it is
    incomplete (as opposed to [] for a team that really has no athletes).
    Athletes get `_depth_unknown` when the team's depth chart failed, so
    their stored depth rank is reused instead of treating them as backups.
    """
    data = _get_json(f"{BASE_URL}/{LEAGUES[league]}/teams/{team_id}/roster")
    if not data:
        return None

    team_name = data.get("team", {}).get("displayName")
    athletes = []
    for entry in data.get("athletes", []):
        # NBA rosters are a flat list; NFL rosters are grouped by unit
        if "items" in entry:
            if entry.get("position") in SKIPPED_NFL_GROUPS:
                continue
            athletes.extend(entry["items"])
        else:
            athletes.append(entry)

    # Depth chart rank feeds the popularity score (starter vs backup)
    ranks = fetch_depth_ranks(_get_json, BASE_URL, LEAGUES[league], team_id)
    if ranks is None:
        logger.warning("Depth chart unavailable; keeping stored depth ranks",
                       extra={"league": league, "team_id": team_id})
    for a in athletes:
        a["_team_name"] = team_name
        if ranks is None:
            a["_depth_unknown"] = True
        elif str(a.get("id")) in ranks:
            a["_depth_rank"] = ranks[str(a.get("id"))]
    return athletes


def _apply_stored_depth_ranks(coll, athletes: list) -> None:
    """For athletes whose team depth chart failed to load, reuse the
    depth_rank stored from the last good sync (None for new players)."""
    unknown = [a for a in athletes if a.pop("_depth_unknown", False)]
    if not unknown:
        return
    stored = {
        doc["espn_id"]: doc.get("depth_rank")
        for doc in coll.find(
            {"espn_id": {"$in": [a["id"] for a in unknown]}},
            {"espn_id": 1, "depth_rank": 1},
        )
    }
    for a in unknown:
        if stored.get(a["id"]) is not None:
            a["_depth_rank"] = stored[a["id"]]


def fetch_college(college_id: str) -> dict:
    """Colors and per-league conference for a college."""
    info = {"colors_hex": [], "conferences": {}, "display_name": None}
    for league, sport in COLLEGE_SPORTS.items():
        data = _get_json(f"{BASE_URL}/{sport}/teams/{college_id}")
        team = (data or {}).get("team")
        if not team:
            continue
        if not info["colors_hex"]:
            info["colors_hex"] = [c for c in (team.get("color"), team.get("alternateColor")) if c]
        info["display_name"] = info["display_name"] or team.get("displayName")
        info["conferences"][league] = _parse_conference(team.get("standingSummary"))
    return info


def _build_player(athlete: dict, league: str, college_info: dict) -> dict:
    college = athlete["college"]
    color_names = []
    for hex_value in college_info.get("colors_hex", []):
        name = _color_name(hex_value)
        if name and name not in color_names:
            color_names.append(name)

    conferences = college_info.get("conferences", {})
    other_league = next(l for l in COLLEGE_SPORTS if l != league)
    conference = conferences.get(league) or conferences.get(other_league)

    aliases = {
        college.get("name"),
        college.get("shortName"),
        college.get("abbrev"),
        college_info.get("display_name"),
    }

    player = {
        "espn_id": athlete["id"],
        "source": "espn",
        "name": athlete.get("displayName") or athlete.get("fullName"),
        "league": league,
        "team": athlete.get("_team_name"),
        "position": (athlete.get("position") or {}).get("abbreviation"),
        "experience": (athlete.get("experience") or {}).get("years", 0),
        "image_url": (athlete.get("headshot") or {}).get("href", ""),
        "college": college.get("name"),
        "college_espn_id": college.get("id"),
        "college_aliases": sorted(a for a in aliases if a),
        "college_mascot": college.get("mascot"),
        "college_colors": " and ".join(color_names) or None,
        "college_colors_hex": college_info.get("colors_hex", []),
        "college_conference": conference,
        "college_logo": ((college.get("logos") or [{}])[0]).get("href"),
        "updated_at": datetime.now(timezone.utc),
    }
    player.update(popularity_fields(athlete, league))
    return player


@traced("espn.sync_players")  # observability
def sync_players(leagues: Optional[list] = None, log: Optional[Callable[[str], None]] = None) -> int:
    """Fetch rosters from ESPN and upsert players. Returns players written.

    Raises SyncInProgressError if another sync is already running in this
    process. Updates `sync_state` either way it finishes.
    """
    if not _sync_lock.acquire(blocking=False):
        raise SyncInProgressError("An ESPN sync is already running")
    log = log or logger.info
    started = time.monotonic()
    sync_state.update(running=True, last_started_at=datetime.now(timezone.utc))
    try:
        count = _sync_players(leagues, log)
    except Exception as exc:
        sync_state["last_error"] = str(exc) or type(exc).__name__
        raise
    else:
        sync_state.update(last_error=None, last_player_count=count)
        logger.info(
            "ESPN sync finished",
            extra={"players": count, "duration_s": round(time.monotonic() - started, 1)},
        )
        return count
    finally:
        sync_state.update(running=False, last_finished_at=datetime.now(timezone.utc))
        _sync_lock.release()


def is_sync_running() -> bool:
    return _sync_lock.locked()


def _sync_players(leagues: Optional[list], log: Callable[[str], None]) -> int:
    leagues = leagues or list(LEAGUES)
    # Problems that make this sync partial; retiring is skipped if any
    incomplete = []

    with ThreadPoolExecutor(max_workers=16) as pool:
        jobs = []
        for league in leagues:
            team_ids = fetch_team_ids(league)
            if not team_ids:
                incomplete.append(f"{league}: team list unavailable")
            log(f"{league}: fetching {len(team_ids)} rosters")
            jobs += [(league, pool.submit(fetch_roster, league, tid)) for tid in team_ids]

        athletes = []
        failed_rosters = 0
        for league, job in jobs:
            roster = job.result()
            if roster is None:
                failed_rosters += 1
                continue
            athletes += [(league, a) for a in roster if (a.get("college") or {}).get("id")]
        if failed_rosters:
            incomplete.append(f"{failed_rosters} roster(s) failed to load")

        college_ids = sorted({a["college"]["id"] for _, a in athletes})
        log(f"Fetching details for {len(college_ids)} colleges")
        colleges = dict(zip(college_ids, pool.map(fetch_college, college_ids)))

    if not athletes:
        raise Exception("ESPN returned no players; check network access")

    coll = get_players_collection()
    _apply_stored_depth_ranks(coll, [a for _, a in athletes])
    players = [_build_player(a, league, colleges[a["college"]["id"]]) for league, a in athletes]

    # Measured before the upsert: how many ESPN players were active
    league_filter = {"source": "espn", "league": {"$in": leagues}}
    previously_active = coll.count_documents({**league_filter, "active": {"$ne": False}})

    # The unique espn_id index must exist before upserting, or two
    # concurrent writers could create duplicate players
    ensure_indexes()
    sync_id = datetime.now(timezone.utc).isoformat()
    for p in players:
        p["active"] = True
        p["last_sync_id"] = sync_id
    coll.bulk_write([
        UpdateOne({"espn_id": p["espn_id"]}, {"$set": p}, upsert=True) for p in players
    ], ordered=False)

    retire_players_not_in_sync(coll, league_filter, sync_id, len(players),
                               previously_active, incomplete, log)

    # Drop hand-seeded sample players now that real data is available
    removed = coll.delete_many({"source": {"$ne": "espn"}}).deleted_count
    log(f"Synced {len(players)} players from ESPN (removed {removed} sample players)")

    # Mascot-mode's cached "all colleges" grouping is now stale
    invalidate_college_cache()

    return len(players)


def retire_players_not_in_sync(coll, league_filter: dict, sync_id: str, synced: int,
                               previously_active: int, incomplete: list,
                               log: Callable[[str], None]) -> int:
    """Flag ESPN players missing from this sync (retired, cut, released) as
    `active: false` so they stop being picked. Returns how many were flagged.

    Players are flagged rather than deleted because daily_challenges stores
    player ids, and a past daily's player must still resolve. Nothing is
    flagged after a partial sync (a roster/team list failed to load, or the
    player count dropped by more than MIN_COMPLETE_SYNC_RATIO), since then
    "missing" may only mean "not fetched".
    """
    if previously_active and synced < previously_active * MIN_COMPLETE_SYNC_RATIO:
        incomplete = incomplete + [
            f"only {synced} players vs {previously_active} previously active"
        ]
    if incomplete:
        logger.warning("Partial ESPN sync; not retiring missing players",
                       extra={"reasons": incomplete})
        log(f"Partial sync ({'; '.join(incomplete)}); kept missing players active")
        return 0
    retired = coll.update_many(
        {**league_filter, "last_sync_id": {"$ne": sync_id}, "active": {"$ne": False}},
        {"$set": {"active": False}},
    ).modified_count
    if retired:
        log(f"Marked {retired} players no longer on a roster as inactive")
    return retired


def last_synced_at() -> Optional[datetime]:
    """updated_at of the newest ESPN player (UTC), or None if there are none."""
    newest = get_players_collection().find_one(
        {"source": "espn"}, sort=[("updated_at", -1)], projection={"updated_at": 1}
    )
    if not newest or not newest.get("updated_at"):
        return None
    updated = newest["updated_at"]
    # Records written before the switch to tz-aware times, or read by a
    # client without tz_aware=True, come back naive; Mongo stores UTC.
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return updated


def needs_sync() -> bool:
    """True when there is no ESPN data yet or it is older than SYNC_MAX_AGE."""
    updated = last_synced_at()
    return updated is None or datetime.now(timezone.utc) - updated > SYNC_MAX_AGE


def sync_if_needed() -> bool:
    """Run a sync if the data is missing or stale. Never raises.

    Returns False if the check or the sync failed (so the caller can retry
    sooner), True otherwise (including "nothing to do").
    """
    try:
        if not needs_sync():
            return True
        logger.info("Player data is missing or stale; starting ESPN sync")
        sync_players()
        return True
    except SyncInProgressError:
        logger.info("ESPN sync already running; skipping this check")
        return True
    except Exception:
        logger.exception("ESPN player sync failed")
        return False


def sync_loop(stop: threading.Event, interval: timedelta, sync: bool = True) -> None:
    """Background maintenance loop, run in a thread from main.py.

    Each pass first makes sure the MongoDB indexes exist (retried until it
    succeeds, so the unique (kind, date) index on daily_challenges is
    created even if Mongo was down at boot), then, when `sync` is true,
    syncs ESPN data if it is missing or stale. Repeats every `interval`
    until `stop` is set; after a failure it retries after
    SYNC_RETRY_AFTER_ERROR instead. With `sync` false the loop ends once
    the indexes exist.

    This is what keeps an always-on container's rosters fresh: without it
    the sync would only ever run at process start.
    """
    while not stop.is_set():
        indexes_ok = ensure_indexes_once()
        ok = sync_if_needed() if sync else True
        if interval.total_seconds() <= 0 or (indexes_ok and not sync):
            return
        wait = interval if ok and indexes_ok else min(interval, SYNC_RETRY_AFTER_ERROR)
        stop.wait(wait.total_seconds())
