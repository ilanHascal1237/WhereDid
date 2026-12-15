"""Player popularity ("would a casual fan know this person?") and fame-aware
player selection.

Scoring happens at ESPN sync time (see `popularity_fields`, called from
`espn._build_player`). Every player doc gets:

    popularity    0-100 recognizability score
    tier          "star" | "starter" | "role" | "deep"
    fame_reasons  short human-readable reasons behind the score
    notable       True for curated household names / max-contract players
    starter       True if listed first on the team's ESPN depth chart
    depth_rank    0 = starter, 1 = first backup, ... (None if not listed)
    max_salary    highest single-season salary on record (USD)
    jersey, debut_year

The score is deliberately simple so it can be explained in one sentence:

    popularity = (starter pts + salary pts + experience pts) x position factor
    (curated household names are floored at CURATED_FLOOR)

Selection (`pick_daily_player`, `sample_player`) draws from tiers that depend
on the mode, weighted toward higher popularity. Both return None when no
player in the pool has been scored yet (data synced before this module
existed), and the caller falls back to the old experience-based rules.

This module must not import `app.services` (the package __init__ imports it,
and espn.py imports the package), so ESPN fetching takes `get_json` as an
argument.
"""

import json
import math
import random
import re
import threading
import time
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# Scoring model
# ---------------------------------------------------------------------------

# Points available before the position factor is applied (sum = 100)
STARTER_POINTS = 30     # first on the depth chart
BACKUP_POINTS = 10      # second on the depth chart (backup QB, 6th man, ...)
SALARY_POINTS = 40      # log-scaled career-high salary
EXPERIENCE_POINTS = 30  # 3 pts per pro season, capped
EXPERIENCE_CAP = 10

# Salary scale per league: at or below `floor` scores 0, at or above `cap`
# scores full points, log-scaled in between (so $5M vs $1M matters more than
# $45M vs $41M). NBA minimums are higher, so its floor is too.
SALARY_SCALE = {
    "NFL": {"floor": 1_000_000, "cap": 45_000_000},
    "NBA": {"floor": 2_000_000, "cap": 50_000_000},
}

# A salary this high marks a franchise player regardless of position
MAX_CONTRACT = {"NFL": 40_000_000, "NBA": 40_000_000}

# How recognizable each position is to a casual fan. NBA rosters are small
# and every position is visible, so all NBA players get 1.0.
NFL_POSITION_FACTOR = {
    "QB": 1.0,
    "RB": 0.95, "WR": 0.95,
    "TE": 0.9,
    "DE": 0.8, "LB": 0.8,          # ESPN lists most edge rushers as DE or LB
    "CB": 0.7, "S": 0.7, "DT": 0.7, "DB": 0.7,
    "FB": 0.5,
    "OT": 0.45, "G": 0.45, "C": 0.45, "OL": 0.45, "PK": 0.45,
    "P": 0.25,
    "LS": 0.1,
}
DEFAULT_POSITION_FACTOR = 0.6

# Hand-curated household names always score at least this much (=> star)
CURATED_FLOOR = 90

TIERS = ["star", "starter", "role", "deep"]
# Minimum popularity for each tier (checked in order)
TIER_THRESHOLDS = [("star", 70), ("starter", 45), ("role", 20)]

# Which tiers each mode draws from. "deep" (anonymous depth players) is
# never used.
DAILY_TIERS = ["star"]
DIFFICULTY_TIERS = {
    "easy": ["star"],
    "medium": ["star", "starter"],
    "hard": ["star", "starter", "role"],
}

# Sampling weight = popularity ** exponent. Higher = stronger pull toward the
# most famous players. Hard stays flatter so it is actually hard.
DAILY_WEIGHT_EXPONENT = 1.0
DIFFICULTY_WEIGHT_EXPONENT = {"easy": 2.0, "medium": 1.5, "hard": 0.75}

# A daily player is not reused within this many days
DAILY_NO_REPEAT_DAYS = 120

STARS_FILE = Path(__file__).resolve().parent.parent / "data" / "stars.json"


