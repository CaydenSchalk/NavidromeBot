"""
Keeps new downloads' artist names consistent with the rest of the library.

On startup (and every few hours) it reads the artist tags of every song in the
library, using the same rules as tools/fix_artists.py. A new download's artists
are then mapped onto existing spellings: "Utsu-P" -> "鬱P",
"Hatsune Miku" -> "初音ミク", and so on.
"""

import asyncio
import logging
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools"))
from artist_names import build_clusters, singer_of, split_credit  # noqa: E402
import fix_artists  # noqa: E402

logger = logging.getLogger(__name__)

REFRESH_EVERY = 6 * 3600


class ArtistIndex:
    def __init__(self):
        self.counts: Counter = Counter()
        self.loaded_at = 0.0
        self._lock = asyncio.Lock()

    async def refresh(self):
        async with self._lock:
            start = time.monotonic()
            _, counts = await asyncio.get_running_loop().run_in_executor(None, fix_artists.scan)
            self.counts = counts
            self.loaded_at = time.time()
            logger.info(f"Artist index: {len(counts)} artist spellings loaded "
                        f"in {time.monotonic() - start:.1f}s")

    async def refresh_forever(self):
        while True:
            try:
                await self.refresh()
            except Exception as e:
                logger.error(f"Artist index refresh failed: {e}", exc_info=True)
            await asyncio.sleep(REFRESH_EVERY)

    def resolve(self, credit: str, featured: list[str] = ()) -> dict:
        """
        Map a credit (plus singers pulled out of the title) onto library spellings.

        Returns {"artist": display text, "artists": [each artist],
                 "performers": [the singers among them], "primary": first artist}
        """
        main_names = split_credit(credit)[0] if credit else []
        feat_names = [n for f in featured for n in split_credit(f)[0]]

        counts = Counter(self.counts)
        for n in main_names + feat_names:
            if n not in counts:
                counts[n] = 1
        official = build_clusters(counts)

        display_list, artists = fix_artists.fix_credit([credit] if credit else [], official)
        display = display_list[0] if display_list else ""

        extra = []
        for n in feat_names:
            name = official.get(n, n)
            if name not in artists and name not in extra:
                extra.append(name)
        if extra:
            display = f"{display} feat. {', '.join(extra)}" if display else ", ".join(extra)
            artists += extra

        # remember new names so later downloads in this session match them
        for n in artists:
            self.counts[n] += 1

        return {
            "artist": display or "Unknown Artist",
            "artists": artists or ["Unknown Artist"],
            "performers": [a for a in artists if singer_of(a)],
            "primary": artists[0] if artists else "Unknown Artist",
        }


index = ArtistIndex()
