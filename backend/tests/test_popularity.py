"""Tests for app.services.popularity: the recognizability score, tiers, and
fame-aware player selection (plus its fallback to the experience rules).

No MongoDB or network: selection runs against a tiny in-memory fake that
understands just the query operators the services use.
"""
import random
from collections import Counter
from unittest.mock import patch

import pytest
from bson.objectid import ObjectId

from app.services import GameService, popularity as P, public_player


# ---------------------------------------------------------------------------
# Minimal in-memory Mongo fake
# ---------------------------------------------------------------------------

def _matches(doc, query):
    for key, cond in query.items():
        value = doc.get(key)
        if isinstance(cond, dict):
            for op, arg in cond.items():
                if op == "$in" and value not in arg:
                    return False
                if op == "$nin" and value in arg:
                    return False
                if op == "$ne" and value == arg:
                    return False
                if op == "$gte" and (value is None or value < arg):
                    return False
                if op == "$lt" and (value is None or value >= arg):
                    return False
        elif value != cond:
            return False
    return True


class _Cursor(list):
    def sort(self, key, direction=1):
        return _Cursor(sorted(self, key=lambda d: d[key], reverse=direction < 0))

    def skip(self, n):
        return _Cursor(self[n:])

    def limit(self, n):
        return _Cursor(self[:n])

    def __next__(self):
        if not self:
            raise StopIteration
        return self.pop(0)


class FakeCollection:
    def __init__(self, docs):
        self.docs = list(docs)

    def find(self, query=None, projection=None):
        found = [d for d in self.docs if _matches(d, query or {})]
        if projection:
            found = [{k: d.get(k) for k in ["_id", *projection]} for d in found]
        return _Cursor(found)

    def find_one(self, query):
        return next(iter(self.find(query)), None)

    def count_documents(self, query):
        return len(self.find(query))

    def aggregate(self, pipeline):
        match = next((s["$match"] for s in pipeline if "$match" in s), {})
        return iter(self.find(match)[:1])


def _player(name, league="NFL", tier=None, popularity=None, experience=5, position="WR"):
    doc = {
        "_id": ObjectId(),
        "name": name,
        "league": league,
        "college": "Somewhere",
        "position": position,
        "experience": experience,
    }
    if tier is not None:
        doc["tier"] = tier
        doc["popularity"] = popularity
    return doc


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

class TestScorePlayer:
    def test_starting_franchise_qb_is_a_star(self):
        score, tier, reasons = P.score_player("NFL", "QB", 10, 0, 50_000_000)
        assert score == 100
        assert tier == "star"
        assert "Starting QB" in reasons
        assert "Max-contract player" in reasons

    def test_well_paid_starting_lineman_is_not_a_star(self):
        score, tier, reasons = P.score_player("NFL", "G", 10, 0, 30_000_000)
        assert tier != "star"
        assert score < P.score_player("NFL", "WR", 10, 0, 30_000_000)[0]
        assert any("Low-profile" in r for r in reasons)

    def test_long_snapper_veteran_is_deep(self):
        assert P.score_player("NFL", "LS", 12, 0, 1_500_000)[1] == "deep"

    def test_unknown_rookie_backup_is_deep(self):
        assert P.score_player("NFL", "WR", 0, None, 0) == (0, "deep", [])

    def test_long_tenured_backup_no_longer_counts_as_star(self):
        # 12 seasons used to qualify for daily/easy on experience alone
        _, tier, _ = P.score_player("NFL", "TE", 12, 2, 1_500_000)
        assert tier in ("role", "deep")

    def test_curated_name_is_floored_into_star_tier(self):
        score, tier, reasons = P.score_player("NBA", "G", 1, None, 0, curated=True)
        assert score == P.CURATED_FLOOR
        assert tier == "star"
        assert reasons[0] == "Household name"

    def test_curated_does_not_lower_a_higher_score(self):
        assert P.score_player("NFL", "QB", 10, 0, 50_000_000, curated=True)[0] == 100

    def test_nba_positions_are_not_discounted(self):
        assert P.position_factor("NBA", "C") == 1.0
        assert P.position_factor("NFL", "C") < 0.5

    def test_unknown_nfl_position_gets_default_factor(self):
        assert P.position_factor("NFL", "XYZ") == P.DEFAULT_POSITION_FACTOR
        assert P.position_factor("NFL", None) == P.DEFAULT_POSITION_FACTOR

    def test_score_is_clamped_to_0_100(self):
        for args in [("NFL", "QB", 99, 0, 10**9), ("NBA", "G", -3, None, -5)]:
            assert 0 <= P.score_player(*args)[0] <= 100


