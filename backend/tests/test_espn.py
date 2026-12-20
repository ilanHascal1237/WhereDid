"""Tests for espn.py robustness: HTTP timeouts/retries, the sync lock and
status, and staleness checks. Network and Mongo are patched out."""
import threading
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.services import espn


class _Resp:
    def __init__(self, body: bytes):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(code):
    return urllib.error.HTTPError("http://x", code, "err", {}, None)


@pytest.fixture(autouse=True)
def _no_sleep():
    with patch("app.services.espn.time.sleep"):
        yield


class TestGetJson:
    def test_passes_configured_timeout(self, monkeypatch):
        monkeypatch.setenv("ESPN_TIMEOUT_SECONDS", "7")
        from app import config
        config.reset_settings()
        with patch("urllib.request.urlopen", return_value=_Resp(b'{"ok": 1}')) as urlopen:
            assert espn._get_json("http://x") == {"ok": 1}
        assert urlopen.call_args.kwargs["timeout"] == 7.0

    def test_retries_timeouts_then_gives_up(self):
        with patch("urllib.request.urlopen", side_effect=TimeoutError()) as urlopen:
            assert espn._get_json("http://x", retries=2) is None
        assert urlopen.call_count == 3

    def test_recovers_after_transient_error(self):
        side = [urllib.error.URLError("reset"), ConnectionResetError(), _Resp(b'{"a": 2}')]
        with patch("urllib.request.urlopen", side_effect=side):
            assert espn._get_json("http://x", retries=2) == {"a": 2}

    def test_404_returns_none_without_retry(self):
        with patch("urllib.request.urlopen", side_effect=_http_error(404)) as urlopen:
            assert espn._get_json("http://x") is None
        assert urlopen.call_count == 1

    def test_403_not_retried(self):
        with patch("urllib.request.urlopen", side_effect=_http_error(403)) as urlopen:
            assert espn._get_json("http://x") is None
        assert urlopen.call_count == 1

    @pytest.mark.parametrize("code", [429, 500, 503])
    def test_429_and_5xx_retried(self, code):
        with patch("urllib.request.urlopen", side_effect=_http_error(code)) as urlopen:
            assert espn._get_json("http://x", retries=1) is None
        assert urlopen.call_count == 2

    def test_bad_json_returns_none(self):
        with patch("urllib.request.urlopen", return_value=_Resp(b"<html>")):
            assert espn._get_json("http://x", retries=0) is None


class TestSyncLock:
    def test_second_concurrent_sync_is_rejected(self):
        started, release = threading.Event(), threading.Event()

        def slow_sync(leagues, log):
            started.set()
            release.wait(5)
            return 42

        with patch("app.services.espn._sync_players", side_effect=slow_sync):
            t = threading.Thread(target=espn.sync_players)
            t.start()
            assert started.wait(5)
            assert espn.is_sync_running()
            with pytest.raises(espn.SyncInProgressError):
                espn.sync_players()
            release.set()
            t.join(5)
        assert not espn.is_sync_running()
        assert espn.sync_state["last_player_count"] == 42
        assert espn.sync_state["last_error"] is None

    def test_failure_records_error_and_releases_lock(self):
        with patch("app.services.espn._sync_players", side_effect=RuntimeError("ESPN down")):
            with pytest.raises(RuntimeError):
                espn.sync_players()
        assert espn.sync_state["last_error"] == "ESPN down"
        assert espn.sync_state["running"] is False
        assert not espn.is_sync_running()

    def test_empty_espn_response_raises(self):
        with patch("app.services.espn.fetch_team_ids", return_value=[]):
            with pytest.raises(Exception, match="no players"):
                espn.sync_players(log=lambda msg: None)


def _coll_with_newest(updated_at):
    coll = MagicMock()
    coll.find_one.return_value = None if updated_at is None else {"updated_at": updated_at}
    return coll


class TestNeedsSync:
    def test_no_data_needs_sync(self):
        with patch("app.services.espn.get_players_collection", return_value=_coll_with_newest(None)):
            assert espn.needs_sync() is True

    def test_fresh_aware_data_does_not(self):
        fresh = datetime.now(timezone.utc) - timedelta(days=1)
        with patch("app.services.espn.get_players_collection", return_value=_coll_with_newest(fresh)):
            assert espn.needs_sync() is False

    def test_stale_data_needs_sync(self):
        stale = datetime.now(timezone.utc) - timedelta(days=8)
        with patch("app.services.espn.get_players_collection", return_value=_coll_with_newest(stale)):
            assert espn.needs_sync() is True

    def test_naive_datetime_treated_as_utc(self):
        naive = (datetime.now(timezone.utc) - timedelta(days=1)).replace(tzinfo=None)
        with patch("app.services.espn.get_players_collection", return_value=_coll_with_newest(naive)):
            assert espn.needs_sync() is False
            assert espn.last_synced_at().tzinfo is timezone.utc


