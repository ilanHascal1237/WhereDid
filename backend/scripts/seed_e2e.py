"""Wipe and load the fixed dataset used by the Playwright end-to-end tests.

The data lives in frontend/e2e/fixtures/seed.json, which the tests also read,
so they know every player's college, each school's mascot and today's Daily
answer. Player ids are fixed, so a re-seed produces identical documents.

Besides the players, it stores the Daily pick (the fixture's `dailyPlayerId`)
for yesterday, today and tomorrow in GAME_TZ, so a run that crosses midnight
still knows the answer.

Only databases whose name ends in `_e2e` are touched; anything else is
refused, so this can't wipe a real or preview database by mistake.

Run from backend/ (the Playwright config does this for you):
    MONGODB_URL=mongodb://127.0.0.1:27017 DATABASE_NAME=wheredid_e2e \\
        python scripts/seed_e2e.py
    python scripts/seed_e2e.py --drop     # just drop the database
"""

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bson import ObjectId  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import MongoDB, ensure_indexes  # noqa: E402

DEFAULT_FIXTURE = ROOT.parent / "frontend" / "e2e" / "fixtures" / "seed.json"


def player_docs(fixture: dict, now: datetime) -> list:
    colleges = fixture["colleges"]
    docs = []
    for p in fixture["players"]:
        college = colleges[p["college"]]
        docs.append({
            "_id": ObjectId(p["id"]),
            "name": p["name"],
            "league": p["league"],
            "team": p["team"],
            "position": p["position"],
            "jersey": p["jersey"],
            # No headshots or logos: the tests must never reach the network.
            "image_url": None,
            "college": p["college"],
            "college_aliases": college["aliases"],
            "college_espn_id": college["espnId"],
            "college_colors": college["colors"],
            "college_conference": college["conference"],
            "college_mascot": college["mascot"],
            "college_logo": None,
            "experience": p["experience"],
            "popularity": p["popularity"],
            "tier": p["tier"],
            "notable": p["tier"] == "star",
            "fame_reasons": ["E2E fixture"],
            "active": True,
            # Not "espn", so needs_sync() never sees fresh ESPN data; AUTO_SYNC
            # must be off for the e2e backend.
            "source": "e2e",
            "updated_at": now,
        })
    return docs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--drop", action="store_true", help="drop the e2e database and exit")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.database_name.endswith("_e2e"):
        print(
            f"Refusing to touch database {settings.database_name!r}: "
            "set DATABASE_NAME to a name ending in _e2e (e.g. wheredid_e2e).",
            file=sys.stderr,
        )
        return 2

    MongoDB.connect_db()
    try:
        client = MongoDB.client
        client.drop_database(settings.database_name)
        if args.drop:
            print(f"Dropped {settings.database_name}")
            return 0

        fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
        now = datetime.now(timezone.utc)
        db = MongoDB.get_db()
        db["players"].insert_many(player_docs(fixture, now))

        today = datetime.now(settings.tz).date()
        dates = [(today + timedelta(days=d)).isoformat() for d in (-1, 0, 1)]
        db["daily_challenges"].insert_many([
            {"kind": "daily", "date": d, "player_id": fixture["dailyPlayerId"], "created_at": now}
            for d in dates
        ])
        ensure_indexes()
        print(
            f"Seeded {settings.database_name}: {len(fixture['players'])} players, "
            f"daily {fixture['dailyPlayerId']} for {', '.join(dates)} ({settings.game_tz})"
        )
        return 0
    finally:
        MongoDB.close_db()


if __name__ == "__main__":
    sys.exit(main())
