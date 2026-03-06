# Navidrome Discord Bot 🎵

A Discord bot that downloads music, automatically enriches it with proper metadata and cover art, and adds it to your Navidrome library.

## Features

- **Download from anywhere** — YouTube, SoundCloud, Bandcamp, and [hundreds more](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md)
- **Smart metadata** — Looks up MusicBrainz for accurate artist, album, year, genre, and track numbers
- **Cover art** — Pulls album art from Cover Art Archive, falls back to source thumbnails
- **Playlist support** — Drop a playlist URL and it handles every track
- **Auto-scan** — Triggers Navidrome to rescan after adding music
- **Search** — Search YouTube directly from Discord and pick a result

## Setup

### Prerequisites

- Python 3.11+
- `ffmpeg` installed (`sudo apt install ffmpeg` on your Pi)
- A Discord bot token ([create one here](https://discord.com/developers/applications))
- Navidrome running and accessible

### Install

```bash
git clone <your-repo>
cd navidrome-bot

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### Configure

```bash
cp .env.example .env
nano .env
```

Fill in:
- `DISCORD_TOKEN` — your bot token
- `NAVIDROME_URL` — e.g. `http://localhost:4533`
- `NAVIDROME_USER` / `NAVIDROME_PASSWORD` — admin credentials for triggering scans
- `MUSIC_LIBRARY_PATH` — the folder Navidrome reads from (e.g. `/media/music`)
- `DOWNLOAD_FORMAT` — `flac`, `mp3`, or `opus`

### Run

```bash
python bot.py
```

### Run as a Service (Raspberry Pi)

Create `/etc/systemd/system/navidrome-bot.service`:

```ini
[Unit]
Description=Navidrome Discord Bot
After=network.target

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/navidrome-bot
ExecStart=/home/pi/navidrome-bot/venv/bin/python bot.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Then:

```bash
sudo systemctl daemon-reload
sudo systemctl enable navidrome-bot
sudo systemctl start navidrome-bot
```

## Commands

| Command | Description |
|---------|-------------|
| `!add <url>` | Download from a URL |
| `!add <search query>` | Search YouTube, download top result |
| `!search <query>` | Search YouTube, pick from 5 results |
| `!scan` | Trigger Navidrome library rescan |
| `!status` | Check bot and scan status |
| `!help` | Show commands |

## How It Works

1. You send `!add <url or query>` in Discord
2. Bot downloads audio via yt-dlp
3. Looks up MusicBrainz for proper metadata (artist, album, year, genre, track #)
4. Fetches cover art from Cover Art Archive (or falls back to source thumbnail)
5. Writes tags + art directly into the audio file
6. Organizes into `Artist/Album/01 - Title.flac` structure
7. Triggers Navidrome to rescan and pick up the new files

## File Structure

```
navidrome-bot/
├── bot.py           # Discord bot + commands
├── downloader.py    # yt-dlp download logic
├── metadata.py      # MusicBrainz lookup + tag writing
├── library.py       # File organization + Navidrome API
├── config.py        # Configuration from .env
├── requirements.txt
├── .env.example
└── README.md
```

## Tips

- **Bandcamp** URLs give the best results since they already have great metadata
- For albums, paste the full album URL — it'll process all tracks
- The bot rate-limits to one download per user at a time to be nice to your Pi
- If metadata looks wrong, you can always fix it in Navidrome's web UI
