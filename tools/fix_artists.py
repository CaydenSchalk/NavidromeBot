"""
Merge duplicate artist spellings across the whole music library.

For every song it rewrites:
  ARTIST / ALBUMARTIST       display text, e.g. "cosMo@暴走P feat. Hatsune Miku"
  ARTISTS / ALBUMARTISTS     one entry per artist, so Navidrome lists each
                             producer and singer as its own artist
  PERFORMER                  (FLAC/Ogg only) one entry per singer, official names

Usage (from ~/navidrome-bot):
  venv/bin/python tools/fix_artists.py              # dry run: report only
  venv/bin/python tools/fix_artists.py --apply      # change files (backs up first)
  venv/bin/python tools/fix_artists.py --restore tools/backups/<file>.json
"""

import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

from mutagen import File
from mutagen.id3 import TPE1, TPE2, TXXX
from mutagen.mp4 import MP4FreeForm

sys.path.insert(0, str(Path(__file__).parent))
from artist_names import build_clusters, nice_sep, split_credit, tidy  # noqa: E402

LIBRARY = Path(os.getenv("LIBRARY_ROOT", "/home/kiyoko/Music"))
AUDIO = {".flac", ".mp3", ".m4a", ".ogg", ".opus"}
BACKUP_DIR = Path(__file__).parent / "backups"

# Our four fields -> how each file format stores them
VORBIS = {"artist": "artist", "artists": "artists",
          "albumartist": "albumartist", "albumartists": "albumartists",
          "performer": "performer"}
VORBIS_ALT_ALBUMARTIST = ("album artist", "album_artist")
ID3 = {"artist": "TPE1", "albumartist": "TPE2",
       "artists": "TXXX:ARTISTS", "albumartists": "TXXX:ALBUMARTISTS"}
MP4 = {"artist": "©ART", "albumartist": "aART",
       "artists": "----:com.apple.iTunes:ARTISTS",
       "albumartists": "----:com.apple.iTunes:ALBUMARTISTS"}


# ----------------------------------------------------------------- reading/writing

def read_tags(audio) -> dict[str, list[str]]:
    t = audio.tags
    out = {k: [] for k in VORBIS}  # performer stays [] for MP3/MP4
    if t is None:
        return out
    kind = type(audio).__name__
    if kind == "MP3":
        for field, frame in ID3.items():
            if frame in t:
                out[field] = [str(v) for v in t[frame].text]
    elif kind == "MP4":
        for field, key in MP4.items():
            for v in t.get(key, []):
                out[field].append(v.decode("utf-8") if isinstance(v, bytes) else str(v))
    else:
        for field, key in VORBIS.items():
            out[field] = list(t.get(key, []))
        if not out["albumartist"]:
            for alt in VORBIS_ALT_ALBUMARTIST:
                if t.get(alt):
                    out["albumartist"] = list(t.get(alt))
                    break
    return out


def write_tags(audio, new: dict[str, list[str]]):
    t = audio.tags
    kind = type(audio).__name__
    if kind == "MP3":
        for field, frame in ID3.items():  # performer not handled for MP3
            t.delall(frame)
            if not new[field]:
                continue
            if frame == "TPE1":
                t.add(TPE1(encoding=3, text=new[field]))
            elif frame == "TPE2":
                t.add(TPE2(encoding=3, text=new[field]))
            else:
                t.add(TXXX(encoding=3, desc=frame.split(":", 1)[1], text=new[field]))
    elif kind == "MP4":
        for field, key in MP4.items():
            if key in t:
                del t[key]
            if new[field]:
                t[key] = ([MP4FreeForm(v.encode("utf-8")) for v in new[field]]
                          if key.startswith("----") else new[field])
    else:
        for alt in VORBIS_ALT_ALBUMARTIST:
            if alt in t:
                del t[alt]
        for field, key in VORBIS.items():
            if key in t:
                del t[key]
            if new[field]:
                t[key] = new[field]
    audio.save()


# ----------------------------------------------------------------- the actual fix

