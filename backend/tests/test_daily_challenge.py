"""Tests for the daily-challenge date logic and storage.

The clock is pinned by patching `app.services.datetime` with a subclass whose
now() returns a fixed instant, and Mongo collections are small in-memory
fakes, so these run without a database and regardless of the host's TZ.
"""
import os
import time
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from bson.objectid import ObjectId
from pymongo.errors import DuplicateKeyError

from app import config, services
from app.services import GameService, InvalidInputError, game_today, validate_challenge_date


def _frozen(instant_utc: datetime):
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant_utc.astimezone(tz) if tz else instant_utc.replace(tzinfo=None)
    return FrozenDatetime


# 02:00 UTC on Mar 10 is still the evening of Mar 9 in New York
INSTANT = datetime(2026, 3, 10, 2, 0, tzinfo=timezone.utc)


def _set_tz(monkeypatch, tz):
    monkeypatch.setenv("GAME_TZ", tz)
    config.reset_settings()


class TestGameToday:
    def test_uses_game_tz_not_utc(self, monkeypatch):
        _set_tz(monkeypatch, "America/New_York")
        with patch("app.services.datetime", _frozen(INSTANT)):
            assert game_today() == "2026-03-09"

    def test_other_zone(self, monkeypatch):
        _set_tz(monkeypatch, "Asia/Tokyo")
        with patch("app.services.datetime", _frozen(INSTANT)):
            assert game_today() == "2026-03-10"

    @pytest.mark.skipif(not hasattr(time, "tzset"), reason="tzset is POSIX-only")
    def test_independent_of_host_tz(self, monkeypatch):
        _set_tz(monkeypatch, "America/New_York")
        expected = datetime.now(config.get_settings().tz).strftime("%Y-%m-%d")
        old = os.environ.get("TZ")
        try:
            for host_tz in ("UTC", "Pacific/Kiritimati", "Pacific/Pago_Pago"):
                os.environ["TZ"] = host_tz
                time.tzset()
                assert game_today() == expected
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()


class TestValidateChallengeDate:
    @pytest.fixture(autouse=True)
    def _clock(self):
        with patch("app.services.datetime", _frozen(INSTANT)):
            yield

    def test_none_means_today(self):
        assert validate_challenge_date(None) == "2026-03-09"

    def test_past_date_accepted(self):
        assert validate_challenge_date("2025-06-01") == "2025-06-01"

    def test_whitespace_trimmed(self):
        assert validate_challenge_date(" 2026-03-09 ") == "2026-03-09"

    @pytest.mark.parametrize("bad", ["2026-3-9", "20260309", "yesterday", "2026-03-09T00:00", ""])
    def test_malformed_rejected(self, bad):
        with pytest.raises(InvalidInputError, match="YYYY-MM-DD"):
            validate_challenge_date(bad)

    def test_impossible_date_rejected(self):
        with pytest.raises(InvalidInputError, match="valid calendar date"):
            validate_challenge_date("2026-02-30")

    def test_too_early_rejected(self):
        with pytest.raises(InvalidInputError, match="on or after"):
            validate_challenge_date("2024-12-31")

    def test_future_rejected(self):
        # Already Mar 10 in UTC, but not yet in New York
        with pytest.raises(InvalidInputError, match="future"):
            validate_challenge_date("2026-03-10")


# ---------------------------------------------------------------------------
# GameService.get_daily_challenge storage
# ---------------------------------------------------------------------------

class _UpdateResult:
    def __init__(self, upserted_id):
        self.upserted_id = upserted_id


class _FakeChallenges:
    """Supports find_one / delete_one / update_one(upsert, $setOnInsert)."""

    def __init__(self, docs=None, race_with=None):
        self.docs = list(docs or [])
        # Simulates another request inserting this doc just before our upsert
        self.race_with = race_with

    def find_one(self, query):
        return next((d for d in self.docs if all(d.get(k) == v for k, v in query.items())), None)

    def delete_one(self, query):
        self.docs = [d for d in self.docs if d["_id"] != query["_id"]]

    def update_one(self, key, update, upsert=False):
        if self.race_with:
            self.docs.append({"_id": ObjectId(), **key, **self.race_with})
            self.race_with = None
        if self.find_one(key):
            return _UpdateResult(None)
        new_id = ObjectId()
        self.docs.append({"_id": new_id, **key, **update["$setOnInsert"]})
        return _UpdateResult(new_id)


class _FakePlayers:
    def __init__(self, players):
        self.players = {p["_id"]: p for p in players}

    def find_one(self, query):
        return self.players.get(query["_id"])


def _player(name):
    return {"_id": ObjectId(), "name": name, "college": "Duke"}


