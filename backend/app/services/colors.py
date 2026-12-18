"""Turn ESPN college color hex values into readable hint text.

Pure functions only (no I/O), so the naming rules are easy to unit test.

ESPN gives each college a primary and an alternate hex color. They are
named by:
  1. an override table of official color names, keyed by the college's
     ESPN id, for schools whose real names differ from the nearest color
     ("Black and Gold" for Iowa, "Cardinal and Gold" for Iowa State...);
  2. otherwise, per hex: very dark, low-chroma colors are "Black", and the
     rest go to the nearest named color by distance in OKLab, a perceptual
     color space that tracks how different colors look far better than raw
     RGB (in RGB, ESPN's near-black #231f20 is closer to dark green than to
     black).
"""

import math
import re
from typing import Iterable, Optional

# Named colors with one or more anchor shades each (sRGB). A name can have
# several anchors so e.g. both bright gold (#fcd116) and old/Vegas gold
# (#ceb888) read as "Gold".
NAMED_COLOR_ANCHORS = [
    ("Black", (0, 0, 0)),
    ("White", (255, 255, 255)),
    ("Gray", (128, 128, 128)),
    ("Silver", (192, 192, 192)),
    ("Red", (220, 20, 30)),
    ("Red", (186, 12, 47)),  # Pantone 200 C, e.g. Georgia and Ohio State
    ("Crimson", (158, 27, 50)),
    ("Maroon", (110, 20, 40)),
    ("Maroon", (80, 0, 0)),
    ("Orange", (255, 120, 0)),
    ("Orange", (240, 80, 20)),
    ("Burnt Orange", (191, 87, 0)),
    ("Gold", (252, 200, 30)),
    ("Gold", (200, 160, 50)),
    ("Gold", (206, 184, 136)),
    ("Gold", (150, 125, 70)),
    ("Yellow", (255, 240, 0)),
    ("Green", (0, 128, 60)),
    ("Dark Green", (0, 70, 40)),
    ("Navy", (0, 34, 85)),
    ("Navy", (12, 35, 64)),
    ("Blue", (0, 85, 150)),
    ("Royal Blue", (0, 60, 160)),
    ("Light Blue", (100, 170, 230)),
    ("Purple", (80, 40, 130)),
    ("Purple", (51, 0, 111)),
    ("Brown", (100, 60, 30)),
    ("Teal", (0, 128, 128)),
]

# Lightness and chroma here are on the scaled OKLab axes (see rgb_to_oklab).
# Anything darker than BLACK_LIGHTNESS reads as black whatever its tint
# (#000e00, #04091c). Up to BLACK_MAX_LIGHTNESS, a color with little chroma
# is still black: ESPN's near-blacks #231f20 (L≈24), #27251f (L≈27) and
# #2c2a29 (L≈29). Navies like #0c2340 (L≈26) have chroma ≥ 6 and stay navy.
BLACK_LIGHTNESS = 20.0
BLACK_MAX_LIGHTNESS = 30.0
BLACK_MAX_CHROMA = 4.0

# Colors with less chroma than this are neutrals, named by lightness alone
# (so a charcoal like #4d4d4d can't land on a dark green or brown).
NEUTRAL_MAX_CHROMA = 2.5
NEUTRALS_BY_LIGHTNESS = [(32.0, "Black"), (68.0, "Gray"), (92.0, "Silver"), (101.0, "White")]

# Official color names, checked before any hex matching. Keyed by the
# college's ESPN team id (`college.id` on an ESPN athlete, stored as
# `college_espn_id` on players): it is stable, unlike display names.
COLLEGE_COLOR_OVERRIDES = {
    "2294": "Black and Gold",       # Iowa
    "66": "Cardinal and Gold",      # Iowa State
    "30": "Cardinal and Gold",      # USC
    "24": "Cardinal and White",     # Stanford
    "130": "Maize and Blue",        # Michigan
    "52": "Garnet and Gold",        # Florida State
    "154": "Old Gold and Black",    # Wake Forest
    "2509": "Old Gold and Black",   # Purdue
    "2724": "Yellow and Black",     # Wichita State
    "2572": "Black and Gold",       # Southern Miss
    "166": "Crimson and White",     # New Mexico State
    "194": "Scarlet and Gray",      # Ohio State
    "225": "Brown and Red",         # Brown
    # Found reviewing the production recolor on 2026-12-16: the nearest
    # anchor read these as Royal Blue, Maroon and Crimson.
    "2617": "Purple and White",     # Stephen F. Austin
    "2329": "Brown and White",      # Lehigh
    "113": "Maroon and White",      # Massachusetts
    # Found reviewing the remaining names by eye on 2026-12-18: computed as
    # Blue and Red, Orange, and Light Blue and Silver.
    "2305": "Crimson and Blue",     # Kansas
    "2885": "Red and White",        # NJIT
    "2352": "Green and Gray",       # Loyola Maryland
}


def _hex_to_rgb(hex_value: Optional[str]) -> Optional[tuple]:
    if not hex_value:
        return None
    hex_value = hex_value.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", hex_value):
        return None
    return tuple(int(hex_value[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_oklab(rgb: tuple) -> tuple:
    """sRGB (0-255) -> OKLab, scaled so lightness runs 0-100.

    OKLab is a perceptual color space: straight-line distance in it tracks
    how different two colors look, and unlike CIELAB it keeps blues from
    drifting toward purple.
    """
    def linear(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in rgb)
    l = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (
        100 * (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s),
        100 * (1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s),
        100 * (0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s),
    )


_ANCHOR_LABS = [(name, rgb_to_oklab(rgb)) for name, rgb in NAMED_COLOR_ANCHORS]


def color_name(hex_value: Optional[str]) -> Optional[str]:
    """Name one hex color ('e00122' or '#e00122'); None if it isn't valid."""
    rgb = _hex_to_rgb(hex_value)
    if rgb is None:
        return None
    lab = rgb_to_oklab(rgb)
    lightness, a, b = lab
    chroma = math.hypot(a, b)
    if lightness < BLACK_LIGHTNESS or (lightness < BLACK_MAX_LIGHTNESS and chroma < BLACK_MAX_CHROMA):
        return "Black"
    if chroma < NEUTRAL_MAX_CHROMA:
        return next(name for limit, name in NEUTRALS_BY_LIGHTNESS if lightness < limit)
    return min(_ANCHOR_LABS, key=lambda anchor: math.dist(lab, anchor[1]))[0]


def college_colors(college_id: Optional[str], colors_hex: Iterable[str]) -> Optional[str]:
    """Hint text like 'Red and Black' for a college, or None if unknown."""
    override = COLLEGE_COLOR_OVERRIDES.get(str(college_id)) if college_id is not None else None
    if override:
        return override
    names = []
    for hex_value in colors_hex or []:
        name = color_name(hex_value)
        if name and name not in names:
            names.append(name)
    return " and ".join(names) or None