class TestComponents:
    def test_salary_points_bounds_and_log_scale(self):
        assert P.salary_points("NFL", None) == 0
        assert P.salary_points("NFL", 900_000) == 0
        assert P.salary_points("NFL", 45_000_000) == P.SALARY_POINTS
        assert P.salary_points("NFL", 90_000_000) == P.SALARY_POINTS
        # log scale: going from $1M to $5M is worth more than $40M to $45M
        assert P.salary_points("NFL", 5_000_000) > (
            P.salary_points("NFL", 45_000_000) - P.salary_points("NFL", 40_000_000)
        )

    def test_nba_salary_floor_is_higher(self):
        assert P.salary_points("NBA", 1_900_000) == 0
        assert P.salary_points("NFL", 1_900_000) > 0

    def test_experience_is_capped(self):
        assert P.experience_points(None) == 0
        assert P.experience_points(P.EXPERIENCE_CAP) == P.EXPERIENCE_POINTS
        assert P.experience_points(20) == P.EXPERIENCE_POINTS

    def test_depth_points(self):
        assert P.depth_points(0) == P.STARTER_POINTS
        assert P.depth_points(1) == P.BACKUP_POINTS
        assert P.depth_points(2) == P.depth_points(None) == 0

    @pytest.mark.parametrize("score,tier", [(100, "star"), (70, "star"), (69, "starter"),
                                            (45, "starter"), (44, "role"), (20, "role"),
                                            (19, "deep"), (0, "deep")])
    def test_tier_thresholds(self, score, tier):
        assert P.tier_for(score) == tier


class TestDepthRanks:
    CHART = {"depthchart": [
        {"name": "3WR 1TE", "positions": {
            "qb": {"athletes": [{"id": "1"}, {"id": "2"}]},
            "wr1": {"athletes": [{"id": "3"}, {"id": "2"}]},
        }},
        {"name": "Special Teams", "positions": {
            "kr": {"athletes": [{"id": "4"}]},
            "pk": {"athletes": [{"id": "5"}]},
        }},
    ]}

    def test_first_listed_is_starter_and_best_rank_wins(self):
        ranks = P.depth_ranks(self.CHART)
        assert ranks["1"] == 0 and ranks["3"] == 0
        assert ranks["2"] == 1

    def test_returners_dont_count_but_kickers_do(self):
        ranks = P.depth_ranks(self.CHART)
        assert "4" not in ranks
        assert ranks["5"] == 0

    def test_missing_chart_is_empty(self):
        assert P.depth_ranks(None) == {}
        # A failed/missing chart is None (unknown), not {} (nobody listed)
        assert P.fetch_depth_ranks(lambda url: None, "b", "football/nfl", "12") is None
        assert P.fetch_depth_ranks(lambda url: {"depthchart": []}, "b", "football/nfl", "12") == {}

    def test_fetch_builds_the_depthcharts_url(self):
        seen = []
        P.fetch_depth_ranks(lambda url: seen.append(url) or self.CHART, "https://x", "football/nfl", "12")
        assert seen == ["https://x/football/nfl/teams/12/depthcharts"]