def fix_credit(values: list[str], official: dict[str, str]) -> tuple[list[str], list[str]]:
    """Return (display values, individual artist names) for one ARTIST/ALBUMARTIST field."""
    display, people = [], []
    for value in values:
        names, seps = split_credit(value)
        mapped = [official.get(n, tidy(n)) for n in names]
        unique = list(dict.fromkeys(mapped))
        if len(unique) == len(mapped):
            text = unique[0] + "".join(nice_sep(s) + n for s, n in zip(seps, unique[1:]))
        else:  # e.g. "初音ミク / Hatsune Miku" collapsed into one name
            text = ", ".join(unique)
        if text not in display:
            display.append(text)
        people.extend(n for n in unique if n not in people)
    return display, people


def scan():
    files = sorted(p for p in LIBRARY.rglob("*") if p.suffix.lower() in AUDIO)
    tags, counts = {}, Counter()
    for p in files:
        try:
            audio = File(str(p))
        except Exception as e:
            print(f"  skipped (unreadable): {p}: {e}")
            continue
        if audio is None:
            continue
        tags[p] = read_tags(audio)
        for field in ("artist", "albumartist", "artists", "albumartists", "performer"):
            for value in tags[p][field]:
                for n in split_credit(value)[0]:
                    counts[n] += 1
    return tags, counts


def main(apply: bool):
    tags, counts = scan()
    official = build_clusters(counts)

    changes = {}
    for p, old in tags.items():
        artist, artists = fix_credit(old["artist"], official)
        albumartist, albumartists = fix_credit(old["albumartist"], official)
        # keep anyone already listed in existing ARTISTS/ALBUMARTISTS tags
        artists += [n for n in fix_credit(old["artists"], official)[1] if n not in artists]
        albumartists += [n for n in fix_credit(old["albumartists"], official)[1]
                         if n not in albumartists]
        performers = fix_credit([v for v in old["performer"] if v.strip()], official)[1]
        new = {"artist": artist, "artists": artists,
               "albumartist": albumartist, "albumartists": albumartists,
               "performer": performers}
        if new != old:
            changes[p] = (old, new)

    before = len({n for n in counts})
    after = len(set(official.get(n, n) for n in counts))
    print(f"{len(tags)} songs scanned, {len(changes)} need changes")
    print(f"{before} artist spellings -> {after} artists")

    report = Path(__file__).parent / "fix_artists_changes.tsv"
    with open(report, "w", encoding="utf-8") as f:
        f.write("file\told artist\tnew artist\tartists\told album artist\tnew album artist\n")
        for p, (old, new) in changes.items():
            f.write("\t".join([str(p.relative_to(LIBRARY)), " | ".join(old["artist"]),
                               " | ".join(new["artist"]), " ; ".join(new["artists"]),
                               " | ".join(old["albumartist"]), " | ".join(new["albumartist"])]) + "\n")
    print(f"full list of changes: {report}")

    if not apply:
        print("dry run - nothing changed. Re-run with --apply to write tags.")
        return

    BACKUP_DIR.mkdir(exist_ok=True)
    backup = BACKUP_DIR / f"artist-tags-{time.strftime('%Y%m%d-%H%M%S')}.json"
    backup.write_text(json.dumps({str(p): old for p, (old, _) in changes.items()},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"backup of original tags: {backup}")

    failed = 0
    for i, (p, (_, new)) in enumerate(changes.items(), 1):
        try:
            write_tags(File(str(p)), new)
        except Exception as e:
            failed += 1
            print(f"  FAILED {p}: {e}")
        if i % 500 == 0:
            print(f"  {i}/{len(changes)}")
    print(f"done: {len(changes) - failed} updated, {failed} failed")


def restore(backup_file: str):
    data = json.loads(Path(backup_file).read_text(encoding="utf-8"))
    for path, old in data.items():
        write_tags(File(path), old)
    print(f"restored {len(data)} files from {backup_file}")


if __name__ == "__main__":
    if "--restore" in sys.argv:
        restore(sys.argv[sys.argv.index("--restore") + 1])
    else:
        main("--apply" in sys.argv)
