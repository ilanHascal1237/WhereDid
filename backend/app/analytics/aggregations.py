"""Owner-facing game analytics over the ``events`` collection.

Each metric is a small Mongo pipeline (built by a pure function) plus a pure
post-processing step, so both halves are unit-testable without a database.
All pipelines start with a ``$match`` on the indexed ``d`` (date) field and
end in a ``$group`` with a handful of output rows.
"""
from bson.objectid import ObjectId
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional
from . import events as events_mod

MODES = ("daily", "endless", "mascot")
PLAY_TYPES = {"daily_finish": "daily", "endless_end": "endless", "mascot_end": "mascot"}
TIER_FIELDS = ("tier", "fame_tier", "popularity_tier")
MAX_RANGE_DAYS = 90
AGG_TIMEOUT_MS = 8000


def date_span(frm: str, to: str) -> List[str]:
    a, b = date.fromisoformat(frm), date.fromisoformat(to)
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


def _match(frm: str, to: str, **extra) -> dict:
    return {"$match": {"d": {"$gte": frm, "$lte": to}, **extra}}


# --------------------------------------------------------------------------
# Pipelines
# --------------------------------------------------------------------------

def pipeline_plays(frm: str, to: str) -> list:
    return [_match(frm, to), {"$group": {"_id": {"d": "$d", "t": "$t"}, "n": {"$sum": 1}}}]


def pipeline_active(frm: str, to: str) -> list:
    """Distinct client hashes per (day, mode). Two $group stages instead of
    $addToSet so memory stays flat no matter how many players there are."""
    return [
        _match(frm, to, c={"$exists": True}),
        {"$group": {"_id": {"d": "$d", "m": "$m", "c": "$c"}}},
        {"$group": {"_id": {"d": "$_id.d", "m": "$_id.m"}, "n": {"$sum": 1}}},
    ]


def pipeline_active_total(frm: str, to: str) -> list:
    return [
        _match(frm, to, c={"$exists": True}),
        {"$group": {"_id": {"d": "$d", "c": "$c"}}},
        {"$group": {"_id": "$_id.d", "n": {"$sum": 1}}},
    ]


def pipeline_daily_results(frm: str, to: str) -> list:
    return [
        _match(frm, to, t="daily_finish"),
        {"$group": {"_id": {"d": "$d", "w": "$w", "g": "$g"}, "n": {"$sum": 1}}},
    ]


def pipeline_wrong_guesses(frm: str, to: str, limit: int = 200) -> list:
    return [
        _match(frm, to, t="guess", ok=False, x={"$exists": True}),
        {"$group": {"_id": {"x": "$x", "m": "$m"}, "n": {"$sum": 1}}},
        {"$sort": {"n": -1}},
        {"$limit": limit},
    ]


def pipeline_daily_wrong_guesses(frm: str, to: str, limit: int = 400) -> list:
    return [
        _match(frm, to, t="guess", m="daily", ok=False, x={"$exists": True}),
        {"$group": {"_id": {"d": "$d", "x": "$x"}, "n": {"$sum": 1}}},
        {"$sort": {"n": -1}},
        {"$limit": limit},
    ]


def pipeline_scores(frm: str, to: str) -> list:
    return [
        _match(frm, to, t={"$in": ["endless_end", "mascot_end"]}),
        {"$group": {"_id": {"t": "$t", "s": "$s"}, "n": {"$sum": 1}}},
    ]


def pipeline_tiers(frm: str, to: str) -> list:
    return [
        _match(frm, to, t="guess", tr={"$exists": True}),
        {"$group": {"_id": {"tr": "$tr", "m": "$m", "ok": "$ok"}, "n": {"$sum": 1}}},
    ]


def pipeline_player_tiers(field: str) -> list:
    return [
        {"$match": {field: {"$exists": True, "$ne": None}}},
        {"$group": {"_id": f"${field}", "n": {"$sum": 1}}},
    ]


# --------------------------------------------------------------------------
# Post-processing (pure)
# --------------------------------------------------------------------------