class TestPopularityFields:
    ATHLETE = {
        "id": "3139477",
        "displayName": "Patrick Mahomes",
        "position": {"abbreviation": "QB"},
        "experience": {"years": 10},
        "jersey": "15",
        "debutYear": 2017,
        "contract": {"salary": 56_750_000},
        "contracts": [{"salary": 10_551_152}, {"salary": 70_000_000}, {"salary": None}],
        "_depth_rank": 0,
    }

    def test_max_salary_uses_career_high(self):
        assert P.max_salary(self.ATHLETE) == 70_000_000
        assert P.max_salary({}) == 0

    def test_fields_for_a_star(self):
        with patch("app.services.popularity.curated_stars", return_value={}):
            fields = P.popularity_fields(self.ATHLETE, "NFL")
        assert fields["popularity"] == 100
        assert fields["tier"] == "star"
        assert fields["starter"] is True
        assert fields["notable"] is True
        assert fields["jersey"] == "15"
        assert fields["debut_year"] == 2017

    def test_curated_list_promotes_a_player(self):
        rookie = {"id": "9", "displayName": "Cooper Flagg", "position": {"abbreviation": "F"},
                  "experience": {"years": 0}}
        with patch("app.services.popularity.curated_stars", return_value={"NBA": {"cooper flagg"}}):
            fields = P.popularity_fields(rookie, "NBA")
            other_league = P.popularity_fields(rookie, "NFL")
        assert fields["tier"] == "star" and fields["notable"] is True
        assert other_league["tier"] == "deep"
        assert fields["starter"] is False and fields["depth_rank"] is None

    def test_name_normalization(self):
        assert P._norm_name("Ja'Marr Chase") == P._norm_name("JaMarr  chase")
        assert P._norm_name("Marvin Harrison Jr.") == "marvin harrison"
        assert P._norm_name("Kenneth Walker III") == "kenneth walker"

    def test_bundled_stars_file_loads(self):
        P.curated_stars.cache_clear()
        stars = P.curated_stars()
        assert set(stars) == {"NBA", "NFL"}  # "_comment" key is ignored
        assert "patrick mahomes" in stars["NFL"]
        assert "stephen curry" in stars["NBA"]


class TestPublicFields:
    PLAYER = {"_id": "x", "name": "A", "league": "NFL", "image_url": "", "college": "Duke",
              "team": "Kansas City Chiefs", "position": "QB", "jersey": "15", "tier": "star",
              "popularity": 97, "fame_reasons": ["Starting QB"], "experience": 9, "notable": True}

    def test_pre_reveal_adds_context_but_no_college_or_score(self):
        payload = public_player(self.PLAYER)
        assert payload["team"] == "Kansas City Chiefs"
        assert payload["tier"] == "star"
        assert "college" not in payload
        assert "popularity" not in payload and "fameReasons" not in payload

    def test_reveal_adds_score_details(self):
        payload = public_player(self.PLAYER, reveal=True)
        assert payload["college"] == "Duke"
        assert payload["popularity"] == 97
        assert payload["fameReasons"] == ["Starting QB"]
        assert payload["notable"] is True

    def test_unscored_player_is_tolerated(self):
        payload = public_player({"_id": "x"}, reveal=True)
        assert payload["tier"] is None and payload["fameReasons"] == []


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def _pool():
    return [
        _player("Star", tier="star", popularity=95),
        _player("Starter", tier="starter", popularity=55),
        _player("Role", tier="role", popularity=30),
        _player("Deep", tier="deep", popularity=5),
        _player("Hoop Star", league="NBA", tier="star", popularity=99, position="G"),
    ]


class TestSamplePlayer:
    BASE = {"college": {"$ne": None}, "league": "NFL", "position": {"$nin": ["LS", "P"]}}

    def _names(self, difficulty, docs=None, n=200, exclude=None):
        coll = FakeCollection(docs or _pool())
        random.seed(1)
        return Counter(P.sample_player(coll, dict(self.BASE), difficulty, exclude)["name"] for _ in range(n))

    def test_easy_draws_only_stars(self):
        assert set(self._names("easy")) == {"Star"}

    def test_medium_draws_star_and_starter(self):
        assert set(self._names("medium")) == {"Star", "Starter"}

    def test_hard_draws_everyone_but_deep(self):
        assert set(self._names("hard")) == {"Star", "Starter", "Role"}

    def test_league_filter_is_kept(self):
        assert "Hoop Star" not in self._names("easy")

    def test_sampling_is_weighted_toward_fame(self):
        counts = self._names("medium", n=500)
        assert counts["Star"] > counts["Starter"]

    def test_experience_filter_is_ignored_for_scored_players(self):
        coll = FakeCollection(_pool())
        match = {**self.BASE, "experience": {"$gte": 8}}
        assert P.sample_player(coll, match, "easy")["name"] == "Star"

    def test_seen_players_are_skipped_until_pool_runs_out(self):
        docs = _pool()
        star, starter = docs[0], docs[1]
        assert set(self._names("medium", docs, exclude=[star["_id"]])) == {"Starter"}
        # Every eligible player already seen -> repeats allowed
        assert self._names("easy", docs, exclude=[star["_id"]]) == Counter({"Star": 200})
        assert set(self._names("medium", docs, exclude=[star["_id"], starter["_id"]])) == {"Star", "Starter"}

    def test_returns_none_when_nothing_is_scored(self):
        coll = FakeCollection([_player("Old", experience=10)])
        assert P.sample_player(coll, dict(self.BASE), "easy") is None


