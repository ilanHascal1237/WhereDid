"""College color hints from ESPN hex values (app/services/colors.py).

Hex values are the real ones ESPN returns for each school (team `color`
and `alternateColor`).
"""
import pytest

from app.services.colors import COLLEGE_COLOR_OVERRIDES, college_colors, color_name


@pytest.mark.parametrize("hex_value, expected", [
    # ESPN's near-blacks used to come out as "Dark Green" (plain RGB distance)
    ("231f20", "Black"),   # Iowa, New Mexico State, Southern Miss
    ("2c2a29", "Black"),   # Georgia, Wake Forest
    ("27251f", "Black"),   # Wichita State
    ("000e00", "Black"),   # very dark, slightly tinted
    ("000000", "Black"),
    # Real dark colors keep their hue
    ("173f35", "Dark Green"),  # Michigan State
    ("00274c", "Navy"),        # Michigan
    ("0c2340", "Navy"),        # UConn
    ("500000", "Maroon"),      # Texas A&M
    ("33006f", "Purple"),      # Washington
    # Golds read as gold, not yellow
    ("fcd116", "Gold"),        # Iowa
    ("ffc72a", "Gold"),        # Iowa State
    ("fdd023", "Gold"),        # LSU
    ("ceb888", "Gold"),        # Wake Forest / Purdue old gold
    # Ordinary colors don't regress
    ("af5c37", "Burnt Orange"),  # Texas
    ("f56600", "Orange"),        # Clemson
    ("fa4616", "Orange"),        # Florida
    ("ba0c2f", "Red"),           # Georgia
    ("e31937", "Red"),           # Nebraska
    ("9e1b32", "Crimson"),       # Alabama
    ("0051ba", "Blue"),          # Kansas
    ("ffffff", "White"),
    ("4d4d4d", "Gray"),          # Washington State
    ("a2aaad", "Silver"),        # UConn
])
def test_color_name(hex_value, expected):
    assert color_name(hex_value) == expected


@pytest.mark.parametrize("value", [None, "", "12345", "zzzzzz", "1234567"])
def test_color_name_rejects_invalid_hex(value):
    assert color_name(value) is None


def test_color_name_accepts_hash_and_uppercase():
    assert color_name("#BA0C2F") == "Red"


@pytest.mark.parametrize("college_id, colors_hex, expected", [
    # Overrides: official names that differ from the nearest color
    ("2294", ["231f20", "fcd116"], "Black and Gold"),        # Iowa
    ("66", ["ae192d", "ffc72a"], "Cardinal and Gold"),       # Iowa State
    ("154", ["ceb888", "2c2a29"], "Old Gold and Black"),     # Wake Forest
    ("2724", ["ffcd00", "27251f"], "Yellow and Black"),      # Wichita State
    ("2572", ["ffc72c", "231f20"], "Black and Gold"),        # Southern Miss
    ("166", ["7e141b", "231f20"], "Crimson and White"),      # New Mexico State
    ("2617", ["393996", "bec0c2"], "Purple and White"),      # Stephen F. Austin
    ("2329", ["6c2b2a", "b69e70"], "Brown and White"),       # Lehigh
    ("113", ["881c1c", "ffffff"], "Maroon and White"),       # Massachusetts
    # Computed from the hex values
    ("61", ["ba0c2f", "2c2a29"], "Red and Black"),           # Georgia
    ("127", ["173f35", "ffffff"], "Dark Green and White"),   # Michigan State
    ("251", ["af5c37", "ffffff"], "Burnt Orange and White"), # Texas
    ("333", ["9e1b32", "ffffff"], "Crimson and White"),      # Alabama
    ("41", ["0c2340", "a2aaad"], "Navy and Silver"),         # UConn
    ("99", ["461d76", "fdd023"], "Purple and Gold"),         # LSU
])
def test_college_colors(college_id, colors_hex, expected):
    assert college_colors(college_id, colors_hex) == expected


def test_override_wins_even_with_no_hex():
    assert college_colors("2294", []) == "Black and Gold"


def test_override_key_accepts_int_ids():
    assert college_colors(2294, ["231f20", "fcd116"]) == "Black and Gold"


def test_duplicate_names_are_merged_and_empty_is_none():
    assert college_colors("x", ["ba0c2f", "c9001f"]) == "Red"
    assert college_colors("x", []) is None
    assert college_colors(None, ["zzz"]) is None


def test_override_keys_are_string_ids():
    assert all(isinstance(k, str) and k.isdigit() for k in COLLEGE_COLOR_OVERRIDES)


def test_kansas_njit_and_loyola_maryland_use_official_names():
    assert college_colors("2305", ["0051ba", "e8000d"]) == "Crimson and Blue"
    assert college_colors("2885", ["d22630"]) == "Red and White"
    assert college_colors("2352", ["003d34", "d2d2d2"]) == "Green and Gray"