def summarize_days(days: List[str], plays_rows: Iterable[dict], active_rows: Iterable[dict],
                   active_total_rows: Iterable[dict], daily_rows: Iterable[dict]) -> List[dict]:
    out: Dict[str, dict] = {
        d: {"date": d, "active": 0, "active_by_mode": {m: 0 for m in MODES},
            "plays": {m: 0 for m in MODES}, "daily_starts": 0, "guesses": 0,
            "daily_wins": 0, "daily_finishes": 0, "win_rate": None}
        for d in days
    }
    for r in plays_rows:
        row = out.get(r["_id"]["d"])
        if row is None:
            continue
        t = r["_id"]["t"]
        if t in PLAY_TYPES:
            row["plays"][PLAY_TYPES[t]] += r["n"]
        elif t == "daily_start":
            row["daily_starts"] += r["n"]
        elif t == "guess":
            row["guesses"] += r["n"]
    for r in active_rows:
        row = out.get(r["_id"]["d"])
        if row is not None and r["_id"].get("m") in MODES:
            row["active_by_mode"][r["_id"]["m"]] += r["n"]
    for r in active_total_rows:
        row = out.get(r["_id"])
        if row is not None:
            row["active"] += r["n"]
    for r in daily_rows:
        row = out.get(r["_id"]["d"])
        if row is None:
            continue
        row["daily_finishes"] += r["n"]
        if r["_id"].get("w"):
            row["daily_wins"] += r["n"]
    for row in out.values():
        if row["daily_finishes"]:
            row["win_rate"] = round(row["daily_wins"] / row["daily_finishes"], 4)
    return [out[d] for d in days]


def guess_distribution(daily_rows: Iterable[dict]) -> dict:
    """Wins bucketed by guesses used ("1".."10"), plus "X" for losses."""
    dist: Dict[str, int] = {}
    for r in daily_rows:
        key = str(r["_id"].get("g")) if r["_id"].get("w") else "X"
        dist[key] = dist.get(key, 0) + r["n"]
    ordered = sorted((k for k in dist if k != "X"), key=lambda k: int(k) if k.isdigit() else 99)
    return {k: dist[k] for k in ordered + (["X"] if "X" in dist else [])}


def hardest_dailies(daily_rows: Iterable[dict], min_plays: int = 3, limit: int = 10) -> List[dict]:
    per: Dict[str, List[int]] = {}
    for r in daily_rows:
        wins_plays = per.setdefault(r["_id"]["d"], [0, 0])
        wins_plays[1] += r["n"]
        if r["_id"].get("w"):
            wins_plays[0] += r["n"]
    rows = [
        {"date": d, "wins": w, "plays": p, "win_rate": round(w / p, 4)}
        for d, (w, p) in per.items() if p >= min_plays
    ]
    rows.sort(key=lambda r: (r["win_rate"], -r["plays"], r["date"]))
    return rows[:limit]


def top_wrong_guesses(rows: Iterable[dict], limit: int = 15) -> dict:
    overall: Dict[str, int] = {}
    by_mode: Dict[str, Dict[str, int]] = {m: {} for m in MODES}
    for r in rows:
        x, m = r["_id"]["x"], r["_id"].get("m")
        overall[x] = overall.get(x, 0) + r["n"]
        if m in by_mode:
            by_mode[m][x] = by_mode[m].get(x, 0) + r["n"]

    def top(d: Dict[str, int]) -> List[dict]:
        return [{"guess": k, "n": v} for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]

    return {"all": top(overall), **{m: top(v) for m, v in by_mode.items()}}


def wrong_guesses_by_day(rows: Iterable[dict], per_day: int = 3) -> Dict[str, List[dict]]:
    out: Dict[str, List[dict]] = {}
    for r in sorted(rows, key=lambda r: -r["n"]):
        lst = out.setdefault(r["_id"]["d"], [])
        if len(lst) < per_day:
            lst.append({"guess": r["_id"]["x"], "n": r["n"]})
    return out


