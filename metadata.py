"""
Enriches downloaded audio files with proper metadata and cover art.
Uses MusicBrainz for metadata lookup and Cover Art Archive for album art.
Falls back to yt-dlp extracted data and thumbnail when MusicBrainz has no match.
"""

import asyncio
import io
import logging
import os
from pathlib import Path

import aiohttp
import musicbrainzngs
from mutagen import File as MutagenFile
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, TALB, TCMP, TDRC, TIT2, TPE1, TPE2, TRCK, TXXX
from mutagen.mp3 import MP3
from mutagen.oggopus import OggOpus
from PIL import Image

from artist_index import index as artist_index
from cleanup import clean_artist, clean_title, is_good_match, split_featured
from config import Config

logger = logging.getLogger(__name__)

# musicbrainzngs logs a warning for every XML attribute it doesn't know about
logging.getLogger("musicbrainzngs").setLevel(logging.ERROR)

# Initialize MusicBrainz client
musicbrainzngs.set_useragent(
    "NavidromeDiscordBot",
    "1.0",
    "https://github.com/yourusername/navidrome-bot",
)


async def enrich_metadata(filepath: Path, title: str, artist: str,
                          album: str = "", year: str = "",
                          track_number: int | None = None,
                          thumbnail_url: str = "",
                          single: bool = False,
                          album_artist: str = "") -> dict:
    """
    Enrich a downloaded file with the best metadata available.

    1. Cleans the YouTube-style title and channel name
    2. Tries MusicBrainz, but only keeps the result if it really matches
    3. Embeds cover art from Cover Art Archive or thumbnail URL

    single=True files the track into the shared singles album
    (Config.SINGLES_ALBUM). Otherwise `album` (e.g. the playlist name) is kept
    as given so a playlist stays together as one album.

    Returns dict with final metadata applied.
    """
    title = clean_title(title, artist)
    title, featured = split_featured(title)
    artist = clean_artist(artist)

    mb_data = await _lookup_musicbrainz(title, artist, "" if single else album)
    if mb_data and not is_good_match(mb_data.get("title", ""),
                                     mb_data.get("artist", ""), title, artist):
        logger.info(f"Ignoring MusicBrainz match '{mb_data.get('artist')} - "
                    f"{mb_data.get('title')}' (doesn't match '{artist} - {title}')")
        mb_data = {}

    final_title = mb_data.get("title") or title or "Unknown"
    final_title, more_featured = split_featured(final_title)

    # Match artist spellings to the rest of the library ("Utsu-P" -> "鬱P",
    # "Hatsune Miku" -> "初音ミク") and credit singers from the title.
    credit = artist_index.resolve(mb_data.get("artist") or artist or "Unknown Artist",
                                  featured + more_featured)

    final = {
        "title": final_title,
        "artist": credit["artist"],
        "artists": credit["artists"],
        "performers": credit["performers"],
        "primary_artist": credit["primary"],
        "year": mb_data.get("year") or year or "",
        "genre": mb_data.get("genre", ""),
    }

    if single:
        final["album"] = Config.SINGLES_ALBUM
        final["album_artist"] = Config.SINGLES_ALBUM_ARTIST
        final["track_number"] = None
        final["compilation"] = True
    else:
        final["album"] = album or mb_data.get("album") or ""
        final["album_artist"] = (artist_index.resolve(album_artist)["artist"]
                                 if album_artist else credit["primary"])
        final["track_number"] = track_number or mb_data.get("track_number")
        final["compilation"] = False

    # Get cover art
    cover_data = None
    cover_mime = "image/jpeg"

    # Try Cover Art Archive first (via MusicBrainz release ID)
    if mb_data.get("release_id"):
        cover_data = await _fetch_cover_art(mb_data["release_id"])

    # Fall back to thumbnail URL
    if cover_data is None and thumbnail_url:
        cover_data = await _fetch_thumbnail(thumbnail_url)

    # Also check for thumbnail file saved by yt-dlp
    if cover_data is None:
        cover_data = _find_local_thumbnail(filepath)

    # Resize cover art if needed
    if cover_data:
        cover_data, cover_mime = _process_cover_art(cover_data)

    # Write tags to file
    _write_tags(filepath, final, cover_data, cover_mime)

    final["has_cover_art"] = cover_data is not None
    logger.info(f"Metadata applied: {final['artist']} - {final['title']}")
    return final


