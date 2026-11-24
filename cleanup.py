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


_VERSION_WORDS = re.compile(
    r"instrumental|\binst\b|off\s*vocal|karaoke|remix|\bmix\b|version|\bver\b|"
    r"\blive\b|acoustic|cover|remaster|\bedit\b|short|tv\s*size|demo|piano|"
    r"オフボーカル|カラオケ|インスト",
    re.IGNORECASE,
)


def is_good_match(mb_title: str, mb_artist: str, title: str, artist: str) -> bool:
    """Only trust a MusicBrainz result when both title and artist line up,
    and it isn't a different version (e.g. 'PPPP (instrumental)' for 'PPPP')."""
    extra = ({w.lower() for w in _VERSION_WORDS.findall(mb_title)}
             - {w.lower() for w in _VERSION_WORDS.findall(title)})
    if extra:
        return False
    return _close(mb_title, title, 0.85) and _close(mb_artist, artist, 0.7)


# ---------------------------------------------------------------------------
# Singers credited in the title
# ---------------------------------------------------------------------------

_FEAT_WORD = r"(?:feat(?:\.|\s)|ft\.|featuring\s)"
# "(feat. X)" at the end, or " feat. X" running to the end of the title
_FEAT_BRACKETED = re.compile(r"\s*[(\[（【]\s*" + _FEAT_WORD + r"\s*(?P<who>[^)\]）】]+)[)\]）】]\s*$", re.I)
_FEAT_PLAIN = re.compile(r"\s+" + _FEAT_WORD + r"\s*(?P<who>.+)$", re.I)
_LIST_SEP = re.compile(r"\s*(?:[&＆、,，・×/]|\s+and\s+)\s*")


def _all_singers(text: str) -> list[str] | None:
    """'初音ミク & 重音テト' -> ['初音ミク', '重音テト'] if every name is a known singer."""
    from artist_names import singer_of  # tools/ is on sys.path via artist_index

    parts = [p for p in _LIST_SEP.split(text.strip()) if p]
    if parts and all(singer_of(p) and not re.search(r"[()\[\]（）【】]", p) for p in parts):
        return parts
    return None


def split_featured(title: str) -> tuple[str, list[str]]:
    """
    Pull credited singers out of a title.

    'PPPP feat. 初音ミク、重音テト'          -> ('PPPP', ['初音ミク、重音テト'])
    '次元通信 (Signaling) 初音ミク & 重音テト' -> ('次元通信 (Signaling)', ['初音ミク', '重音テト'])
    'スプリットダンス (初音ミク・重音テト)'    -> ('スプリットダンス', ['初音ミク', '重音テト'])
    '血糖値スパーク/可不'                   -> ('血糖値スパーク', ['可不'])
    """
    if not title:
        return title, []

    # explicit "feat." -- anyone after it is credited, singer or not
    m = _FEAT_BRACKETED.search(title) or _FEAT_PLAIN.search(title)
    if m and m.start() > 0:
        return title[:m.start()].strip(" -_/"), [m.group("who").strip()]

    # trailing "(singers)"
    m = re.search(r"\s*[(\[（【]([^()\[\]（）【】]+)[)\]）】]\s*$", title)
    if m and m.start() > 0:
        singers = _all_singers(m.group(1))
        if singers:
            return title[:m.start()].strip(), singers

    # trailing "/singers"
    if "/" in title:
        left, right = title.rsplit("/", 1)
        singers = _all_singers(right)
        if singers and left.strip():
            return left.strip(), singers

    # trailing "singer & singer" after a space
    words = title.split(" ")
    for i in range(1, len(words)):
        singers = _all_singers(" ".join(words[i:]))
        if singers:
            return " ".join(words[:i]).strip(), singers

    return title, []
