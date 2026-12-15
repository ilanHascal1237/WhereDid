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
