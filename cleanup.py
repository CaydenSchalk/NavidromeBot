"""
Cleans up the messy titles and channel names that come from YouTube and similar sites,
so tracks get a sensible title and the real artist instead of a channel name.
"""

import re
import unicodedata
from difflib import SequenceMatcher

# Bracketed bits that are video junk, not part of the song title
_JUNK_WORDS = (
    r"mv|pv|m/v|official|music\s*video|video|lyrics?|lyric\s*video|audio|"
    r"hd|hq|4k|full|visuali[sz]er|公式|オリジナル\s*mv|original"
)
_JUNK_BRACKETS = re.compile(
    r"[\[【(（]\s*(?:" + _JUNK_WORDS + r")(?:[\s\-_/]*(?:" + _JUNK_WORDS + r"))*\s*[\]】)）]",
    re.IGNORECASE,
)

# Channel-name suffixes that aren't part of the artist's name
_CHANNEL_SUFFIX = re.compile(
    r"(?:\s*[-–|/]?\s*(?:official\s*(?:youtube\s*)?channel|official|"
    r"youtube\s*channel|channel|公式チャンネル|公式|topic|vevo))+\s*$",
    re.IGNORECASE,
)

_QUOTES = {"'": "'", '"': '"', "‘": "’", "“": "”", "’": "’"}


def _is_latin(text: str) -> bool:
    """True when the text has letters and they're all Latin/ASCII."""
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and all(ord(c) < 0x250 for c in letters)


def clean_artist(artist: str) -> str:
    if not artist:
        return artist
    name = artist.strip()
    name = _CHANNEL_SUFFIX.sub("", name).strip()

    # "藤原ハガネ / Fujiwara Hagane", "TAK / DORIDORI" -> first name
    if " / " in name:
        name = name.split(" / ")[0].strip()

    # "ピノキオピー PINOCCHIOP", "TRAP CHICK 트랩칙" -> keep the first script's run
    tokens = name.split()
    if len(tokens) >= 2:
        kinds = [_is_latin(t) for t in tokens]
        switches = sum(1 for a, b in zip(kinds, kinds[1:]) if a != b)
        if switches == 1:
            first_kind = kinds[0]
            name = " ".join(t for t, k in zip(tokens, kinds) if k == first_kind)

    return name or artist.strip()


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"\s*(?:feat\.?|ft\.?|featuring)\s.*$", "", text)
    return re.sub(r"[\W_]+", "", text)


def _close(a: str, b: str, threshold: float) -> bool:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b or (min(len(a), len(b)) >= 3 and (a in b or b in a)):
        return True
    return SequenceMatcher(None, a, b).ratio() >= threshold


def clean_title(title: str, artist: str = "") -> str:
    if not title:
        return title
    t = title.strip()

    # [MV], 【公式】, (Official Music Video) ...
    t = _JUNK_BRACKETS.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()

    # "Artist - Title" -> "Title"
    if " - " in t:
        left, right = t.split(" - ", 1)
        if len(left) <= 30 and right.strip():
            t = right.strip()

    # "'ヤラララ' (YARARARA) feat. ..." -> "ヤラララ (YARARARA) feat. ..."
    if t and t[0] in _QUOTES:
        close = t.find(_QUOTES[t[0]], 1)
        if close > 1:
            t = t[1:close] + t[close + 1:]

    # "Japanese title / English translation" -> drop the translation,
    # "Song / Singer" -> "Song (Singer)"
    if " / " in t:
        left, right = t.split(" / ", 1)
        left, right = left.strip(), right.strip()
        if _is_latin(right) and not _is_latin(left):
            t = left
        else:
            t = f"{left} ({right})"

    t = re.sub(r"\s+", " ", t).strip(" -_")
    return t or title.strip()


def is_good_match(mb_title: str, mb_artist: str, title: str, artist: str) -> bool:
    """Only trust a MusicBrainz result when both title and artist line up."""
    return _close(mb_title, title, 0.85) and _close(mb_artist, artist, 0.7)
