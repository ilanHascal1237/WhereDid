"""Recompute every player's `college_colors` hint from the stored hex colors.

The ESPN sync rewrites `college_colors` for every player on a current
roster, but only when it runs (data older than 7 days, or a manual sync),
and never for players no longer on a roster (`active: false`), who can still
appear as a past daily's answer. This script applies the current naming
rules (app/services/colors.py) to every stored player, using the
`college_espn_id` and `college_colors_hex` already in the database, so no
ESPN calls are made.

It is a dry run by default: it prints old -> new for each college that
would change. Pass --write to apply the changes.

Run:
    cd backend
    python ./scripts/recolor_colleges.py           # dry run
    python ./scripts/recolor_colleges.py --write   # apply

It uses MONGODB_URL / DATABASE_NAME from the environment or backend/.env,
the same as the API. A running API caches the mascot-mode college list
until its next sync or restart, so restart it after --write.
"""

import argparse
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402


def plan_updates(coll) -> list:
    """[(college_espn_id, college, old, new, hex, players)] for colleges whose
    stored hint differs from what the current rules give."""
    from app.services.colors import college_colors

    groups = coll.aggregate([
        {"$match": {"source": "espn", "college_espn_id": {"$ne": None}}},
        {"$group": {
            "_id": {"id": "$college_espn_id", "hex": "$college_colors_hex",
                    "colors": "$college_colors"},
            "college": {"$first": "$college"},
            "players": {"$sum": 1},
        }},
    ])
    changes = []
    for g in groups:
        key = g["_id"]
        new = college_colors(key["id"], key.get("hex") or [])
        if new != key.get("colors"):
            changes.append((key["id"], g["college"], key.get("colors"), new,
                            key.get("hex"), g["players"]))
    return sorted(changes, key=lambda c: (c[1] or "", c[0]))


def apply_updates(coll, changes: list) -> int:
    modified = 0
    for college_id, _, old, new, hex_values, _ in changes:
        modified += coll.update_many(
            {"source": "espn", "college_espn_id": college_id, "college_colors_hex": hex_values,
             "college_colors": old},
            {"$set": {"college_colors": new}},
        ).modified_count
    return modified


def _safe_target(url: str, database: str) -> str:
    """Host and database name only: never print credentials."""
    parts = urlsplit(url)
    return f"{parts.hostname or '?'}{':' + str(parts.port) if parts.port else ''}/{database}"


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write", action="store_true",
                        help="apply the changes (default: dry run, print only)")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    from app.config import get_settings
    from app.db import MongoDB, get_players_collection

    settings = get_settings()
    print(f"Target: {_safe_target(settings.mongodb_url, settings.database_name)}")
    print("Mode: WRITE" if args.write else "Mode: dry run (pass --write to apply)")
    try:
        MongoDB.connect_db()
        coll = get_players_collection()
        changes = plan_updates(coll)
        for college_id, college, old, new, hex_values, players in changes:
            print(f"  {college} [{college_id}] {'/'.join(hex_values or []) or 'no hex'}: "
                  f"{old!r} -> {new!r} ({players} players)")
        print(f"{len(changes)} college(s) to update")
        if args.write and changes:
            print(f"Updated {apply_updates(coll, changes)} player(s)")
    finally:
        MongoDB.close_db()


if __name__ == "__main__":
    main()
