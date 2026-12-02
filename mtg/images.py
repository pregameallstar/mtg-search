"""Image URL building and mana symbol rendering helpers.

ponytail: pure functions, no Flask dependency.
Image proxy fetching lives here so serve_image can delegate to it.
"""

import os
import re
import tempfile
import time
from html import escape as html_escape
from urllib.request import Request, urlopen

# --- Scryfall identifiers ---

SCRYFALL_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
VALID_IMAGE_SIZES = {"small", "normal", "large", "png", "art_crop", "border_crop"}
VALID_IMAGE_FACES = {"front", "back"}


def is_scryfall_id(value):
    """Return True for a canonical Scryfall UUID."""
    return isinstance(value, str) and bool(SCRYFALL_ID_RE.fullmatch(value))


# --- Image URL builder ---


def card_image_url(scryfall_id, face="front", size="normal"):
    """Local image URL — served by proxy route, which caches from Scryfall on first hit."""
    if not is_scryfall_id(scryfall_id):
        return ""
    c1, c2 = scryfall_id[0], scryfall_id[1]
    return f"/img/{size}/{face}/{c1}/{c2}/{scryfall_id}.jpg"


# --- Image fetching (used by serve_image route) ---


def fetch_scryfall_image(image_dir, scryfall_id, size, face):
    """Fetch image from Scryfall with retry, cache to disk.

    Returns the local file path on success, or None on failure.
    ponytail: fetch from Scryfall with retry. 30-image search grid
    bursts 30 concurrent urlopens, which Scryfall drops. Exponential
    backoff gives each one a chance to land.
    """
    if not is_scryfall_id(scryfall_id):
        return None
    if size not in VALID_IMAGE_SIZES or face not in VALID_IMAGE_FACES:
        return None
    c1, c2 = scryfall_id[0], scryfall_id[1]
    full_path = os.path.join(image_dir, size, face, c1, c2, f"{scryfall_id}.jpg")

    if os.path.isfile(full_path):
        return full_path

    scryfall_url = f"https://cards.scryfall.io/{size}/{face}/{c1}/{c2}/{scryfall_id}.jpg"
    last_err = None
    for attempt in range(3):
        try:
            req = Request(scryfall_url, headers={"User-Agent": "mtg-search/1.0"})
            with urlopen(req, timeout=10) as resp:
                img_data = resp.read()
            directory = os.path.dirname(full_path)
            os.makedirs(directory, exist_ok=True)
            # Write to a temp file in the same directory, then atomically
            # replace: a concurrent reader never sees a partial image, and a
            # crash cannot leave a truncated file that looks cached forever.
            fd, temp_path = tempfile.mkstemp(
                prefix=f".{scryfall_id}.", suffix=".tmp", dir=directory
            )
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(img_data)
                os.replace(temp_path, full_path)
            except Exception:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
                raise
            return full_path
        except Exception as e:
            last_err = e
            time.sleep(0.5 * (2 ** attempt))
    return None


# --- Mana symbol helpers ---

# mana-font draws these symbols as two half-glyphs and only combines the halves
# into one symbol when `ms-cost` is present. Without it, `{W/B}` renders as two
# full symbols and a cost like `{1}{W/B}{W/B}` looks like five pips instead of
# three.
SPLIT_SYMBOL_CLASSES = frozenset({
    "wu", "ub", "br", "rg", "gw", "wb", "ur", "bg", "rw", "gu",
    "2w", "2u", "2b", "2r", "2g",
})


def mana_symbols(cost):
    """Replace {W}{U}{B}{R}{G}{C}{T} etc with styled spans."""
    if not cost:
        return ""
    SYMBOLS = {
        "{W}": "w", "{U}": "u", "{B}": "b", "{R}": "r", "{G}": "g",
        "{C}": "c", "{S}": "s", "{T}": "tap",
        "{W/P}": "wp", "{U/P}": "up", "{B/P}": "bp", "{R/P}": "rp", "{G/P}": "gp",
        "{E}": "e", "{PW}": "pw",
        # Hybrid pairs (two-color)
        "{W/U}": "wu", "{U/B}": "ub", "{B/R}": "br", "{R/G}": "rg", "{G/W}": "gw",
        "{W/B}": "wb", "{U/R}": "ur", "{B/G}": "bg", "{R/W}": "rw", "{G/U}": "gu",
        # Generic/color hybrid
        "{2/W}": "2w", "{2/U}": "2u", "{2/B}": "2b", "{2/R}": "2r", "{2/G}": "2g",
    }
    # Escape the whole input first so unknown text cannot inject markup when
    # templates render the result with |safe. Known {symbols} still match
    # because escaping leaves braces untouched.
    result = html_escape(str(cost), quote=False)
    for text, cls in SYMBOLS.items():
        if cls in SPLIT_SYMBOL_CLASSES:
            replacement = f'<i class="ms ms-cost ms-{cls}"></i>'
        else:
            replacement = f'<i class="ms ms-{cls}"></i>'
        result = result.replace(text, replacement)
    # Fallback: bare generic/colorless — {X}, {2}, {10}, etc. mana-font
    # classes are lowercase (ms-x), so normalize X as well as digits.
    result = re.sub(
        r'\{(X|\d+)\}',
        lambda m: f'<i class="ms ms-{m.group(1).lower()}"></i>',
        result,
    )
    return result