class TestSyncIfNeeded:
    def test_skips_when_fresh(self):
        with patch("app.services.espn.needs_sync", return_value=False), \
             patch("app.services.espn.sync_players") as sync:
            assert espn.sync_if_needed() is True
        sync.assert_not_called()

    def test_runs_when_stale(self):
        with patch("app.services.espn.needs_sync", return_value=True), \
             patch("app.services.espn.sync_players") as sync:
            assert espn.sync_if_needed() is True
        sync.assert_called_once()

    def test_db_error_is_swallowed(self):
        with patch("app.services.espn.needs_sync", side_effect=Exception("mongo down")):
            assert espn.sync_if_needed() is False

    def test_in_progress_is_not_an_error(self):
        with patch("app.services.espn.needs_sync", return_value=True), \
             patch("app.services.espn.sync_players", side_effect=espn.SyncInProgressError()):
            assert espn.sync_if_needed() is True


class TestSyncLoop:
    @pytest.fixture(autouse=True)
    def _indexes_ok(self):
        with patch("app.services.espn.ensure_indexes_once", return_value=True) as ensure:
            self.ensure = ensure
            yield

    def test_zero_interval_runs_once(self):
        with patch("app.services.espn.sync_if_needed", return_value=True) as check:
            espn.sync_loop(threading.Event(), timedelta(0))
        check.assert_called_once()

    def test_stops_when_event_set(self):
        stop = threading.Event()
        stop.set()
        with patch("app.services.espn.sync_if_needed") as check:
            espn.sync_loop(stop, timedelta(hours=6))
        check.assert_not_called()

    def test_retries_sooner_after_error(self):
        stop = MagicMock()
        stop.is_set.side_effect = [False, True]
        with patch("app.services.espn.sync_if_needed", return_value=False):
            espn.sync_loop(stop, timedelta(hours=6))
        stop.wait.assert_called_once_with(espn.SYNC_RETRY_AFTER_ERROR.total_seconds())


# ---------------------------------------------------------------------------
# Full sync against an in-memory players collection
# ---------------------------------------------------------------------------

def _matches(doc, query):
    for key, cond in query.items():
        value = doc.get(key)
        if isinstance(cond, dict):
            if "$in" in cond and value not in cond["$in"]:
                return False
            if "$ne" in cond and value == cond["$ne"]:
                return False
        elif value != cond:
            return False
    return True


class _Result:
    def __init__(self, n):
        self.modified_count = self.deleted_count = n


class _FakePlayersColl:
    def __init__(self, docs=()):
        self.docs = [dict(d) for d in docs]

    def by_id(self, espn_id):
        return next(d for d in self.docs if d.get("espn_id") == espn_id)

    def find(self, query, projection=None):
        return [dict(d) for d in self.docs if _matches(d, query)]

    def count_documents(self, query):
        return len(self.find(query))

    def bulk_write(self, ops, ordered=True):
        for op in ops:
            existing = next((d for d in self.docs if _matches(d, op._filter)), None)
            if existing is None:
                existing = {}
                self.docs.append(existing)
            existing.update(op._doc["$set"])

    def update_many(self, query, update):
        hits = [d for d in self.docs if _matches(d, query)]
        for d in hits:
            d.update(update["$set"])
        return _Result(len(hits))

    def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not _matches(d, query)]
        return _Result(before - len(self.docs))


def _athlete(aid, depth_rank=None, depth_unknown=False):
    a = {
        "id": aid,
        "displayName": f"Player {aid}",
        "college": {"id": "c1", "name": "Duke"},
        "position": {"abbreviation": "PG"},
        "experience": {"years": 5},
        "_team_name": "Team",
    }
    if depth_rank is not None:
        a["_depth_rank"] = depth_rank
    if depth_unknown:
        a["_depth_unknown"] = True
    return a


def _stored(aid, **extra):
    return {"espn_id": aid, "source": "espn", "league": "NBA", "name": f"Player {aid}", **extra}


def _run_sync(coll, rosters):
    """rosters: {team_id: list-of-athletes or None (failed fetch)}."""
    with patch("app.services.espn.fetch_team_ids", return_value=list(rosters)), \
         patch("app.services.espn.fetch_roster", side_effect=lambda league, tid: rosters[tid]), \
         patch("app.services.espn.fetch_college", return_value={"colors_hex": [], "conferences": {}}), \
         patch("app.services.espn.ensure_indexes"), \
         patch("app.services.espn.get_players_collection", return_value=coll):
        return espn.sync_players(["NBA"], log=lambda msg: None)


