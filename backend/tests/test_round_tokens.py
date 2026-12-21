"""Signed round tokens (app/roundtoken.py) and the routes that use them.

The answer may only be revealed for a token whose round is over; these
tests cover forging, expiry, misuse and the HTTP flow for each mode.
"""
import base64
import json
import time
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from bson.objectid import ObjectId
from fastapi.testclient import TestClient

import main
from app import config, roundtoken
from app.roundtoken import DAILY, ENDLESS, LOST, MASCOT, PLAYING, WON, Round, RoundTokenError
from app.services import DAILY_DIFFICULTY, DAILY_MAX_GUESSES

client = TestClient(main.app)

PLAYER = {
    "_id": ObjectId(),
    "name": "Stephen Curry",
    "league": "NBA",
    "image_url": "u",
    "college": "Davidson",
    "college_logo": "logo.png",
}
PID = str(PLAYER["_id"])
TODAY = "2026-12-15"


@pytest.fixture(autouse=True)
def _fixed_secret(monkeypatch):
    monkeypatch.setenv("ROUND_TOKEN_SECRET", "s" * 64)
    config.reset_settings()
    roundtoken.reset_dev_secret()
    yield
    roundtoken.reset_dev_secret()


def _round(**overrides) -> Round:
    base = dict(mode=DAILY, target=PID, difficulty="medium", max_guesses=4,
                expires=int(time.time()) + 3600, date=TODAY)
    return Round(**{**base, **overrides})


def _payload(token: str) -> dict:
    body = token.split(".")[0]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def _repack(token: str, **changes) -> str:
    """Edit the payload but keep the original signature."""
    data = {**_payload(token), **changes}
    body = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).rstrip(b"=")
    return f"{body.decode()}.{token.split('.')[1]}"


# --- token unit tests ---------------------------------------------------

class TestToken:
    def test_round_trip(self):
        r = _round(guesses=2)
        assert roundtoken.verify(roundtoken.issue(r)) == r

    def test_size_is_compact(self):
        token = roundtoken.issue(_round(guesses=5, max_guesses=6, outcome=LOST))
        assert len(token) <= 160
        assert set(token) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")

    def test_edited_payload_rejected(self):
        token = roundtoken.issue(_round())
        for change in ({"o": "w"}, {"g": 0, "x": 99}, {"t": str(ObjectId())}, {"e": 2**40}):
            with pytest.raises(RoundTokenError, match="Invalid"):
                roundtoken.verify(_repack(token, **change))

    def test_wrong_signature_rejected(self):
        token = roundtoken.issue(_round())
        body, sig = token.split(".")
        flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
        for bad in (f"{body}.{flipped}", f"{body}.", body, f"{body}.{sig}.x", "", "é.é"):
            with pytest.raises(RoundTokenError):
                roundtoken.verify(bad)

    def test_other_secret_rejected(self, monkeypatch):
        token = roundtoken.issue(_round())
        monkeypatch.setenv("ROUND_TOKEN_SECRET", "t" * 64)
        config.reset_settings()
        with pytest.raises(RoundTokenError, match="Invalid"):
            roundtoken.verify(token)

    def test_expired_rejected(self):
        token = roundtoken.issue(_round(expires=int(time.time()) - 1))
        with pytest.raises(RoundTokenError, match="expired"):
            roundtoken.verify(token)

    def test_daily_expiry_is_end_of_game_day_plus_grace(self):
        tz = ZoneInfo("America/New_York")
        now = datetime(2026, 12, 15, 20, 0, tzinfo=tz)
        expected = datetime(2026, 12, 16, 2, 0, tzinfo=tz)
        assert roundtoken.daily_expiry("2026-12-15", now) == int(expected.timestamp())

    def test_past_daily_gets_ttl_from_now(self):
        tz = ZoneInfo("America/New_York")
        now = datetime(2026, 12, 15, 20, 0, tzinfo=tz)
        assert roundtoken.daily_expiry("2026-01-01", now) == int((now + roundtoken.ROUND_TTL).timestamp())

    def test_yesterday_just_before_grace_ends_still_gets_full_ttl(self):
        tz = ZoneInfo("America/New_York")
        now = datetime(2026, 12, 16, 1, 59, 50, tzinfo=tz)  # grace for 12-15 ends at 02:00
        assert roundtoken.daily_expiry("2026-12-15", now) == int((now + roundtoken.ROUND_TTL).timestamp())

    def test_record_guess_outcomes(self):
        r = _round(max_guesses=2)
        r = roundtoken.record_guess(r, False)
        assert (r.guesses, r.outcome) == (1, PLAYING)
        assert roundtoken.record_guess(r, True).outcome == WON
        assert roundtoken.record_guess(r, False).outcome == LOST

    def test_dev_secret_generated_when_unset(self, monkeypatch):
        monkeypatch.delenv("ROUND_TOKEN_SECRET")
        config.reset_settings()
        token = roundtoken.issue(_round())
        assert roundtoken.verify(token).target == PID
        roundtoken.reset_dev_secret()  # simulates a restart
        with pytest.raises(RoundTokenError):
            roundtoken.verify(token)