def score_distribution(rows: Iterable[dict]) -> dict:
    out = {"endless": {}, "mascot": {}}
    for r in rows:
        mode = PLAY_TYPES.get(r["_id"]["t"])
        if mode in out and r["_id"].get("s") is not None:
            s = r["_id"]["s"]
            out[mode][s] = out[mode].get(s, 0) + r["n"]
    result = {}
    for mode, dist in out.items():
        total = sum(dist.values())
        mean = round(sum(s * n for s, n in dist.items()) / total, 2) if total else None
        result[mode] = {
            "games": total,
            "mean": mean,
            "max": max(dist) if dist else None,
            "buckets": [{"score": s, "n": dist[s]} for s in sorted(dist)],
        }
    return result


def tier_mix(rows: Iterable[dict], player_rows: Iterable[dict]) -> dict:
    per: Dict[str, List[int]] = {}
    for r in rows:
        key = str(r["_id"]["tr"])
        c = per.setdefault(key, [0, 0])
        c[1] += r["n"]
        if r["_id"].get("ok"):
            c[0] += r["n"]
    guesses = [
        {"tier": t, "guesses": n, "correct": ok, "accuracy": round(ok / n, 4) if n else None}
        for t, (ok, n) in sorted(per.items())
    ]
    players = [{"tier": str(r["_id"]), "players": r["n"]} for r in sorted(player_rows, key=lambda r: str(r["_id"]))]
    return {"available": bool(guesses or players), "guesses": guesses, "players": players}


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------

def _agg(coll, pipeline: list) -> list:
    return list(coll.aggregate(pipeline, maxTimeMS=AGG_TIMEOUT_MS))


def _tier_field(players) -> Optional[str]:
    for f in TIER_FIELDS:
        if players.find_one({f: {"$exists": True, "$ne": None}}, {"_id": 1}):
            return f
    return None


def _daily_players(challenges, players, dates: List[str]) -> Dict[str, dict]:
    if not dates:
        return {}
    picks = {c["date"]: c.get("player_id") for c in challenges.find(
        {"kind": "daily", "date": {"$in": dates}}, {"date": 1, "player_id": 1, "_id": 0})}
    oids = []
    for pid in picks.values():
        try:
            oids.append(ObjectId(pid))
        except Exception:
            continue
    docs = {str(p["_id"]): p for p in players.find(
        {"_id": {"$in": oids}}, {"name": 1, "league": 1, "college": 1, **{f: 1 for f in TIER_FIELDS}})}
    out = {}
    for d, pid in picks.items():
        p = docs.get(pid)
        if p:
            tier = next((p[f] for f in TIER_FIELDS if p.get(f) not in (None, "")), None)
            out[d] = {"name": p.get("name"), "league": p.get("league"), "college": p.get("college"), "tier": tier}
    return out


def run(frm: str, to: str, events, players=None, challenges=None, min_plays: int = 3) -> dict:
    """Compute every analytics block for [frm, to] (inclusive YYYY-MM-DD)."""
    days = date_span(frm, to)
    daily_rows = _agg(events, pipeline_daily_results(frm, to))
    summary = summarize_days(
        days,
        _agg(events, pipeline_plays(frm, to)),
        _agg(events, pipeline_active(frm, to)),
        _agg(events, pipeline_active_total(frm, to)),
        daily_rows,
    )
    hardest = hardest_dailies(daily_rows, min_plays=min_plays)
    by_day_wrong = wrong_guesses_by_day(_agg(events, pipeline_daily_wrong_guesses(frm, to)))
    names = {}
    if players is not None and challenges is not None:
        try:
            names = _daily_players(challenges, players, [h["date"] for h in hardest])
        except Exception:
            names = {}
    for h in hardest:
        h["player"] = names.get(h["date"])
        h["top_wrong"] = by_day_wrong.get(h["date"], [])

    player_tier_rows = []
    if players is not None:
        field = _tier_field(players)
        if field:
            player_tier_rows = _agg(players, pipeline_player_tiers(field))

    totals = {
        "active_sum": sum(r["active"] for r in summary),
        "plays": {m: sum(r["plays"][m] for r in summary) for m in MODES},
        "daily_finishes": sum(r["daily_finishes"] for r in summary),
        "daily_wins": sum(r["daily_wins"] for r in summary),
        "guesses": sum(r["guesses"] for r in summary),
    }
    totals["daily_win_rate"] = round(totals["daily_wins"] / totals["daily_finishes"], 4) if totals["daily_finishes"] else None

    return {
        "range": {"from": frm, "to": to, "days": len(days)},
        "days": summary,
        "totals": totals,
        "guess_distribution": guess_distribution(daily_rows),
        "hardest_dailies": hardest,
        "wrong_guesses": top_wrong_guesses(_agg(events, pipeline_wrong_guesses(frm, to))),
        "scores": score_distribution(_agg(events, pipeline_scores(frm, to))),
        "tiers": tier_mix(_agg(events, pipeline_tiers(frm, to)), player_tier_rows),
    }


