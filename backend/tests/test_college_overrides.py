"""Hand-kept college fixes (app/services/overrides.py) and turning away
guesses that name no known college without counting them."""
from unittest.mock import patch

import pytest
from bson.objectid import ObjectId
from fastapi.testclient import TestClient

import main
from app import roundtoken, services
from app.roundtoken import DAILY, MASCOT
from app.services import GameService, espn

client = TestClient(main.app)

OLE_MISS = {
    "_id": ObjectId(),
    "name": "A. J. Brown",
    "league": "NFL",
    "image_url": "u",
    "college": "Ole Miss",
    "college_aliases": ["MISS", "Ole Miss", "Ole Miss Rebels"],
    "college_logo": None,
}
MISS_STATE = {"college": "Mississippi State", "college_aliases": ["MSST", "Mississippi State Bulldogs"]}


class _GroupCollection:
    """Fake players collection for _load_known_forms: groups by college."""

    def __init__(self, docs):
        self.docs = docs

    def aggregate(self, pipeline):
        groups = {}
        for d in self.docs:
            if d.get("college") is None:
                continue
            g = groups.setdefault(d["college"], {"_id": d["college"], "college_aliases": []})
            g["college_aliases"].append(d.get("college_aliases"))
        return list(groups.values())


@pytest.fixture
def known(monkeypatch):
    """Load known colleges from a small fake collection instead of the
    autouse empty set."""
    monkeypatch.setattr(services, "_load_known_forms", services.__dict__["_load_known_forms_real"])
    with patch("app.services.get_players_collection",
               return_value=_GroupCollection([OLE_MISS, MISS_STATE, {"college": "Duke"}])):
        yield


# conftest replaces _load_known_forms; keep a handle on the real one.
services._load_known_forms_real = services._load_known_forms


class TestOleMiss:
    def _check(self, guess):
        with patch("app.services._find_player", return_value=OLE_MISS):
            return GameService.check_guess(str(OLE_MISS["_id"]), guess)[0]

    @pytest.mark.parametrize("guess", ["Mississippi", "mississippi", "University of Mississippi", "Ole Miss"])
    def test_accepted_names(self, guess):
        assert self._check(guess)

    def test_mississippi_state_is_not_ole_miss(self):
        assert not self._check("Mississippi State")

    def test_espn_sync_stores_the_alias(self):
        athlete = {"id": "1", "displayName": "A", "college": {"id": "145", "name": "Ole Miss"}}
        player = espn._build_player(athlete, "NFL", {"conferences": {}})
        assert "Mississippi" in player["college_aliases"]

    def test_suggestions_list_the_alias(self):
        colleges = ["Duke", "Mississippi State", "Ole Miss"]
        assert services.college_aliases_for_suggestions(colleges) == {"Mississippi": "Ole Miss"}
        assert services.college_aliases_for_suggestions(["Duke"]) == {}


class TestTempleConference:
    def test_sync_falls_back_when_espn_has_none(self):
        athlete = {"id": "2", "displayName": "B", "college": {"id": "218", "name": "Temple"}}
        player = espn._build_player(athlete, "NFL", {"conferences": {"NFL": None, "NBA": None}})
        assert player["college_conference"] == "American Conference"

    def test_espn_conference_wins(self):
        athlete = {"id": "2", "displayName": "B", "college": {"id": "218", "name": "Temple"}}
        player = espn._build_player(athlete, "NFL", {"conferences": {"NFL": "Big East"}})
        assert player["college_conference"] == "Big East"

    def test_hint_for_players_stored_before_the_fix(self):
        temple = {"_id": ObjectId(), "college": "Temple", "college_conference": None}
        with patch("app.services._find_player", return_value=temple):
            hints = GameService.get_hints(str(temple["_id"]), "easy")
        assert "Conference: American Conference" in hints


@pytest.mark.usefixtures("known")
class TestKnownCollege:
    @pytest.mark.parametrize("guess", ["Duke", "duke university", "Mississippi", "MSST", "Ole Miss Rebels"])
    def test_known(self, guess):
        assert services.is_known_college(guess)

    @pytest.mark.parametrize("guess", ["zzqx", "Dook", "Miss State"])
    def test_unknown(self, guess):
        assert not services.is_known_college(guess)

    def test_no_colleges_loaded_lets_everything_through(self, monkeypatch):
        monkeypatch.setattr(services, "_load_known_forms", lambda: set())
        services.invalidate_college_cache()
        assert services.is_known_college("zzqx")


@pytest.mark.usefixtures("known")
class TestUnknownGuessIsNotCounted:
    def _daily_token(self):
        r = roundtoken.new_round(DAILY, str(OLE_MISS["_id"]), "hard", 3, date="2026-12-15")
        return roundtoken.issue(r)

    def _guess(self, token, college):
        with patch("app.services._find_player", return_value=OLE_MISS):
            return client.post("/game/guess", json={
                "player_id": str(OLE_MISS["_id"]), "guessed_college": college,
                "difficulty": "hard", "round_token": token,
            })

    def test_junk_guess_is_422_and_free(self):
        resp = self._guess(self._daily_token(), "zzqx")
        assert resp.status_code == 422
        assert "zzqx" in resp.json()["detail"]
        assert "roundToken" not in resp.json()

    def test_known_wrong_guess_still_counts(self):
        body = self._guess(self._daily_token(), "Duke").json()
        assert body["correct"] is False and body["guessesUsed"] == 1

    def test_mississippi_wins(self):
        body = self._guess(self._daily_token(), "Mississippi").json()
        assert body["correct"] is True and body["outcome"] == "won"

    def test_empty_endless_skip_still_counts(self):
        r = roundtoken.new_round("endless", str(OLE_MISS["_id"]), "medium", max_guesses=1)
        body = self._guess(roundtoken.issue(r), "").json()
        assert body["outcome"] == "lost"

    def test_mascot_junk_guess_is_422(self):
        college = {"_id": "145", "mascot": "Rebels", "college": "Ole Miss"}
        token = roundtoken.issue(roundtoken.new_round(MASCOT, "145", "hard", max_guesses=1))
        with patch("app.routes.game.MascotService.check_guess", return_value=(False, college)):
            resp = client.post("/game/mascot/guess", json={
                "college_id": "145", "guessed_college": "zzqx", "difficulty": "hard",
                "round_token": token,
            })
        assert resp.status_code == 422