# --- HTTP: daily / endless ----------------------------------------------

def _find(pid):
    return PLAYER if pid == PID else None


@pytest.fixture
def db():
    with patch("app.services._find_player", side_effect=_find), \
         patch("app.routes.game.GameService.get_daily_challenge",
               return_value={"date": TODAY, "player": PLAYER}):
        yield


def _start(**params):
    resp = client.get("/game/daily-challenge", params=params)
    assert resp.status_code == 200
    return resp.json()


def _guess(token, college="Duke", pid=PID):
    return client.post("/game/guess", json={
        "player_id": pid, "guessed_college": college, "difficulty": "hard", "round_token": token,
    })


def _reveal(token, pid=PID):
    params = {"round_token": token} if token is not None else {}
    return client.get(f"/game/reveal/{pid}", params=params)


@pytest.mark.usefixtures("db")
class TestDailyFlow:
    def test_challenge_issues_token_without_answer(self):
        body = _start()
        assert "college" not in body["player"]
        assert "Davidson" not in body["roundToken"] and "Davidson" not in json.dumps(_payload(body["roundToken"]))
        r = roundtoken.verify(body["roundToken"])
        assert (r.mode, r.target, r.max_guesses, r.guesses, r.date) == (DAILY, PID, 4, 0, TODAY)
        assert r.difficulty == "standard"
        assert body["timeZone"] == "America/New_York"
        assert datetime.fromisoformat(body["nextResetAt"]).tzinfo is not None

    def test_reveal_without_token_is_403(self):
        resp = _reveal(None)
        assert resp.status_code == 403
        assert "token" in resp.json()["detail"]

    def test_reveal_before_end_is_403(self):
        token = _start()["roundToken"]
        resp = _reveal(token)
        assert resp.status_code == 403
        assert "over" in resp.json()["detail"]
        token = _guess(token).json()["roundToken"]  # one wrong, still playing
        assert _reveal(token).status_code == 403

    def test_loss_reveals_in_final_guess_and_via_endpoint(self):
        token = _start()["roundToken"]
        for i in range(4):
            body = _guess(token, f"Wrong {i}").json()
            token = body["roundToken"]
            assert body["guessesUsed"] == i + 1
            if i < 3:
                assert body["outcome"] == "playing" and body["player"] is None
        assert body["outcome"] == "lost"
        assert body["player"]["college"] == "Davidson"
        resp = _reveal(token)
        assert resp.status_code == 200
        assert resp.json()["college"] == "Davidson"

    @pytest.mark.parametrize("difficulty, max_guesses", [("easy", 6), ("medium", 4), ("hard", 3)])
    def test_round_started_before_the_standard_daily_still_finishes(self, difficulty, max_guesses):
        token = roundtoken.issue(roundtoken.new_round(DAILY, PID, difficulty, max_guesses, date=TODAY))
        for i in range(max_guesses):
            body = _guess(token, f"Wrong {i}").json()
            token = body["roundToken"]
            assert body["outcome"] == ("lost" if i == max_guesses - 1 else "playing")

    def test_win_reveals(self):
        token = _start()["roundToken"]
        body = _guess(token, "Davidson College").json()
        assert body["correct"] and body["outcome"] == "won"
        assert body["player"]["college"] == "Davidson"
        assert _reveal(body["roundToken"]).status_code == 200

    def test_daily_result_written_once_when_the_round_ends(self, monkeypatch):
        from app.analytics import hooks
        queued = []
        monkeypatch.setattr(hooks.writer, "enqueue", lambda doc, **kw: queued.append(doc))
        token = _start()["roundToken"]
        token = _guess(token, "Wrong 0").json()["roundToken"]
        assert [d for d in queued if d["t"] == "daily_result"] == []  # still playing
        _guess(token, "Davidson")
        results = [d for d in queued if d["t"] == "daily_result"]
        # From the token: the Daily's standard difficulty, 2 guesses, won.
        assert results == [{"t": "daily_result", "m": "daily", "d": TODAY, "w": True, "g": 2, "df": DAILY_DIFFICULTY,
                            "lg": "NBA"}]

    def test_daily_result_on_a_loss(self, monkeypatch):
        from app.analytics import hooks
        queued = []
        monkeypatch.setattr(hooks.writer, "enqueue", lambda doc, **kw: queued.append(doc))
        token = _start()["roundToken"]
        for i in range(DAILY_MAX_GUESSES):
            token = _guess(token, f"Wrong {i}").json()["roundToken"]
        results = [d for d in queued if d["t"] == "daily_result"]
        assert [(d["w"], d["g"]) for d in results] == [(False, DAILY_MAX_GUESSES)]

    def test_guess_after_round_over_is_409(self):
        token = _guess(_start()["roundToken"], "Davidson").json()["roundToken"]
        resp = _guess(token, "Duke")
        assert resp.status_code == 409
        assert "over" in resp.json()["detail"]

    def test_exceeding_max_guesses_is_409(self):
        # Outcome forged back to "playing" fails the signature; a genuine
        # token can't hold guesses >= max while playing, but check anyway.
        r = _round(max_guesses=3, guesses=3)
        resp = _guess(roundtoken.issue(r))
        assert resp.status_code == 409
        assert "No guesses left" in resp.json()["detail"]

    def test_replaying_an_old_token_does_not_unlock_reveal(self):
        start = _start()["roundToken"]
        _guess(start)
        # Reusing the start token is allowed (same as starting over) but its
        # outcome is still "playing", so reveal stays closed.
        assert _reveal(_guess(start).json()["roundToken"]).status_code == 403

    def test_wrong_target_rejected(self):
        token = _start()["roundToken"]
        other = str(ObjectId())
        assert _guess(token, pid=other).status_code == 403
        finished = roundtoken.issue(_round(outcome=LOST, guesses=4))
        assert _reveal(finished, pid=other).status_code == 403

    def test_mascot_token_cannot_reveal_player(self):
        token = roundtoken.issue(_round(mode=MASCOT, outcome=LOST, guesses=1, date=None))
        assert _reveal(token).status_code == 403

    def test_tampered_token_rejected(self):
        token = _start()["roundToken"]
        assert _guess(_repack(token, g=0, x=50)).status_code == 403
        assert _reveal(_repack(token, o="l")).status_code == 403

    def test_expired_token_rejected(self):
        token = roundtoken.issue(_round(expires=int(time.time()) - 5))
        resp = _guess(token)
        assert resp.status_code == 403
        assert "expired" in resp.json()["detail"]

    def test_used_param_is_ignored(self):
        # `used` (resume a pre-token game) was removed; the round starts fresh
        # and one wrong guess doesn't end it or reveal the answer.
        token = _start(used=10)["roundToken"]
        assert roundtoken.verify(token).guesses == 0
        body = _guess(token, "").json()
        assert body["outcome"] == "playing" and body["guessesUsed"] == 1
        assert body["player"] is None

    def test_guess_without_token_is_403(self):
        for token in (None, ""):
            resp = _guess(token)
            assert resp.status_code == 403
            assert "token" in resp.json()["detail"]
        resp = client.post("/game/guess", json={
            "player_id": PID, "guessed_college": "Davidson", "difficulty": "hard",
        })
        assert resp.status_code == 403
        assert "Davidson" not in resp.text