class TestGetRandomPlayer:
    def test_uses_tiers_when_scored(self):
        coll = FakeCollection(_pool())
        with patch("app.services.get_players_collection", return_value=coll):
            assert GameService.get_random_player("NFL", "easy")["name"] == "Star"

    def test_falls_back_to_experience_rules_before_resync(self):
        coll = FakeCollection([_player("Rookie", experience=1), _player("Vet", experience=12)])
        with patch("app.services.get_players_collection", return_value=coll):
            assert GameService.get_random_player("NFL", "easy")["name"] == "Vet"


class TestDailyPick:
    BASE = {"college": {"$ne": None}, "league": "NFL", "position": {"$nin": ["LS", "P"]}}

    def _stars(self, n=6):
        return [_player(f"Star {i}", tier="star", popularity=70 + i) for i in range(n)]

    def test_only_stars_and_deterministic(self):
        coll = FakeCollection(self._stars() + _pool())
        first = P.pick_daily_player(coll, self.BASE, seed=42)
        again = P.pick_daily_player(coll, self.BASE, seed=42)
        assert first["_id"] == again["_id"]
        assert first["tier"] == "star" and first["league"] == "NFL"

    def test_recent_daily_players_are_skipped(self):
        stars = self._stars(3)
        coll = FakeCollection(stars)
        recent = [str(s["_id"]) for s in stars[:2]]
        for seed in range(20):
            assert P.pick_daily_player(coll, self.BASE, seed, recent)["_id"] == stars[2]["_id"]

    def test_repeats_allowed_when_every_star_was_recent(self):
        stars = self._stars(2)
        coll = FakeCollection(stars)
        assert P.pick_daily_player(coll, self.BASE, 7, [str(s["_id"]) for s in stars]) is not None

    def test_none_when_league_not_scored(self):
        coll = FakeCollection([_player("Old", experience=10)])
        assert P.pick_daily_player(coll, self.BASE, 1) is None

    def test_recent_ids_window(self):
        challenges = FakeCollection([
            {"_id": 1, "kind": "daily", "date": "2026-12-14", "player_id": "a"},
            {"_id": 2, "kind": "daily", "date": "2026-01-01", "player_id": "old"},
            {"_id": 3, "kind": "daily", "date": "2026-12-15", "player_id": "today"},
            {"_id": 4, "kind": "mascot", "date": "2026-12-13", "player_id": "m"},
        ])
        assert P.recent_daily_player_ids(challenges, "2026-12-15", days=30) == ["a"]
        assert P.recent_daily_player_ids(challenges, "not-a-date") == []


class TestGameServiceDaily:
    def _run(self, players, date="2026-12-15"):
        players_coll = FakeCollection(players)
        challenges = FakeCollection([])
        with patch("app.services.get_players_collection", return_value=players_coll), \
                patch("app.services.get_daily_challenges_collection", return_value=challenges):
            return GameService._pick_daily_player(date)

    def test_daily_player_is_a_star_from_the_seeded_league(self):
        players = _pool() + [_player("NBA Role", league="NBA", tier="role", popularity=30)]
        chosen = self._run(players)
        assert chosen["tier"] == "star"
        # same date, same pick
        assert self._run(players)["_id"] == chosen["_id"]

    def test_falls_back_to_experience_rules_before_resync(self):
        players = [_player("Kid", league=lg, experience=1) for lg in ("NBA", "NFL")]
        players += [_player(f"Vet {lg}", league=lg, experience=10) for lg in ("NBA", "NFL")]
        assert self._run(players)["name"].startswith("Vet")
