"""
One-time: bring songs already in the Bot Downloads album up to the new tagging
(singers moved from the title into the artist credit, library artist spellings).
Original tags are saved to tools/backups/.

    venv/bin/python tools/retag_bot_downloads.py
"""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mutagen.flac import FLAC  # noqa: E402

from artist_index import index  # noqa: E402
from cleanup import split_featured  # noqa: E402
from config import Config  # noqa: E402
from library import sanitize_filename  # noqa: E402

FOLDER = Path(Config.MUSIC_LIBRARY_PATH) / sanitize_filename(Config.SINGLES_ALBUM)


async def main():
    await index.refresh()
    backup = {}
    for f in sorted(FOLDER.glob("*.flac")):
        a = FLAC(str(f))
        old = {k: list(a.get(k, [])) for k in ("title", "artist", "artists", "performer")}
        title, featured = split_featured(old["title"][0] if old["title"] else f.stem)
        credit = index.resolve(old["artist"][0] if old["artist"] else "", featured)

        a["title"] = title
        a["artist"] = credit["artist"]
        a["artists"] = credit["artists"]
        if "performer" in a:
            del a["performer"]
        if credit["performers"]:
            a["performer"] = credit["performers"]
        a.save()

        new = FOLDER / f"{sanitize_filename(credit['primary'])} - {sanitize_filename(title)}.flac"
        if new != f and not new.exists():
            f.rename(new)
        else:
            new = f
        backup[str(new)] = {"old_path": str(f), **old}
        print(f"{old['artist'][0] if old['artist'] else '?'} | {old['title'][0] if old['title'] else '?'}"
              f"\n   -> {credit['artist']} | {title}")

    out = Path(__file__).parent / "backups" / f"bot-downloads-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(backup, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{len(backup)} songs updated; original tags saved to {out}")


if __name__ == "__main__":
    asyncio.run(main())
