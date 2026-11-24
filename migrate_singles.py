"""
One-time cleanup: re-tag every track the bot already added and move it into the
shared singles album. Run with --apply to actually change files; without it,
it only prints what it would do.

    venv/bin/python migrate_singles.py           # dry run
    venv/bin/python migrate_singles.py --apply
"""

import shutil
import sys
from pathlib import Path

from mutagen import File as MutagenFile

from cleanup import clean_artist, clean_title
from config import Config
from library import sanitize_filename
from metadata import _write_tags

AUDIO = {".flac", ".mp3", ".opus"}


def main(apply: bool):
    library = Path(Config.MUSIC_LIBRARY_PATH)
    singles_dir = library / sanitize_filename(Config.SINGLES_ALBUM)

    files = sorted(p for p in library.rglob("*")
                   if p.suffix.lower() in AUDIO and singles_dir not in p.parents)
    for path in files:
        audio = MutagenFile(str(path), easy=True)
        raw_title = (audio.get("title") or [path.stem])[0]
        raw_artist = (audio.get("artist") or [path.parent.name])[0]
        year = (audio.get("date") or [""])[0]
        genre = (audio.get("genre") or [""])[0]

        artist = clean_artist(raw_artist)
        title = clean_title(raw_title, raw_artist)
        meta = {
            "title": title, "artist": artist,
            "album": Config.SINGLES_ALBUM,
            "album_artist": Config.SINGLES_ALBUM_ARTIST,
            "compilation": True, "track_number": None,
            "year": year, "genre": genre,
        }
        dest = singles_dir / f"{sanitize_filename(artist)} - {sanitize_filename(title)}{path.suffix}"
        n = 1
        while dest.exists():
            dest = dest.with_name(f"{dest.stem} ({n}){path.suffix}")
            n += 1

        print(f"{path.relative_to(library)}\n    -> {dest.relative_to(library)}"
              f"   [{artist} | {title}]")
        if apply:
            _write_tags(path, meta, None, "image/jpeg")  # None keeps existing cover art
            singles_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(dest))

    if apply:
        # Remove the now-empty artist/album folders
        for d in sorted((p for p in library.rglob("*") if p.is_dir()),
                        key=lambda p: len(p.parts), reverse=True):
            if d != singles_dir and not any(d.iterdir()):
                d.rmdir()
    print(f"\n{len(files)} file(s) {'moved' if apply else 'would be moved (dry run)'}")


if __name__ == "__main__":
    main("--apply" in sys.argv)