# --------------------------------------------------------------------------
# Public Daily stats ("1,204 opened · 1,010 finished · 62% solved")
# --------------------------------------------------------------------------

DAILY_PLAYER_TYPES = ["daily_start", "daily_finish"]


def pipeline_daily_players(day: str) -> list:
    """Distinct players (client hashes) who started or finished the Daily on
    `day`, at any difficulty. One output row: ``{"_id": None, "n": ...}``."""
    return [
        {"$match": {"d": day, "t": {"$in": DAILY_PLAYER_TYPES}, "c": {"$exists": True}}},
        {"$group": {"_id": "$c"}},
        {"$group": {"_id": None, "n": {"$sum": 1}}},
    ]


def pipeline_daily_finishers(day: str) -> list:
    """Distinct players who finished the Daily on `day` (won or lost). The
    solve rate is solvers over finishers, so players still mid-round don't
    pull it down in the morning."""
    return [
        {"$match": {"d": day, "t": "daily_finish", "c": {"$exists": True}}},
        {"$group": {"_id": "$c"}},
        {"$group": {"_id": None, "n": {"$sum": 1}}},
    ]


def pipeline_daily_solvers(day: str) -> list:
    """Distinct players who won the Daily on `day` at least once."""
    return [
        {"$match": {"d": day, "t": "daily_finish", "w": True, "c": {"$exists": True}}},
        {"$group": {"_id": "$c"}},
        {"$group": {"_id": None, "n": {"$sum": 1}}},
    ]


def _count(rows: Iterable[dict]) -> int:
    return sum(r.get("n", 0) for r in rows)


def daily_stats(player_rows: Iterable[dict], finisher_rows: Iterable[dict], solver_rows: Iterable[dict]) -> dict:
    """``{"players", "finished", "solved"}`` from the three pipelines above,
    kept consistent: solved <= finished <= players (a finish without a start
    still counts as a player)."""
    players = _count(player_rows)
    finished = min(_count(finisher_rows), players)
    solved = min(_count(solver_rows), finished)
    return {"players": players, "finished": finished, "solved": solved}


def solved_rate(finished: int, solved: int) -> Optional[int]:
    """Share of finishers who solved it, as a whole percent, or None when
    nobody has finished. Never shows 0% when someone solved it, or 100% when
    someone didn't."""
    if finished <= 0:
        return None
    pct = (solved * 200 + finished) // (2 * finished)  # half up, like Math.round; round() is half-even
    if solved > 0 and pct == 0:
        return 1
    if solved < finished and pct == 100:
        return 99
    return pct


# --------------------------------------------------------------------------
# Solved in X ("Better than 64% of today's players")
# --------------------------------------------------------------------------

# Guesses a daily_result can record (events.MAX_GUESSES). Anything outside
# 1..this can't be a real round and is left out.
MAX_RESULT_GUESSES = 10


def pipeline_daily_results_by_hash(day: str) -> list:
    """Server-written Daily results on `day`, one per player: the first
    result each client hash got (by insertion order), so a replay in another
    tab adds nothing. Grouped by (won, guesses), so the output is a handful
    of rows. Every Daily player is compared with every other, whatever the
    round's difficulty."""
    return [
        {"$match": {"d": day, "t": "daily_result", "c": {"$exists": True}}},
        {"$sort": {"_id": 1}},
        {"$group": {"_id": "$c", "w": {"$first": "$w"}, "g": {"$first": "$g"}}},
        {"$group": {"_id": {"w": "$w", "g": "$g"}, "n": {"$sum": 1}}},
    ]