class TestGetDailyChallenge:
    DATE = "2026-01-15"

    def _run(self, challenges, players, picked):
        with patch("app.services.get_daily_challenges_collection", return_value=challenges), \
             patch("app.services.get_players_collection", return_value=_FakePlayers(players)), \
             patch.object(GameService, "_pick_daily_player", return_value=picked), \
             patch("app.services.datetime", _frozen(INSTANT)):
            return GameService.get_daily_challenge(self.DATE)

    def test_returns_stored_pick(self):
        stored, other = _player("Stored"), _player("Other")
        challenges = _FakeChallenges([{"_id": ObjectId(), "kind": "daily", "date": self.DATE, "player_id": str(stored["_id"])}])
        result = self._run(challenges, [stored, other], picked=other)
        assert result == {"date": self.DATE, "player": stored}

    def test_first_request_stores_pick(self):
        picked = _player("Picked")
        challenges = _FakeChallenges()
        result = self._run(challenges, [picked], picked=picked)
        assert result["player"] is picked
        assert challenges.find_one({"kind": "daily", "date": self.DATE})["player_id"] == str(picked["_id"])

    def test_concurrent_insert_wins(self):
        mine, theirs = _player("Mine"), _player("Theirs")
        challenges = _FakeChallenges(race_with={"player_id": str(theirs["_id"])})
        result = self._run(challenges, [mine, theirs], picked=mine)
        assert result["player"] is theirs

    def test_duplicate_key_on_upsert_returns_stored_pick(self):
        """Two upserts racing on a new date: with the unique (kind, date)
        index the loser's upsert raises DuplicateKeyError, and it must then
        serve the winner's stored pick rather than its own."""
        mine, theirs = _player("Mine"), _player("Theirs")
        challenges = _FakeChallenges()

        def racing_upsert(key, update, upsert=False):
            challenges.docs.append({"_id": ObjectId(), **key, "player_id": str(theirs["_id"])})
            raise DuplicateKeyError("E11000 duplicate key error")

        challenges.update_one = racing_upsert
        result = self._run(challenges, [mine, theirs], picked=mine)
        assert result == {"date": self.DATE, "player": theirs}
        assert len(challenges.docs) == 1

    def test_duplicate_key_with_same_pick_keeps_it(self):
        picked = _player("Same")
        challenges = _FakeChallenges()

        def racing_upsert(key, update, upsert=False):
            challenges.docs.append({"_id": ObjectId(), **key, **update["$setOnInsert"]})
            raise DuplicateKeyError("E11000 duplicate key error")

        challenges.update_one = racing_upsert
        assert self._run(challenges, [picked], picked=picked)["player"] is picked

    def test_inactive_stored_player_still_resolves(self):
        """Retired players are flagged inactive, not deleted, so a past
        daily keeps its player."""
        stored = {**_player("Retired"), "active": False}
        challenges = _FakeChallenges([{"_id": ObjectId(), "kind": "daily", "date": self.DATE, "player_id": str(stored["_id"])}])
        assert self._run(challenges, [stored], picked=_player("Other"))["player"] is stored

    def test_removed_player_is_repicked(self):
        picked = _player("New")
        challenges = _FakeChallenges([{"_id": ObjectId(), "kind": "daily", "date": self.DATE, "player_id": str(ObjectId())}])
        result = self._run(challenges, [picked], picked=picked)
        assert result["player"] is picked
        assert len(challenges.docs) == 1

    def test_invalid_date_never_touches_db(self):
        with patch("app.services.get_daily_challenges_collection") as coll:
            with pytest.raises(InvalidInputError):
                GameService.get_daily_challenge("not-a-date")
        coll.assert_not_called()


class TestRandomPlayerNoData:
    def test_empty_pool_raises_data_not_ready(self):
        class Empty:
            def aggregate(self, pipeline):
                return iter([])

            def find(self, *args, **kwargs):
                return iter([])
        with patch("app.services.get_players_collection", return_value=Empty()):
            with pytest.raises(services.DataNotReadyError):
                GameService.get_random_player("NBA", "easy")


class TestInactivePlayersExcluded:
    """Every selection query skips players flagged active=false."""

    def _players(self):
        coll = MagicMock()
        coll.find.return_value.sort.return_value = iter([])
        coll.count_documents.return_value = 0
        coll.aggregate.return_value = iter([])
        return coll

    def _queries(self, coll):
        return [c.args[0] for c in coll.find.call_args_list] + \
               [c.args[0] for c in coll.count_documents.call_args_list] + \
               [c.args[0][0]["$match"] for c in coll.aggregate.call_args_list]

    def test_daily_pick(self):
        coll = self._players()
        challenges = MagicMock()
        challenges.find.return_value = []
        with patch("app.services.get_players_collection", return_value=coll), \
             patch("app.services.get_daily_challenges_collection", return_value=challenges):
            with pytest.raises(services.DataNotReadyError):
                GameService._pick_daily_player("2026-01-15")
        queries = self._queries(coll)
        assert queries and all(q.get("active") == {"$ne": False} for q in queries)

    def test_endless_pick(self):
        coll = MagicMock()
        coll.find.return_value = []
        coll.aggregate.return_value = iter([])
        with patch("app.services.get_players_collection", return_value=coll):
            with pytest.raises(services.DataNotReadyError):
                GameService.get_random_player("NBA", "medium", [str(ObjectId())])
        queries = self._queries(coll)
        assert queries and all(q.get("active") == {"$ne": False} for q in queries)

    def test_mascot_round_listing(self):
        coll = MagicMock()
        coll.aggregate.return_value = iter([])
        with patch("app.services.get_players_collection", return_value=coll):
            with pytest.raises(services.DataNotReadyError):
                services.MascotService.get_round("hard")
        assert coll.aggregate.call_args.args[0][0]["$match"]["active"] == {"$ne": False}
