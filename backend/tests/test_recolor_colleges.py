import importlib.util
import sys
from pathlib import Path
from unittest.mock import MagicMock

_path = Path(__file__).resolve().parents[1] / "scripts" / "recolor_colleges.py"
_spec = importlib.util.spec_from_file_location("recolor_colleges", _path)
recolor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(recolor)


def _group(cid, hex_values, colors, college="X", players=1):
    return {"_id": {"id": cid, "hex": hex_values, "colors": colors},
            "college": college, "players": players}


def test_plan_updates_only_lists_changed_colleges_sorted():
    coll = MagicMock()
    coll.aggregate.return_value = [
        _group("2294", ["fcd116"], "Yellow", "Iowa", 3),       # override -> change
        _group("1", ["000000"], "Black", "Same", 2),           # unchanged
        _group("66", [], None, "Iowa State", 1),               # override -> change
    ]
    changes = recolor.plan_updates(coll)
    assert [c[1] for c in changes] == ["Iowa", "Iowa State"]
    assert changes[0] == ("2294", "Iowa", "Yellow", "Black and Gold", ["fcd116"], 3)
    assert changes[1][3] == "Cardinal and Gold"


def test_plan_updates_handles_missing_hex():
    coll = MagicMock()
    coll.aggregate.return_value = [{"_id": {"id": "1", "colors": "Red"}, "college": "A", "players": 1}]
    changes = recolor.plan_updates(coll)
    assert changes[0][3] is None


def test_apply_updates_sums_modified_counts():
    coll = MagicMock()
    coll.update_many.return_value.modified_count = 4
    changes = [("2294", "Iowa", "Yellow", "Black and Gold", ["fcd116"], 4),
               ("66", "Iowa State", None, "Cardinal and Gold", [], 4)]
    assert recolor.apply_updates(coll, changes) == 8
    first = coll.update_many.call_args_list[0].args
    assert first[0]["college_espn_id"] == "2294"
    assert first[1] == {"$set": {"college_colors": "Black and Gold"}}


def test_safe_target_hides_credentials():
    out = recolor._safe_target("mongodb://user:secret@db.example.com:27017/x", "wd")
    assert out == "db.example.com:27017/wd"
    assert "secret" not in out
