"""
Manages the music library: file organization and Navidrome scan triggering.
Files are organized as: Artist/Album/TrackNum - Title.ext
"""

import hashlib
import logging
import os
import re
import shutil
from pathlib import Path

import aiohttp

from config import Config

logger = logging.getLogger(__name__)


def sanitize_filename(name: str) -> str:
    """Remove or replace characters that are problematic in filenames."""
    # Replace path separators and other problematic chars
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    # Remove leading/trailing dots and spaces
    name = name.strip(". ")
    # Collapse multiple spaces/underscores
    name = re.sub(r"[_\s]+", " ", name)
    # Truncate to reasonable length
    return name[:200] if name else "Unknown"


def organize_file(filepath: Path, artist: str, album: str, title: str,
                  track_number: int | None = None, single: bool = False,
                  album_artist: str = "") -> Path:
    """
    Move a downloaded file into the proper library structure.

    Singles:   MUSIC_LIBRARY_PATH/<SINGLES_ALBUM>/Artist - Title.ext
    Albums:    MUSIC_LIBRARY_PATH/AlbumArtist/Album/TrackNum - Title.ext
    If no album: MUSIC_LIBRARY_PATH/Artist/Title.ext

    Returns the final path of the file.
    """
    library = Path(Config.MUSIC_LIBRARY_PATH)
    ext = filepath.suffix

    safe_artist = sanitize_filename(album_artist or artist) or "Unknown Artist"
    safe_title = sanitize_filename(title) or "Unknown"

    if single:
        dest_dir = library / sanitize_filename(Config.SINGLES_ALBUM)
        filename = f"{sanitize_filename(artist)} - {safe_title}{ext}"
    elif album:
        safe_album = sanitize_filename(album)
        dest_dir = library / safe_artist / safe_album

        if track_number:
            filename = f"{track_number:02d} - {safe_title}{ext}"
        else:
            filename = f"{safe_title}{ext}"
    else:
        dest_dir = library / safe_artist
        filename = f"{safe_title}{ext}"

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / filename

    # Handle duplicates
    if dest_path.exists():
        base = dest_path.stem
        counter = 1
        while dest_path.exists():
            dest_path = dest_dir / f"{base} ({counter}){ext}"
            counter += 1

    shutil.move(str(filepath), str(dest_path))
    logger.info(f"Organized: {dest_path}")
    return dest_path


def cleanup_temp(filepath: Path):
    """Clean up temp files associated with a download."""
    if not filepath.exists():
        return

    directory = filepath.parent
    stem = filepath.stem

    # Remove thumbnail files left by yt-dlp
    for f in directory.iterdir():
        if f.stem == stem and f.suffix in (".jpg", ".jpeg", ".png", ".webp", ".json"):
            try:
                f.unlink()
            except Exception:
                pass


async def trigger_scan() -> bool:
    """
    Trigger a Navidrome library scan via the Subsonic API.
    
    Returns True if scan was triggered successfully.
    """
    # Navidrome uses the Subsonic API
    # Auth: uses token-based auth (salt + md5(password + salt))
    import secrets

    salt = secrets.token_hex(8)
    token = hashlib.md5(
        (Config.NAVIDROME_PASSWORD + salt).encode()
    ).hexdigest()

    params = {
        "u": Config.NAVIDROME_USER,
        "t": token,
        "s": salt,
        "v": "1.16.1",
        "c": "NavidromeDiscordBot",
        "f": "json",
    }

    url = f"{Config.NAVIDROME_URL}/rest/startScan"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    status = data.get("subsonic-response", {}).get("status")
                    if status == "ok":
                        logger.info("Navidrome scan triggered successfully")
                        return True
                    else:
                        logger.warning(f"Navidrome scan response: {data}")
                        return False
                else:
                    logger.error(f"Navidrome scan failed with status {resp.status}")
                    return False
    except Exception as e:
        logger.error(f"Failed to trigger Navidrome scan: {e}")
        return False


async def get_scan_status() -> dict:
    """Check the current scan status."""
    import secrets

    salt = secrets.token_hex(8)
    token = hashlib.md5(
        (Config.NAVIDROME_PASSWORD + salt).encode()
    ).hexdigest()

    params = {
        "u": Config.NAVIDROME_USER,
        "t": token,
        "s": salt,
        "v": "1.16.1",
        "c": "NavidromeDiscordBot",
        "f": "json",
    }

    url = f"{Config.NAVIDROME_URL}/rest/getScanStatus"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data.get("subsonic-response", {}).get("scanStatus", {})
    except Exception as e:
        logger.error(f"Failed to get scan status: {e}")
    return {}
