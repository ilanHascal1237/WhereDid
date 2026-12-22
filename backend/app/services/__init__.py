from datetime import date as date_type, datetime, timedelta, timezone
from typing import Optional
from app.config import get_settings
from app.db import get_daily_challenges_collection, get_players_collection
from app.services import popularity
from app.services.overrides import extra_aliases, fallback_conference
from app import testclock
from bson.objectid import ObjectId
from pymongo.errors import DuplicateKeyError
import hashlib
import random
import re


class DataNotReadyError(Exception):
    """Raised when a request can't be served because backing data (e.g.
    player/college records) hasn't finished syncing yet. This is a transient
    "not ready" condition, not a server bug, and is mapped to a 503 response
    by the global exception handler in main.py."""


class InvalidInputError(ValueError):
    """Raised for a client-supplied value the service can't accept (e.g. a
    malformed date). Mapped to a 400 response in main.py."""


# Daily challenges can't be requested before this date. Every valid date
# stores one small document, so this keeps the collection bounded.
EARLIEST_DAILY_DATE = date_type(2025, 1, 1)

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def game_today() -> str:
    """Today's puzzle date (YYYY-MM-DD) in the configured GAME_TZ.

    Uses an explicit zone rather than the host clock's local time, so the
    daily puzzle flips at midnight GAME_TZ (default America/New_York) whether
    the server runs on UTC (any cloud host) or a laptop in another zone.

    End-to-end tests can override it per request (app/testclock.py); that's
    refused in production.
    """
    override = testclock.current_override()
    if override is not None:
        return override
    return datetime.now(get_settings().tz).strftime("%Y-%m-%d")


def next_reset_at() -> str:
    """ISO-8601 instant of the next daily rollover (midnight GAME_TZ), with
    its UTC offset, so the client's countdown doesn't hardcode the zone."""
    tz = get_settings().tz
    tomorrow = date_type.fromisoformat(game_today()) + timedelta(days=1)
    return datetime.combine(tomorrow, datetime.min.time(), tzinfo=tz).isoformat()


def validate_challenge_date(value: Optional[str]) -> str:
    """Return a canonical YYYY-MM-DD date for the daily challenge.

    None means today. Rejects malformed dates, dates before
    EARLIEST_DAILY_DATE, and dates after today (no peeking ahead).
    """
    today = game_today()
    if value is None:
        return today
    value = value.strip()
    if not _DATE_RE.fullmatch(value):
        raise InvalidInputError("date must be in YYYY-MM-DD format")
    try:
        parsed = date_type.fromisoformat(value)
    except ValueError:
        raise InvalidInputError("date is not a valid calendar date") from None
    if parsed < EARLIEST_DAILY_DATE:
        raise InvalidInputError(f"date must be on or after {EARLIEST_DAILY_DATE.isoformat()}")
    if value > today:
        raise InvalidInputError("date cannot be in the future")
    return value


# Per-difficulty rules:
#   hints          - how many college hints are revealed
#   min_experience - endless mode only draws players with at least this many
#                    pro seasons, so easy mode sticks to well-known veterans
DIFFICULTIES = {
    "easy": {"hints": 3, "min_experience": 8},
    "medium": {"hints": 2, "min_experience": 4},
    "hard": {"hints": 1, "min_experience": 1},
}

# The Daily has no difficulty choice: everyone gets the same round, so results
# compare across all of the day's players. This is the value it carries where
# a difficulty is expected (round token, hints, analytics).
DAILY_DIFFICULTY = "standard"
DAILY_HINTS = 3
DAILY_MAX_GUESSES = 4

# The daily player is drawn from established players only
DAILY_MIN_EXPERIENCE = 7

# Long snappers and punters are too obscure to be fair guesses
EXCLUDED_POSITIONS = ["LS", "P"]

LEAGUES = ["NBA", "NFL"]

# Players an ESPN sync no longer finds on a roster (retired, cut) are kept
# with active=false so past daily challenges still resolve, but are never
# picked again. Records without the field (seed data, pre-flag syncs) count
# as active.
ACTIVE_ONLY = {"active": {"$ne": False}}

# Mascot mode rules:
#   hints       - extra clues shown alongside the mascot
#   min_players - only schools with at least this many current pros, so easy
#                 mode sticks to big programs
MASCOT_DIFFICULTIES = {
    "easy": {"hints": 2, "min_players": 15},
    "medium": {"hints": 1, "min_players": 5},
    "hard": {"hints": 0, "min_players": 1},
}


