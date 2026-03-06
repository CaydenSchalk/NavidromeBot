"""
Downloads audio from URLs using yt-dlp and extracts initial metadata.
"""

import asyncio
import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from config import Config

logger = logging.getLogger(__name__)

# Format mapping for yt-dlp
FORMAT_MAP = {
    "flac": {"codec": "flac", "ext": "flac"},
    "mp3": {"codec": "libmp3lame", "ext": "mp3"},
    "opus": {"codec": "libopus", "ext": "opus"},
}


@dataclass
class DownloadResult:
    """Result of a download operation."""
    filepath: Path
    title: str = ""
    artist: str = ""
    album: str = ""
    track_number: int | None = None
    year: str = ""
    duration: float = 0.0
    thumbnail_url: str = ""
    source_url: str = ""
    is_playlist: bool = False
    playlist_tracks: list["DownloadResult"] = field(default_factory=list)


def _build_yt_dlp_opts(output_dir: str, fmt: str) -> dict:
    """Build yt-dlp options dict."""
    fmt_info = FORMAT_MAP.get(fmt, FORMAT_MAP["flac"])

    return {
        "format": "bestaudio/best",
        "paths": {"home": output_dir},
        "outtmpl": {"default": "%(title)s.%(ext)s"},
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": fmt_info["codec"] if fmt != "flac" else "flac",
                "preferredquality": "320" if fmt == "mp3" else "0",
            }
        ],
        "writethumbnail": True,
        "noplaylist": False,
        "ignoreerrors": True,
        "quiet": True,
        "no_warnings": True,
    }


async def extract_info(url: str) -> dict | None:
    """Extract metadata from a URL without downloading."""
    import yt_dlp

    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
    }

    def _extract():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)

    try:
        return await asyncio.get_event_loop().run_in_executor(None, _extract)
    except Exception as e:
        logger.error(f"Failed to extract info from {url}: {e}")
        return None


async def download(url: str, search: bool = False) -> DownloadResult | None:
    """
    Download audio from a URL or search query.
    
    Args:
        url: URL or search query
        search: If True, treat input as a search query (ytsearch)
    
    Returns:
        DownloadResult with file path and metadata, or None on failure.
    """
    import yt_dlp

    fmt = Config.DOWNLOAD_FORMAT
    fmt_info = FORMAT_MAP.get(fmt, FORMAT_MAP["flac"])
    output_dir = Config.TEMP_DIR
    os.makedirs(output_dir, exist_ok=True)

    # Handle search queries
    actual_url = f"ytsearch:{url}" if search else url

    opts = _build_yt_dlp_opts(output_dir, fmt)

    downloaded_files: list[dict] = []

    def _download():
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(actual_url, download=True)
            if info is None:
                return None
            return info

    try:
        info = await asyncio.get_event_loop().run_in_executor(None, _download)
    except Exception as e:
        logger.error(f"Download failed for {url}: {e}")
        return None

    if info is None:
        return None

    # Handle playlists
    entries = info.get("entries", [info])
    if entries is None:
        entries = [info]

    # Filter out None entries (failed downloads)
    entries = [e for e in entries if e is not None]

    if not entries:
        logger.error(f"No entries found for {url}")
        return None

    results = []
    for entry in entries:
        # Find the downloaded file
        title = entry.get("title", "Unknown")
        expected_ext = fmt_info["ext"]
        
        # yt-dlp may sanitize the filename differently, so search for it
        filepath = _find_downloaded_file(output_dir, title, expected_ext)

        if filepath is None:
            logger.warning(f"Could not find downloaded file for: {title}")
            continue

        result = DownloadResult(
            filepath=Path(filepath),
            title=entry.get("track") or entry.get("title", "Unknown"),
            artist=entry.get("artist") or entry.get("uploader") or entry.get("creator", "Unknown Artist"),
            album=entry.get("album", ""),
            track_number=entry.get("track_number"),
            year=str(entry.get("release_year") or entry.get("upload_date", "")[:4] or ""),
            duration=entry.get("duration", 0.0),
            thumbnail_url=entry.get("thumbnail", ""),
            source_url=entry.get("webpage_url", url),
        )
        results.append(result)

    if not results:
        return None

    # Single track
    if len(results) == 1:
        return results[0]

    # Playlist
    playlist_result = DownloadResult(
        filepath=Path(output_dir),
        title=info.get("title", "Playlist"),
        artist=results[0].artist if results else "Various Artists",
        album=info.get("title", ""),
        source_url=url,
        is_playlist=True,
        playlist_tracks=results,
    )
    return playlist_result


def _find_downloaded_file(directory: str, title: str, expected_ext: str) -> str | None:
    """Find a downloaded file in the output directory."""
    # Try exact match first
    for f in os.listdir(directory):
        if f.endswith(f".{expected_ext}"):
            # Good enough match - check if title words appear in filename
            fname_lower = f.lower()
            title_words = title.lower().split()
            if any(word in fname_lower for word in title_words if len(word) > 2):
                return os.path.join(directory, f)

    # Fallback: return most recently modified file with correct extension
    candidates = [
        os.path.join(directory, f)
        for f in os.listdir(directory)
        if f.endswith(f".{expected_ext}")
    ]
    if candidates:
        return max(candidates, key=os.path.getmtime)

    return None


async def search_and_pick(query: str, max_results: int = 5) -> list[dict]:
    """
    Search YouTube and return top results for the user to pick from.
    
    Returns list of dicts with: title, url, duration, uploader
    """
    import yt_dlp

    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "default_search": f"ytsearch{max_results}",
    }

    def _search():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(f"ytsearch{max_results}:{query}", download=False)

    try:
        info = await asyncio.get_event_loop().run_in_executor(None, _search)
    except Exception as e:
        logger.error(f"Search failed for {query}: {e}")
        return []

    if not info or "entries" not in info:
        return []

    results = []
    for entry in info["entries"]:
        if entry is None:
            continue
        results.append({
            "title": entry.get("title", "Unknown"),
            "url": entry.get("url", ""),
            "duration": entry.get("duration", 0),
            "uploader": entry.get("uploader", "Unknown"),
        })

    return results
