"""
Shared logic for cleaning up artist names across the music library.

- split_credit("cosMo@暴走P feat.初音ミク") -> (["cosMo@暴走P", "初音ミク"], [" feat. "])
- build_clusters(name_counts) groups spellings of the same artist and picks the
  most common spelling in the library as the official one.
"""

import re
import unicodedata
from collections import defaultdict

# ---------------------------------------------------------------------------
# Hand-maintained knowledge
# ---------------------------------------------------------------------------

# Spellings that are the same artist but can't be matched by rules
# (Japanese vs romanized names, typos). Each tuple is merged into one artist.
SAME_ARTIST = [
    ("ピノキオピー", "ピノキオP", "PinocchioP"),
    ("オワタP", "OwataP", "ガルナ(オワタP)"),
    ("クワガタP", "kuwagataP"),
    ("鬱P", "Utsu-P"),
    ("かいりきベア", "Kairiki bear", "Kairikibear"),
    ("トラボルタ", "Travolta"),
    ("マチゲリータ", "MachigeritaP"),
    ("ヘブンズP", "Heavenz"),
    ("家の裏でマンボウが死んでるP", "Ie no Ura de Manbou ga ShinderuP"),
    ("さつきがてんこもり", "Satsuki ga Tenkomori"),
    ("馬鹿の極み", "Baka no Kiwami"),
    ("ジミーサムP", "Jimmysam-P"),
    ("アゴアニキ", "Agoaniki-P"),
    ("ヒゲドライバー", "Hige Driver"),
    ("タカノン", "Takanon"),
    ("ギガ", "Giga"),
    ("蝶々P", "Chouchou-P"),
    ("すけっちP", "SuketchP"),
    ("うたたP", "Utata-P"),
    ("ゆうゆ", "Yuuyu-P"),
    ("のぼる↑", "Noboru↑-P"),
    ("かごめP", "kagomeP"),
    ("ちばけんいち", "Kenichi Chiba", "味噌汁P"),
    ("定額P", "Junk"),
    ("じーざすP", "じーざす (ワンダフル☆オポチュニティ!)"),
    ("Aether_Eru", "Ather_Eru"),
    ("mothy", "mothy_悪ノP"),
    ("Tomohiko Togashi", "Tomohiko Togash"),
    ("koyori", "電ポルP"),
    ("仕事してP", "hinayukki@Shigotoshite-P"),
    ("Various Artists", "various"),
    ("きくお", "Kikuo Sound Works"),
    ("MOER", "ちーむMOER"),
    ("Yoshihi", "Yoshihi.works"),
    ("ゆうP", "ゆう"),
]

# Vocal synth singers: official name -> other spellings. Voicebank variants
# ("Append (Dark)", "V3 (Power)", "(English)"...) are folded into the singer.
SINGERS = {
    "初音ミク": ["Hatsune Miku", "初音ミク / Hatsune Miku", "하츠네 미쿠"],
    "巡音ルカ": ["Megurine Luka"],
    "鏡音リン": ["Kagamine Rin"],
    "鏡音レン": ["Kagamine Len"],
    "重音テト": ["Kasane Teto", "카사네 테토"],
    "神威がくぽ": ["Kamui Gakupo", "Gakupo"],
    "歌愛ユキ": ["Kaai Yuki"],
    "猫村いろは": ["Nekomura Iroha"],
    "結月ゆかり": ["Yuzuki Yukari"],
    "雪歌ユフ": ["Sekka Yufu"],
    "蒼姫ラピス": ["Aoki Lapis"],
    "可不": ["KAFU"],
    "GUMI": ["Megpoid"],
    "KAITO": [],
    "MEIKO": [],
    "IA": [],
    "VY1": [],
    "VY2": [],
    "SF-A2 Miki": [],
}

_VOICEBANK_WORDS = re.compile(
    r"\b(?:append|v\d+x?|nt|power|sweet|whisper|native|soft|solid|dark|light|vivid|english)\b")

# Spellings that look alike to the rules but are different artists
NEVER_MERGE = [
    ("Kenshi Yonezu", "ハチ"),
]

# Text in brackets that names a group/label/circle rather than the same person,
# e.g. "void(IOSYS)" is void, not IOSYS.
NOT_AN_ALIAS = {
    "iosys", "experimentalgroove", "baguettesensemble", "supercell", "livetune",
    "prhythmatiq", "p∴rhythmatiq", "ワンダフル☆オポチュニティ", "9", "21",
    "dark", "sweet", "solid", "vivid", "english",
}

# Whole credits that need special splitting
SPECIAL_CREDITS = {
    "鏡音リン・レン": ["鏡音リン", "鏡音レン"],
    "samfree/kz": ["samfree", "kz"],
    "Dios/シグナルP": ["シグナルP"],
}

# ---------------------------------------------------------------------------

_SEP = re.compile(
    r"\s*\bfeat(?:\.|\s)\s*|\s*\bft\.\s*|\s*\bfeaturing\s+"
    r"|\s*[,，、;&＆]\s*|\s*×\s*|\s+[xX]\s+|\s+vs\.?\s+|\s*[+＋]\s*",
    re.IGNORECASE,
)
_OPEN, _CLOSE = "([（【", ")]）】"


def strip_invisible(s: str) -> str:
    return "".join(c for c in s if unicodedata.category(c) != "Cf").strip()