class TestRetireMissingPlayers:
    def test_complete_sync_flags_missing_players_inactive(self):
        coll = _FakePlayersColl([_stored(str(i)) for i in range(1, 11)])
        # 9 of 10 still on a roster: a complete sync within the 20% margin
        _run_sync(coll, {"t1": [_athlete(str(i)) for i in range(1, 10)]})
        assert coll.by_id("10")["active"] is False
        assert all(coll.by_id(str(i))["active"] is True for i in range(1, 10))

    def test_returning_player_is_reactivated(self):
        coll = _FakePlayersColl([_stored("1", active=False)])
        _run_sync(coll, {"t1": [_athlete("1")]})
        assert coll.by_id("1")["active"] is True

    def test_failed_roster_fetch_retires_nobody(self):
        coll = _FakePlayersColl([_stored(str(i)) for i in range(1, 11)])
        _run_sync(coll, {"t1": [_athlete(str(i)) for i in range(1, 10)], "t2": None})
        assert coll.by_id("10").get("active") is not False

    def test_large_drop_retires_nobody(self):
        coll = _FakePlayersColl([_stored(str(i)) for i in range(1, 11)])
        # Only 7 of 10 came back: looks like a partial ESPN response
        _run_sync(coll, {"t1": [_athlete(str(i)) for i in range(1, 8)]})
        assert all(coll.by_id(str(i)).get("active") is not False for i in range(8, 11))

    def test_other_leagues_untouched(self):
        nfl = {**_stored("99"), "league": "NFL"}
        coll = _FakePlayersColl([_stored("1"), nfl])
        _run_sync(coll, {"t1": [_athlete("1")]})
        assert coll.by_id("99").get("active") is not False

    def test_fetch_roster_reports_failure_as_none(self):
        with patch("app.services.espn._get_json", return_value=None):
            assert espn.fetch_roster("NBA", "1") is None


class TestDepthChartFailure:
    def test_failed_chart_keeps_stored_depth_rank(self):
        coll = _FakePlayersColl([
            _stored("1", depth_rank=0, starter=True),
            _stored("2", depth_rank=2),
        ])
        _run_sync(coll, {"t1": [_athlete("1", depth_unknown=True), _athlete("2", depth_unknown=True),
                                _athlete("3", depth_unknown=True)]})
        p1, p2, p3 = coll.by_id("1"), coll.by_id("2"), coll.by_id("3")
        assert p1["depth_rank"] == 0 and p1["starter"] is True
        assert "Starting PG" in p1["fame_reasons"]
        assert p2["depth_rank"] == 2 and p2["starter"] is False
        # New player with no history: unknown depth
        assert p3["depth_rank"] is None
        assert "_depth_unknown" not in p1

    def test_loaded_chart_still_overrides_stored_rank(self):
        coll = _FakePlayersColl([_stored("1", depth_rank=0, starter=True)])
        _run_sync(coll, {"t1": [_athlete("1")]})  # chart loaded; not listed
        assert coll.by_id("1")["depth_rank"] is None
        assert coll.by_id("1")["starter"] is False

    def test_fetch_roster_marks_athletes_when_chart_fails(self):
        roster = {"team": {"displayName": "T"}, "athletes": [{"id": "1"}]}
        with patch("app.services.espn._get_json", side_effect=[roster, None]):
            athletes = espn.fetch_roster("NBA", "1")
        assert athletes[0]["_depth_unknown"] is True
        assert "_depth_rank" not in athletes[0]


class TestIndexRetry:
    """Index creation that fails at boot is retried on each loop pass."""

    @pytest.fixture(autouse=True)
    def _fresh(self):
        from app import db
        db.reset_indexes_ready()
        yield
        db.reset_indexes_ready()

    def test_ensure_indexes_once_retries_until_success(self):
        from pymongo.errors import ServerSelectionTimeoutError
        from app import db
        calls = [ServerSelectionTimeoutError("down"), None]
        with patch("app.db.ensure_indexes", side_effect=calls) as ensure:
            assert db.ensure_indexes_once() is False
            assert db.ensure_indexes_once() is True
            assert db.ensure_indexes_once() is True  # no-op once created
        assert ensure.call_count == 2

    def test_loop_retries_indexes_each_pass_and_waits_less(self):
        stop = MagicMock()
        stop.is_set.side_effect = [False, False, True]
        with patch("app.services.espn.ensure_indexes_once", side_effect=[False, True]) as ensure, \
             patch("app.services.espn.sync_if_needed", return_value=True):
            espn.sync_loop(stop, timedelta(hours=6))
        assert ensure.call_count == 2
        waits = [c.args[0] for c in stop.wait.call_args_list]
        assert waits == [espn.SYNC_RETRY_AFTER_ERROR.total_seconds(), timedelta(hours=6).total_seconds()]

    def test_zero_interval_still_retries_indexes_until_they_exist(self):
        stop = MagicMock()
        stop.is_set.return_value = False
        with patch("app.services.espn.ensure_indexes_once", side_effect=[False, True]) as ensure, \
             patch("app.services.espn.sync_if_needed", return_value=True):
            espn.sync_loop(stop, timedelta(0))
        assert ensure.call_count == 2
        stop.wait.assert_called_once_with(espn.SYNC_RETRY_AFTER_ERROR.total_seconds())

    def test_without_auto_sync_loop_retries_indexes_then_ends(self):
        stop = MagicMock()
        stop.is_set.return_value = False
        with patch("app.services.espn.ensure_indexes_once", side_effect=[False, False, True]) as ensure, \
             patch("app.services.espn.sync_if_needed") as sync:
            espn.sync_loop(stop, timedelta(hours=6), sync=False)
        assert ensure.call_count == 3
        sync.assert_not_called()
        assert stop.wait.call_count == 2
