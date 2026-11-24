import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # Discord
    DISCORD_TOKEN: str = os.getenv("DISCORD_TOKEN", "")

    # Navidrome
    NAVIDROME_URL: str = os.getenv("NAVIDROME_URL", "http://localhost:4533")
    NAVIDROME_USER: str = os.getenv("NAVIDROME_USER", "admin")
    NAVIDROME_PASSWORD: str = os.getenv("NAVIDROME_PASSWORD", "")

    # Paths
    MUSIC_LIBRARY_PATH: str = os.getenv("MUSIC_LIBRARY_PATH", "/media/music")
    TEMP_DIR: str = os.getenv("TEMP_DIR", "/tmp/navidrome-bot")

    # Download
    DOWNLOAD_FORMAT: str = os.getenv("DOWNLOAD_FORMAT", "flac")

    # Single-track downloads all go into one album instead of one album per song
    SINGLES_ALBUM: str = os.getenv("SINGLES_ALBUM", "Bot Downloads")
    SINGLES_ALBUM_ARTIST: str = os.getenv("SINGLES_ALBUM_ARTIST", "Various Artists")

    # Optional channel restriction
    ALLOWED_CHANNELS: list[int] = [
        int(ch.strip())
        for ch in os.getenv("ALLOWED_CHANNELS", "").split(",")
        if ch.strip()
    ]

    @classmethod
    def validate(cls) -> list[str]:
        errors = []
        if not cls.DISCORD_TOKEN:
            errors.append("DISCORD_TOKEN is required")
        if not cls.NAVIDROME_PASSWORD:
            errors.append("NAVIDROME_PASSWORD is required")
        if not os.path.isdir(cls.MUSIC_LIBRARY_PATH):
            errors.append(f"MUSIC_LIBRARY_PATH does not exist: {cls.MUSIC_LIBRARY_PATH}")
        return errors