async def _lookup_musicbrainz(title: str, artist: str, album: str = "") -> dict:
    """Search MusicBrainz for track metadata."""

    def _search():
        try:
            # Build search query
            query = f'recording:"{title}" AND artist:"{artist}"'
            if album:
                query += f' AND release:"{album}"'

            result = musicbrainzngs.search_recordings(
                query=query,
                limit=5,
            )

            recordings = result.get("recording-list", [])
            if not recordings:
                return {}

            # Pick best match
            rec = recordings[0]
            data = {
                "title": rec.get("title", ""),
                "artist": "",
                "album": "",
                "year": "",
                "track_number": None,
                "genre": "",
                "release_id": "",
            }

            # Artist, keeping MusicBrainz's own join words ("feat.", "&", "×")
            artists = rec.get("artist-credit", [])
            if rec.get("artist-credit-phrase"):
                data["artist"] = rec["artist-credit-phrase"]
            elif artists:
                artist_names = []
                for a in artists:
                    if isinstance(a, dict) and "artist" in a:
                        artist_names.append(a["artist"].get("name", ""))
                data["artist"] = ", ".join(artist_names) if artist_names else ""

            # Release info (album, year, track number)
            releases = rec.get("release-list", [])
            if releases:
                release = releases[0]
                data["album"] = release.get("title", "")
                data["release_id"] = release.get("id", "")
                date = release.get("date", "")
                if date:
                    data["year"] = date[:4]

                # Track number from medium list
                medium_list = release.get("medium-list", [])
                if medium_list:
                    track_list = medium_list[0].get("track-list", [])
                    if track_list:
                        try:
                            data["track_number"] = int(track_list[0].get("number", 0))
                        except (ValueError, TypeError):
                            pass

            # Tags/genres
            tags = rec.get("tag-list", [])
            if tags:
                # Sort by count and pick top tag
                sorted_tags = sorted(tags, key=lambda t: int(t.get("count", 0)), reverse=True)
                data["genre"] = sorted_tags[0].get("name", "").title()

            return data

        except Exception as e:
            logger.warning(f"MusicBrainz lookup failed: {e}")
            return {}

    return await asyncio.get_event_loop().run_in_executor(None, _search)


async def _fetch_cover_art(release_id: str) -> bytes | None:
    """Fetch cover art from the Cover Art Archive."""
    url = f"https://coverartarchive.org/release/{release_id}/front-500"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    return await resp.read()
                logger.debug(f"Cover Art Archive returned {resp.status} for {release_id}")
    except Exception as e:
        logger.debug(f"Failed to fetch cover art: {e}")
    return None


async def _fetch_thumbnail(url: str) -> bytes | None:
    """Fetch thumbnail image from URL."""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    return await resp.read()
    except Exception as e:
        logger.debug(f"Failed to fetch thumbnail: {e}")
    return None


def _find_local_thumbnail(filepath: Path) -> bytes | None:
    """Look for a thumbnail file saved by yt-dlp next to the audio file."""
    stem = filepath.stem
    directory = filepath.parent
    
    for ext in [".jpg", ".jpeg", ".png", ".webp"]:
        thumb_path = directory / f"{stem}{ext}"
        if thumb_path.exists():
            try:
                return thumb_path.read_bytes()
            except Exception:
                pass
    return None


def _process_cover_art(data: bytes, max_size: int = 800) -> tuple[bytes, str]:
    """Resize and convert cover art to JPEG."""
    try:
        img = Image.open(io.BytesIO(data))
        
        # Convert to RGB if necessary (handles RGBA, palette, etc.)
        if img.mode != "RGB":
            img = img.convert("RGB")
        
        # Resize if too large
        if max(img.size) > max_size:
            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
        
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:
        logger.warning(f"Failed to process cover art: {e}")
        return data, "image/jpeg"


