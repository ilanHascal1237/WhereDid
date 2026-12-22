"""Hand-kept fixes for gaps in ESPN's college data.

Keyed by the college name as ESPN gives it (the `college` field). Keep these
lists short: anything ESPN starts providing itself should come out.
"""

# Extra names a player may type for a school. ESPN calls the University of
# Mississippi "Ole Miss" and never "Mississippi", so a player typing the
# official name was marked wrong.
EXTRA_ALIASES = {
    "Ole Miss": ["Mississippi"],
}

# Conference to use when ESPN's team record has none (Temple's standing
# summary comes back without one).
FALLBACK_CONFERENCES = {
    "Temple": "American Conference",
}


def extra_aliases(college) -> list:
    return list(EXTRA_ALIASES.get(college or "", []))


def fallback_conference(college):
    return FALLBACK_CONFERENCES.get(college or "")