def solved_in_distribution(rows: Iterable[dict]) -> Optional[dict]:
    """``{"finished", "solvedIn", "missed"}`` for the day, or None when
    nobody has a result. ``solvedIn[i]`` counts solves in ``i + 1`` guesses,
    and is as long as the most guesses any result used, so a day's bars
    cover every guess count somebody reached. Rows that can't be a real
    result are left out."""
    solves: Dict[int, int] = {}
    missed, longest = 0, 0
    for r in rows:
        key = r.get("_id") or {}
        won, g, n = key.get("w"), key.get("g"), r.get("n", 0)
        if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
            continue
        if isinstance(g, bool) or not isinstance(g, int) or not 1 <= g <= MAX_RESULT_GUESSES:
            continue
        if won is True:
            solves[g] = solves.get(g, 0) + n
        elif won is False:
            missed += n
        else:
            continue
        longest = max(longest, g)
    if longest == 0:
        return None
    solved_in = [solves.get(i + 1, 0) for i in range(longest)]
    return {"finished": sum(solved_in) + missed, "solvedIn": solved_in, "missed": missed}


def public_results(results: Optional[dict], min_players: int) -> Optional[dict]:
    """The response's ``results``: null below the player floor."""
    if not results or results["finished"] < min_players:
        return None
    return {"finished": results["finished"], "solvedIn": list(results["solvedIn"]), "missed": results["missed"]}


def run_daily_stats(day: str, events, timeout_ms: int = 3000) -> dict:
    def agg(pipeline):
        return list(events.aggregate(pipeline, maxTimeMS=timeout_ms))

    stats = daily_stats(
        agg(pipeline_daily_players(day)),
        agg(pipeline_daily_finishers(day)),
        agg(pipeline_daily_solvers(day)),
    )
    stats["results"] = solved_in_distribution(agg(pipeline_daily_results_by_hash(day)))
    return stats


# --------------------------------------------------------------------------
# Self-reported streak, win-rate and games-played buckets ("Top 15%")
# --------------------------------------------------------------------------

BUCKET_FIELDS = {
    "currentStreak": ("cs", events_mod.STREAK_BUCKETS),
    "longestStreak": ("ls", events_mod.STREAK_BUCKETS),
    "winRate": ("wr", events_mod.WIN_RATE_BUCKETS),
    "played": ("gp", events_mod.PLAYED_BUCKETS),
}


def pipeline_daily_buckets(day: str) -> list:
    """The stat buckets each player reported with their first Daily finish on
    `day` that carried them: one row per client hash, so replaying in another
    tab or at another difficulty doesn't count twice. ``_id`` order is insert
    order, so ``$first`` after the sort is the earliest finish."""
    return [
        {"$match": {"d": day, "t": "daily_finish", "c": {"$exists": True}, "ls": {"$exists": True}}},
        {"$sort": {"_id": 1}},
        {"$group": {"_id": "$c", **{key: {"$first": f"${key}"} for key, _ in BUCKET_FIELDS.values()}}},
    ]


def daily_buckets(rows: Iterable[dict]) -> dict:
    """``{"reported": n, "currentStreak": [...], ...}``: how many of `day`'s
    finishers reported each bucket. Each list has one count per bucket, in
    bucket order. Rows with an out-of-range index (not possible through
    validation) are skipped."""
    counts = {name: [0] * len(buckets) for name, (_, buckets) in BUCKET_FIELDS.items()}
    reported = 0
    for r in rows:
        idx = {name: r.get(key) for name, (key, _) in BUCKET_FIELDS.items()}
        if not all(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(counts[name])
                   for name, i in idx.items()):
            continue
        reported += 1
        for name, i in idx.items():
            counts[name][i] += 1
    return {"reported": reported, **counts}


def run_daily_buckets(day: str, events, timeout_ms: int = 3000) -> dict:
    return daily_buckets(events.aggregate(pipeline_daily_buckets(day), maxTimeMS=timeout_ms))