def _write_tags(filepath: Path, metadata: dict, cover_data: bytes | None,
                cover_mime: str):
    """Write metadata tags to the audio file."""
    ext = filepath.suffix.lower()

    try:
        if ext == ".mp3":
            _write_mp3_tags(filepath, metadata, cover_data, cover_mime)
        elif ext == ".flac":
            _write_flac_tags(filepath, metadata, cover_data, cover_mime)
        elif ext == ".opus":
            _write_opus_tags(filepath, metadata, cover_data, cover_mime)
        else:
            logger.warning(f"Unsupported format for tagging: {ext}")
    except Exception as e:
        logger.error(f"Failed to write tags to {filepath}: {e}")


def _write_mp3_tags(filepath: Path, metadata: dict, cover_data: bytes | None,
                    cover_mime: str):
    """Write ID3 tags to MP3 file."""
    audio = MP3(str(filepath))

    # Ensure ID3 tags exist
    if audio.tags is None:
        audio.add_tags()

    tags = audio.tags
    tags.delall("TIT2")
    tags.delall("TPE1")
    tags.delall("TALB")
    tags.delall("TDRC")
    tags.delall("TRCK")
    tags.delall("TPE2")
    tags.delall("TCMP")
    tags.delall("TXXX:ARTISTS")

    tags.add(TIT2(encoding=3, text=[metadata["title"]]))
    tags.add(TPE1(encoding=3, text=[metadata["artist"]]))
    if metadata.get("artists"):
        tags.add(TXXX(encoding=3, desc="ARTISTS", text=metadata["artists"]))
    if metadata.get("album_artist"):
        tags.add(TPE2(encoding=3, text=[metadata["album_artist"]]))
    if metadata.get("compilation"):
        tags.add(TCMP(encoding=3, text=["1"]))

    if metadata["album"]:
        tags.add(TALB(encoding=3, text=[metadata["album"]]))
    if metadata["year"]:
        tags.add(TDRC(encoding=3, text=[metadata["year"]]))
    if metadata["track_number"]:
        tags.add(TRCK(encoding=3, text=[str(metadata["track_number"])]))

    # Cover art
    if cover_data:
        tags.delall("APIC")
        tags.add(APIC(
            encoding=3,
            mime=cover_mime,
            type=3,  # Front cover
            desc="Cover",
            data=cover_data,
        ))

    audio.save()


def _write_flac_tags(filepath: Path, metadata: dict, cover_data: bytes | None,
                     cover_mime: str):
    """Write Vorbis comments to FLAC file."""
    audio = FLAC(str(filepath))

    _set_vorbis_tags(audio, metadata)

    # Cover art
    if cover_data:
        audio.clear_pictures()
        pic = Picture()
        pic.type = 3  # Front cover
        pic.mime = cover_mime
        pic.desc = "Cover"
        pic.data = cover_data
        audio.add_picture(pic)

    audio.save()


def _write_opus_tags(filepath: Path, metadata: dict, cover_data: bytes | None,
                     cover_mime: str):
    """Write tags to Opus file."""
    import base64
    audio = OggOpus(str(filepath))

    _set_vorbis_tags(audio, metadata)

    # Cover art for Opus (stored as base64 FLAC Picture block)
    if cover_data:
        pic = Picture()
        pic.type = 3
        pic.mime = cover_mime
        pic.desc = "Cover"
        pic.data = cover_data
        audio["metadata_block_picture"] = [
            base64.b64encode(pic.write()).decode("ascii")
        ]

    audio.save()


def _set_vorbis_tags(audio, metadata: dict):
    """Set Vorbis-comment tags (FLAC/Opus), removing ones that no longer apply."""
    for key in ("album", "albumartist", "tracknumber", "compilation", "artists", "performer"):
        if key in audio:
            del audio[key]

    audio["title"] = metadata["title"]
    audio["artist"] = metadata["artist"]
    if metadata.get("artists"):
        audio["artists"] = metadata["artists"]
    if metadata.get("performers"):
        audio["performer"] = metadata["performers"]
    if metadata.get("album"):
        audio["album"] = metadata["album"]
    if metadata.get("album_artist"):
        audio["albumartist"] = metadata["album_artist"]
    if metadata.get("compilation"):
        audio["compilation"] = "1"
    if metadata.get("year"):
        audio["date"] = metadata["year"]
    if metadata.get("track_number"):
        audio["tracknumber"] = str(metadata["track_number"])
    if metadata.get("genre"):
        audio["genre"] = metadata["genre"]