def difficulty_rules(difficulty: str) -> dict:
    return DIFFICULTIES.get(difficulty, DIFFICULTIES["medium"])


def public_player(player: dict, reveal: bool = False) -> dict:
    """Player payload for the UI. The college is only included when revealed."""
    payload = {
        "id": str(player["_id"]),
        "name": player.get("name"),
        "league": player.get("league"),
        "imageUrl": player.get("image_url"),
    }
    if reveal:
        payload["college"] = player.get("college")
        payload["collegeLogo"] = player.get("college_logo")
    payload.update(popularity.public_fame_fields(player, reveal))
    return payload


def _normalize(s: str) -> str:
    """Lowercase, drop punctuation and filler words like 'university of'."""
    s = (s or "").lower().strip()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9\s]", "", s)
    s = re.sub(r"\b(the|university|of|college)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _answer_forms(player: dict) -> set:
    """All accepted spellings of a player's college."""
    # Overrides apply at check time too, so players stored before the
    # override was added accept the new name without waiting for a re-sync.
    names = ([player.get("college")] + list(player.get("college_aliases") or [])
             + extra_aliases(player.get("college")))
    forms = set()
    for name in names:
        if not name:
            continue
        forms.add(_normalize(name))
        # 'Miami (FL)' should also accept 'Miami'
        forms.add(_normalize(re.sub(r"\(.*?\)", "", name)))
    forms.discard("")
    return forms


def _find_player(player_id: str):
    try:
        oid = ObjectId(player_id)
    except Exception:
        return None
    return get_players_collection().find_one({"_id": oid})


class GameService:
    @staticmethod
    def get_daily_challenge(date: str = None):
        """Return the mystery player for a date (YYYY-MM-DD), today by default.

        The first request for a date picks a player deterministically from the
        date and stores it, so every request that day gets the same player.
        """
        date = validate_challenge_date(date)

        challenges_collection = get_daily_challenges_collection()
        key = {"kind": "daily", "date": date}
        existing = challenges_collection.find_one(key)
        if existing:
            player = _find_player(existing["player_id"])
            if player:
                return {"date": date, "player": player}
            # Player was removed by a re-sync; pick a new one for the date
            challenges_collection.delete_one({"_id": existing["_id"]})

        player = GameService._pick_daily_player(date)
        # $setOnInsert + upsert so two requests racing on a new day can't
        # store two different picks; whoever loses keeps the stored one.
        try:
            result = challenges_collection.update_one(
                key,
                {"$setOnInsert": {
                    "player_id": str(player["_id"]),
                    "created_at": datetime.now(timezone.utc),
                }},
                upsert=True,
            )
            inserted = result.upserted_id is not None
        except DuplicateKeyError:
            inserted = False
        if not inserted:
            stored = challenges_collection.find_one(key)
            if stored and stored["player_id"] != str(player["_id"]):
                player = _find_player(stored["player_id"]) or player
        return {"date": date, "player": player}

    @staticmethod
    def _pick_daily_player(date: str):
        players_collection = get_players_collection()
        seed = int(hashlib.sha256(date.encode()).hexdigest(), 16)

        # NFL rosters are ~5x larger, so pick the league first to keep the
        # daily player split evenly between NBA and NFL
        base_query = {
            "college": {"$ne": None},
            "experience": {"$gte": DAILY_MIN_EXPERIENCE},
            "position": {"$nin": EXCLUDED_POSITIONS},
            **ACTIVE_ONLY,
        }
        league_query = {**base_query, "league": LEAGUES[seed % len(LEAGUES)]}

        # Prefer a popularity-weighted pick from the star tier, skipping
        # recent daily players. None = league not scored yet; use the
        # experience rules below.
        recent = popularity.recent_daily_player_ids(get_daily_challenges_collection(), date)
        player = popularity.pick_daily_player(
            players_collection,
            {k: v for k, v in league_query.items() if k != "experience"},
            seed,
            recent,
        )
        if player:
            return player

        # Fall back to broader pools (e.g. only one league synced)
        for query in (league_query, base_query, {"college": {"$ne": None}, **ACTIVE_ONLY}):
            count = players_collection.count_documents(query)
            if count:
                break
        else:
            raise DataNotReadyError("No players available yet. Player data may still be syncing.")

        index = (seed // len(LEAGUES)) % count
        return next(players_collection.find(query).sort("_id", 1).skip(index).limit(1))

    @staticmethod
    def get_random_player(league: str = None, difficulty: str = "medium", exclude: list = None):
        """Random player for endless mode, skipping ids already seen this run."""
        rules = difficulty_rules(difficulty)
        match = {
            "college": {"$ne": None},
            "experience": {"$gte": rules["min_experience"]},
            "position": {"$nin": EXCLUDED_POSITIONS},
            **ACTIVE_ONLY,
        }
        if league in LEAGUES:
            match["league"] = league

        exclude_oids = []
        for pid in exclude or []:
            try:
                exclude_oids.append(ObjectId(pid))
            except Exception:
                continue
        if exclude_oids:
            match["_id"] = {"$nin": exclude_oids}

        players_collection = get_players_collection()
        # Popularity-tiered, fame-weighted pick; None = no scored players yet,
        # so fall back to the experience rules below.
        player = popularity.sample_player(players_collection, match, difficulty, exclude_oids)
        if player:
            return player

        result = list(players_collection.aggregate([{"$match": match}, {"$sample": {"size": 1}}]))
        if not result and exclude_oids:
            # Pool exhausted for this run; allow repeats
            del match["_id"]
            result = list(players_collection.aggregate([{"$match": match}, {"$sample": {"size": 1}}]))
        if not result:
            raise DataNotReadyError("No players available for this league and difficulty")
        return result[0]

    @staticmethod
    def get_hints(player_id: str, difficulty: str):
        """College hints for a player; difficulty controls how many
        ("standard" is the Daily's)."""
        player = _find_player(player_id)
        if not player:
            return []

        colors = player.get("college_colors")
        conference = player.get("college_conference") or fallback_conference(player.get("college"))
        mascot = player.get("college_mascot")
        college = player.get("college") or ""

        # Ordered from vaguest to most revealing
        ordered = [
            f"College Colors: {colors}" if colors else None,
            f"Conference: {conference}" if conference else None,
            f"Mascot: {mascot}" if mascot else None,
        ]
        hints = [h for h in ordered if h]

        # Pad with spelling hints when college metadata is missing
        if college:
            hints.append(f"Starts with the letter '{college[0].upper()}'")
            hints.append(f"{len(college.split())} word(s), {len(college.replace(' ', ''))} letters")
            # A third, so a college with no metadata still fills DAILY_HINTS.
            last = next((c for c in reversed(college) if c.isalpha()), college[-1])
            hints.append(f"Ends with the letter '{last.upper()}'")

        if difficulty == DAILY_DIFFICULTY:
            return hints[:DAILY_HINTS]
        return hints[:difficulty_rules(difficulty)["hints"]]

    @staticmethod
    def check_guess(player_id: str, guessed_college: str):
        """Check if the guessed college matches the player's college."""
        player = _find_player(player_id)
        if not player:
            return False, None

        if _normalize(guessed_college) in _answer_forms(player):
            return True, player
        return False, player

    @staticmethod
    def get_player(player_id: str):
        return _find_player(player_id)


# Cached result of _college_groups(match=None) - the "all colleges" grouping
# used by MascotService on every /game/mascot/next and /game/mascot/guess
# request. The underlying data only changes when an ESPN sync runs, so this
# is invalidated via invalidate_college_cache() rather than on a timer.
_college_groups_cache: list = None


def invalidate_college_cache() -> None:
    """Drop the cached college groups so the next lookup re-reads Mongo.

    Call this after a player sync (e.g. espn.sync_players) completes, since
    that's the only thing that changes the data _college_groups() reflects.
    """
    global _college_groups_cache, _known_forms_cache
    _college_groups_cache = None
    _known_forms_cache = None
    popularity.clear_candidate_cache()


# Every accepted spelling of every college in the players collection
# (retired players included, like /players/colleges). Same lifetime as
# _college_groups_cache.
_known_forms_cache: set = None


def is_known_college(guess: str) -> bool:
    """Whether a guess names any college we know, by any accepted spelling.

    Used to turn away typos and junk ("zzqx") without costing a guess. If
    the collection has no colleges yet, every guess is let through rather
    than rejected.
    """
    global _known_forms_cache
    if _known_forms_cache is None:
        _known_forms_cache = _load_known_forms()
    if not _known_forms_cache:
        return True
    return _normalize(guess) in _known_forms_cache


def _load_known_forms() -> set:
    forms = set()
    for doc in get_players_collection().aggregate([
        {"$match": {"college": {"$ne": None}}},
        {"$group": {"_id": "$college", "college_aliases": {"$addToSet": "$college_aliases"}}},
    ]):
        aliases = [a for group in doc.get("college_aliases") or [] for a in (group or [])]
        forms |= _answer_forms({"college": doc["_id"], "college_aliases": aliases})
    return forms


def college_aliases_for_suggestions(colleges: list) -> dict:
    """Extra names to match in type-ahead, as {alias: college}, for the
    colleges listed (so "Mississippi" suggests "Ole Miss")."""
    return {alias: c for c in colleges for alias in extra_aliases(c)}


def _college_groups(match: dict = None) -> list:
    """One document per college, built from the players collection.

    The no-filter "all colleges" case (match=None) is cached in-process
    since it's recomputed on every mascot-mode request; a single-college
    lookup (match={"college_espn_id": ...}) is cheap/targeted already and
    isn't cached.

    Only the "all colleges" listing (which picks rounds) skips inactive
    players; targeted lookups used to check a guess see every record so a
    round already in progress can still be answered.
    """
    global _college_groups_cache
    if match is None and _college_groups_cache is not None:
        return _college_groups_cache

    pipeline = [
        {"$match": {"college_espn_id": {"$ne": None}, **(match or ACTIVE_ONLY)}},
        {"$group": {
            "_id": "$college_espn_id",
            "college": {"$first": "$college"},
            "college_aliases": {"$first": "$college_aliases"},
            "mascot": {"$first": "$college_mascot"},
            "colors": {"$first": "$college_colors"},
            "conference": {"$first": "$college_conference"},
            "logo": {"$first": "$college_logo"},
            "players": {"$sum": 1},
        }},
    ]
    result = list(get_players_collection().aggregate(pipeline))

    if match is None:
        _college_groups_cache = result
    return result


def _mascot_clues(college: dict, difficulty: str) -> list:
    """(field, label) pairs shown with the mascot, most useful first."""
    clues = [("conference", "Conference"), ("colors", "College Colors")]
    clues = [(field, label) for field, label in clues if college.get(field)]
    return clues[:MASCOT_DIFFICULTIES.get(difficulty, MASCOT_DIFFICULTIES["medium"])["hints"]]


def public_college(college: dict, reveal: bool = False) -> dict:
    payload = {"id": college["_id"], "mascot": college.get("mascot")}
    if reveal:
        payload["college"] = college.get("college")
        payload["logo"] = college.get("logo")
    return payload


class MascotService:
    @staticmethod
    def get_round(difficulty: str = "medium", exclude: list = None):
        """Random college whose mascot the user must match to a school."""
        rules = MASCOT_DIFFICULTIES.get(difficulty, MASCOT_DIFFICULTIES["medium"])
        colleges = [
            c for c in _college_groups()
            if c.get("mascot") and c["players"] >= rules["min_players"]
        ]
        excluded = set(exclude or [])
        fresh = [c for c in colleges if c["_id"] not in excluded]
        pool = fresh or colleges  # allow repeats once the pool is exhausted
        if not pool:
            raise DataNotReadyError("No colleges available yet. Player data may still be syncing.")

        college = random.choice(pool)
        hints = [f"{label}: {college[field]}" for field, label in _mascot_clues(college, difficulty)]
        return college, hints

    @staticmethod
    def check_guess(college_id: str, guessed_college: str, difficulty: str):
        """Correct if the guess is any school consistent with every clue shown.

        Mascots repeat (there are many Bulldogs), so on hard mode any school
        with the same mascot counts; on easier modes the shown conference /
        colors must match too.
        """
        target = next(iter(_college_groups({"college_espn_id": college_id})), None)
        if not target:
            return False, None

        shown_fields = [field for field, _ in _mascot_clues(target, difficulty)]
        candidates = [
            c for c in _college_groups({"college_mascot": target["mascot"]})
            if all(c.get(f) == target.get(f) for f in shown_fields)
        ]

        guess = _normalize(guessed_college)
        for c in candidates:
            if guess in _answer_forms(c):
                return True, c
        return False, target