def _norm_name(name: str) -> str:
    """'Ja'Marr Chase' / 'JaMarr  Chase ' -> 'jamarr chase'; drops Jr./III."""
    s = (name or "").lower()
    s = re.sub(r"[^a-z\s]", "", s)
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(maxsize=1)
def curated_stars() -> dict:
    """{league: set of normalized names} from app/data/stars.json."""
    try:
        data = json.loads(STARS_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return {
        league: {_norm_name(n) for n in names}
        for league, names in data.items()
        if isinstance(names, list)
    }


def is_curated_star(name: str, league: str) -> bool:
    return _norm_name(name) in curated_stars().get(league, set())


def position_factor(league: str, position: Optional[str]) -> float:
    if league != "NFL":
        return 1.0
    return NFL_POSITION_FACTOR.get(position or "", DEFAULT_POSITION_FACTOR)


def salary_points(league: str, salary: Optional[float]) -> float:
    scale = SALARY_SCALE.get(league, SALARY_SCALE["NFL"])
    if not salary or salary <= scale["floor"]:
        return 0.0
    frac = math.log(salary / scale["floor"]) / math.log(scale["cap"] / scale["floor"])
    return SALARY_POINTS * min(frac, 1.0)


def depth_points(depth_rank: Optional[int]) -> float:
    if depth_rank == 0:
        return STARTER_POINTS
    if depth_rank == 1:
        return BACKUP_POINTS
    return 0.0


def experience_points(experience: Optional[int]) -> float:
    years = max(0, min(int(experience or 0), EXPERIENCE_CAP))
    return EXPERIENCE_POINTS * years / EXPERIENCE_CAP


def tier_for(popularity: float) -> str:
    for tier, minimum in TIER_THRESHOLDS:
        if popularity >= minimum:
            return tier
    return "deep"


def score_player(
    league: str,
    position: Optional[str],
    experience: Optional[int] = 0,
    depth_rank: Optional[int] = None,
    max_salary: Optional[float] = 0,
    curated: bool = False,
) -> tuple:
    """Return (popularity 0-100, tier, reasons)."""
    raw = depth_points(depth_rank) + salary_points(league, max_salary) + experience_points(experience)
    score = raw * position_factor(league, position)
    if curated:
        score = max(score, CURATED_FLOOR)
    score = int(round(min(score, 100)))

    reasons = []
    if curated:
        reasons.append("Household name")
    if depth_rank == 0:
        reasons.append(f"Starting {position}" if position else "Starter")
    if max_salary and max_salary >= MAX_CONTRACT.get(league, float("inf")):
        reasons.append("Max-contract player")
    if experience and experience >= EXPERIENCE_CAP:
        reasons.append(f"{experience}-year veteran")
    if position_factor(league, position) < 0.5:
        reasons.append(f"Low-profile position ({position})")
    return score, tier_for(score), reasons


# ---------------------------------------------------------------------------
# ESPN extraction
# ---------------------------------------------------------------------------

# Special-teams depth slots that count as "starting"; returners and holders
# do not.
SPECIAL_TEAMS_STARTER_SLOTS = {"pk", "p", "ls"}


def depth_ranks(depthchart: Optional[dict]) -> dict:
    """{athlete_id: best (lowest) depth rank} from a team depthcharts doc.

    NFL teams have offense / defense / special-teams charts; NBA teams have a
    single chart. A player on several slots keeps their best rank.
    """
    ranks = {}
    for chart in (depthchart or {}).get("depthchart", []):
        special = "special" in (chart.get("name") or "").lower()
        for slot, info in (chart.get("positions") or {}).items():
            if special and slot not in SPECIAL_TEAMS_STARTER_SLOTS:
                continue
            for rank, athlete in enumerate(info.get("athletes") or []):
                aid = str(athlete.get("id"))
                if aid and (aid not in ranks or rank < ranks[aid]):
                    ranks[aid] = rank
    return ranks


def fetch_depth_ranks(get_json: Callable, base_url: str, sport_path: str, team_id: str) -> Optional[dict]:
    """One extra request per team.

    Returns None when the chart couldn't be fetched (request failed or
    ESPN had no chart), so the caller can keep each player's stored depth
    rank instead of demoting the whole team; {} means the chart loaded but
    listed nobody.
    """
    doc = get_json(f"{base_url}/{sport_path}/teams/{team_id}/depthcharts")
    if doc is None:
        return None
    return depth_ranks(doc)


def max_salary(athlete: dict) -> int:
    """Career-high single-season salary from ESPN's contract data."""
    values = [(athlete.get("contract") or {}).get("salary")]
    values += [c.get("salary") for c in athlete.get("contracts") or []]
    return int(max((v for v in values if isinstance(v, (int, float))), default=0))


def popularity_fields(athlete: dict, league: str) -> dict:
    """Fields merged into the player doc at sync time.

    Expects `athlete["_depth_rank"]` to be set by the roster fetch (absent ->
    not on the depth chart).
    """
    name = athlete.get("displayName") or athlete.get("fullName") or ""
    position = (athlete.get("position") or {}).get("abbreviation")
    experience = (athlete.get("experience") or {}).get("years", 0)
    depth_rank = athlete.get("_depth_rank")
    salary = max_salary(athlete)
    curated = is_curated_star(name, league)

    popularity, tier, reasons = score_player(league, position, experience, depth_rank, salary, curated)
    return {
        "popularity": popularity,
        "tier": tier,
        "fame_reasons": reasons,
        "notable": curated or salary >= MAX_CONTRACT.get(league, float("inf")),
        "starter": depth_rank == 0,
        "depth_rank": depth_rank,
        "max_salary": salary,
        "jersey": athlete.get("jersey"),
        "debut_year": athlete.get("debutYear"),
    }


def public_fame_fields(player: dict, reveal: bool = False) -> dict:
    """Additive camelCase fields for the player API payload.

    Team / position / tier don't give away the college, so they are always
    included; they help the user place the player. Score details are only
    sent on reveal.
    """
    payload = {
        "team": player.get("team"),
        "position": player.get("position"),
        "jersey": player.get("jersey"),
        "tier": player.get("tier"),
    }
    if reveal:
        payload.update({
            "experience": player.get("experience"),
            "popularity": player.get("popularity"),
            "notable": bool(player.get("notable")),
            "fameReasons": player.get("fame_reasons") or [],
        })
    return payload


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def _weight(popularity, exponent: float) -> float:
    return max(float(popularity or 0), 1.0) ** exponent


def _weighted_pick(candidates: list, exponent: float, rng) -> Optional[dict]:
    if not candidates:
        return None
    weights = [_weight(c.get("popularity"), exponent) for c in candidates]
    return rng.choices(candidates, weights=weights, k=1)[0]


def recent_daily_player_ids(challenges_collection, date: str, days: int = DAILY_NO_REPEAT_DAYS) -> list:
    """Player ids used as the daily player in the `days` before `date`."""
    try:
        start = (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return []
    docs = challenges_collection.find(
        {"kind": "daily", "date": {"$gte": start, "$lt": date}},
        {"player_id": 1},
    )
    return [d["player_id"] for d in docs if d.get("player_id")]


def pick_daily_player(players_collection, base_query: dict, seed: int, recent_ids=None) -> Optional[dict]:
    """Deterministic (for a given seed + history) weighted pick from the
    daily tiers. `base_query` should already pin the league.

    Returns None if no scored players match, so the caller can fall back.
    """
    query = {**base_query, "tier": {"$in": DAILY_TIERS}}
    candidates = list(players_collection.find(query, {"_id": 1, "popularity": 1}).sort("_id", 1))
    if not candidates:
        return None

    recent = {str(r) for r in recent_ids or []}
    fresh = [c for c in candidates if str(c["_id"]) not in recent]
    chosen = _weighted_pick(fresh or candidates, DAILY_WEIGHT_EXPONENT, random.Random(seed))
    return players_collection.find_one({"_id": chosen["_id"]})


# Candidate lists for Endless, keyed by collection and query. Each
# /game/endless/next would otherwise fetch every player in the difficulty's
# tiers (hundreds of documents) just to pick one. Rosters change only when
# the ESPN sync runs, which calls clear_candidate_cache().
CANDIDATE_TTL_SECONDS = 300
_candidate_cache: dict = {}
_candidate_lock = threading.Lock()


def clear_candidate_cache() -> None:
    with _candidate_lock:
        _candidate_cache.clear()


def _candidates(players_collection, query: dict) -> list:
    name = getattr(players_collection, "full_name", None)
    if not isinstance(name, str):  # test doubles: don't cache
        return list(players_collection.find(query, {"_id": 1, "popularity": 1}))
    key = (name, repr(sorted(query.items(), key=lambda kv: kv[0])))
    now = time.monotonic()
    with _candidate_lock:
        hit = _candidate_cache.get(key)
        if hit and now - hit[0] < CANDIDATE_TTL_SECONDS:
            return hit[1]
    rows = list(players_collection.find(query, {"_id": 1, "popularity": 1}))
    with _candidate_lock:
        if len(_candidate_cache) > 64:  # a handful of league x difficulty combos
            _candidate_cache.clear()
        _candidate_cache[key] = (now, rows)
    return rows


def sample_player(players_collection, match: dict, difficulty: str, exclude_oids=None) -> Optional[dict]:
    """Weighted random endless-mode player from the difficulty's tiers.

    `match` is the base filter (college/league/position); experience rules
    are not applied. Already-seen ids are skipped unless that empties the
    pool. Returns None if no scored players match (caller falls back).
    """
    tiers = DIFFICULTY_TIERS.get(difficulty, DIFFICULTY_TIERS["medium"])
    exponent = DIFFICULTY_WEIGHT_EXPONENT.get(difficulty, DIFFICULTY_WEIGHT_EXPONENT["medium"])
    query = {k: v for k, v in match.items() if k not in ("experience", "_id")}
    query["tier"] = {"$in": tiers}

    candidates = _candidates(players_collection, query)
    if not candidates:
        return None

    excluded = set(exclude_oids or [])
    fresh = [c for c in candidates if c["_id"] not in excluded]
    chosen = _weighted_pick(fresh or candidates, exponent, random)
    return players_collection.find_one({"_id": chosen["_id"]})