def split_credit(credit: str) -> tuple[list[str], list[str]]:
    """Split an artist credit into names and the separators between them.
    Separators inside brackets are ignored, so '1640mP (164, 40mP)' stays whole."""
    credit = strip_invisible(credit)
    if credit in SPECIAL_CREDITS:
        names = SPECIAL_CREDITS[credit]
        return names, [" & "] * (len(names) - 1)

    depth, depth_at = 0, []
    for c in credit:
        depth_at.append(depth)
        if c in _OPEN:
            depth += 1
        elif c in _CLOSE:
            depth = max(0, depth - 1)

    names, seps, start = [], [], 0
    for m in _SEP.finditer(credit):
        if depth_at[m.start()] != 0 or m.end() == len(credit):  # "VR+" keeps its "+"
            continue
        piece = credit[start:m.start()].strip()
        if not piece:  # e.g. the "+" in "+音"
            continue
        names.append(piece)
        seps.append(m.group(0))
        start = m.end()
    last = credit[start:].strip()
    if last:
        names.append(last)
    elif seps:
        seps.pop()

    # "Hatsune Miku Append & (Vivid)": a bare "(...)" belongs to the name before it
    i = 1
    while i < len(names):
        if re.fullmatch(r"[(\[（【].*[)\]）】]", names[i]):
            names[i - 1] = f"{names[i - 1]} {names.pop(i)}"
            seps.pop(i - 1)
        else:
            i += 1
    return names or [credit], seps


def nice_sep(sep: str) -> str:
    s = sep.strip().lower()
    if s.startswith(("feat", "ft", "featuring")):
        return " feat. "
    if s in ("×", "x"):
        return " × "
    if s in ("+", "＋"):
        return " + "
    if s.startswith("vs"):
        return " vs. "
    if s in ("&", "＆"):
        return " & "
    return ", "


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", strip_invisible(s)).lower()
    return re.sub(r"[\W_]+", "", s)


def singer_of(name: str) -> str | None:
    """'Hatsune Miku Append (Dark)' -> '初音ミク'; None if not a known singer."""
    s = unicodedata.normalize("NFKC", strip_invisible(name)).lower()
    s = re.sub(r"[(\[【].*?[)\]】]", " ", s)
    s = _VOICEBANK_WORDS.sub(" ", s)
    return _SINGER_KEYS.get(re.sub(r"[\W_]+", "", s))


def _keys(name: str) -> set[str]:
    """Different ways the same artist might be written, as normalized keys."""
    name = strip_invisible(name)
    keys = {norm(name)}

    parts = [p.strip() for p in re.split(r"\s+a\.k\.a\.?\s+", name, flags=re.I)]
    for part in parts:
        keys.add(norm(part))
        m = re.match(r"^(.*?)\s*[(\[（【](.*)[)\]）】]\s*$", part)
        outside = m.group(1).strip() if m else part
        if m:
            inner = m.group(2).strip()
            keys.add(norm(outside))
            if (len(norm(inner)) >= 2 and norm(inner) not in NOT_AN_ALIAS
                    and not _VOICEBANK_WORDS.search(inner.lower()) and not _SEP.search(inner)):
                keys.add(norm(inner))
        if re.search(r"[@＠]", outside):
            for piece in re.split(r"[@＠]", outside):
                if len(norm(piece)) >= 2:
                    keys.add(norm(piece))
    # producer names: "トラボルタP" ~ "トラボルタ", "Owata-P" ~ "Owata"
    for k in list(keys):
        if len(k) >= 3 and k.endswith("p"):
            keys.add(k[:-1])
    keys.discard("")
    return keys


def build_clusters(counts: dict[str, int]) -> dict[str, str]:
    """Return {spelling: official name} for every spelling in `counts`."""
    # Singers are matched by name only, never through the fuzzy rules below,
    # so "Gumi V3 (Power)" can't get linked to "Kamui Gakupo V3 (Power)".
    singers = {n: singer_of(n) for n in counts if singer_of(n)}
    names = [n for n in counts if norm(n) and n not in singers]
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    blocked = {frozenset((norm(a), norm(b))) for a, b in NEVER_MERGE}

    def union(a, b):
        if frozenset((norm(a), norm(b))) in blocked:
            return
        parent[find(a)] = find(b)

    by_key = defaultdict(list)
    for n in names:
        for k in _keys(n):
            by_key[k].append(n)
    for k, group in by_key.items():
        for other in group[1:]:
            union(group[0], other)

    by_norm = defaultdict(list)
    for n in names:
        by_norm[norm(n)].append(n)
    for group in SAME_ARTIST:
        present = [n for g in group for n in by_norm.get(norm(g), [])]
        for other in present[1:]:
            union(present[0], other)

    clusters = defaultdict(list)
    for n in names:
        clusters[find(n)].append(n)

    official = {}
    for members in clusters.values():
        # Spellings differing only in spacing/width/case count together,
        # then the most-used group wins (ties -> shorter name).
        groups = defaultdict(list)
        for m in members:
            groups[norm(m)].append(m)
        best_group = max(groups.values(),
                         key=lambda g: (sum(counts[n] for n in g), -min(len(n) for n in g)))
        best = tidy(max(best_group, key=lambda n: (counts[n], -len(n))))
        for m in members:
            official[m] = best
    official.update(singers)
    return official


def tidy(name: str) -> str:
    """Normal-width characters and 'X (Y)' spacing: 'ｺﾞﾑ' -> 'ゴム', 'じん(自然の敵P)' -> 'じん (自然の敵P)'."""
    name = unicodedata.normalize("NFKC", strip_invisible(name))
    name = re.sub(r"(?<=\S)\(", " (", name)
    return re.sub(r"\s+", " ", name).strip()


_SINGER_KEYS = {norm(alias): official
                for official, aliases in SINGERS.items()
                for alias in [official, *aliases]}