@pytest.mark.usefixtures("db")
class TestEndlessFlow:
    def _next(self):
        with patch("app.routes.game.GameService.get_random_player", return_value=PLAYER), \
             patch("app.routes.game.GameService.get_hints", return_value=[]):
            return client.get("/game/endless/next").json()

    def test_single_guess_round_reveals_on_miss(self):
        body = self._next()
        r = roundtoken.verify(body["roundToken"])
        assert (r.mode, r.max_guesses) == (ENDLESS, 1)
        assert _reveal(body["roundToken"]).status_code == 403
        res = _guess(body["roundToken"], "").json()  # skip
        assert res["outcome"] == "lost" and res["player"]["college"] == "Davidson"
        assert _guess(res["roundToken"]).status_code == 409


# --- HTTP: mascot -------------------------------------------------------

COLLEGE = {"_id": "2", "mascot": "Wildcats", "college": "Kentucky", "logo": "k.png"}


class TestMascotFlow:
    def _next(self, difficulty="hard"):
        with patch("app.routes.game.MascotService.get_round", return_value=(COLLEGE, [])):
            return client.get("/game/mascot/next", params={"difficulty": difficulty}).json()

    def _guess(self, token, guess="Duke", college_id="2", difficulty="hard", correct=False):
        with patch("app.routes.game.MascotService.check_guess", return_value=(correct, COLLEGE)) as check:
            resp = client.post("/game/mascot/guess", json={
                "college_id": college_id, "guessed_college": guess,
                "difficulty": difficulty, "round_token": token,
            })
        return resp, check

    def test_round_token_and_reveal_after_guess(self):
        body = self._next()
        assert "college" not in body["college"]
        resp, _ = self._guess(body["roundToken"])
        assert resp.status_code == 200
        data = resp.json()
        assert data["outcome"] == "lost" and data["college"]["college"] == "Kentucky"
        again, _ = self._guess(data["roundToken"])
        assert again.status_code == 409

    def test_token_difficulty_wins_over_body(self):
        body = self._next(difficulty="easy")
        _, check = self._guess(body["roundToken"], difficulty="hard")
        assert check.call_args.args[2] == "easy"

    def test_wrong_target_rejected(self):
        resp, _ = self._guess(self._next()["roundToken"], college_id="99")
        assert resp.status_code == 403

    def test_guess_without_token_is_403(self):
        for token in (None, ""):
            resp, check = self._guess(token, correct=True)
            assert resp.status_code == 403
            assert "token" in resp.json()["detail"]
            assert "Kentucky" not in resp.text
            check.assert_not_called()
        resp = client.post("/game/mascot/guess", json={
            "college_id": "2", "guessed_college": "Kentucky", "difficulty": "hard",
        })
        assert resp.status_code == 403
