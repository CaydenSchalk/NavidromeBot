"""
Navidrome Discord Bot
Automatically downloads music, enriches metadata, and adds it to your Navidrome library.

Commands:
  !add <url>          - Download from URL (YouTube, SoundCloud, Bandcamp, etc.)
  !add <search query> - Search YouTube and download the top result
  !search <query>     - Search YouTube and pick from results
  !scan               - Trigger a Navidrome library rescan
  !status             - Check bot and scan status
  !help               - Show help
"""

import asyncio
import logging
import os
import shutil
import sys
from pathlib import Path

import discord
from discord.ext import commands

from cleanup import clean_artist
from config import Config
from downloader import download, search_and_pick
from library import cleanup_temp, organize_file, trigger_scan, get_scan_status
from metadata import enrich_metadata
from artist_index import index as artist_index

_artist_index_task = None

# ── Logging ──────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("bot.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("navidrome-bot")

# ── Bot Setup ────────────────────────────────────────────────────────
intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)

# Track active downloads to prevent spam
active_downloads: set[int] = set()  # user IDs currently downloading


def is_allowed_channel(ctx: commands.Context) -> bool:
    """Check if command is in an allowed channel."""
    if not Config.ALLOWED_CHANNELS:
        return True
    return ctx.channel.id in Config.ALLOWED_CHANNELS


# ── Events ───────────────────────────────────────────────────────────

@bot.event
async def on_ready():
    logger.info(f"Bot connected as {bot.user} (ID: {bot.user.id})")
    logger.info(f"Music library: {Config.MUSIC_LIBRARY_PATH}")
    logger.info(f"Download format: {Config.DOWNLOAD_FORMAT}")

    # Ensure temp dir exists
    os.makedirs(Config.TEMP_DIR, exist_ok=True)

    # Load the library's artist names (and refresh them every few hours)
    global _artist_index_task
    if _artist_index_task is None:
        _artist_index_task = asyncio.create_task(artist_index.refresh_forever())

    await bot.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.listening,
            name="!add <song>",
        )
    )


# ── Commands ─────────────────────────────────────────────────────────

@bot.command(name="add")
async def add_music(ctx: commands.Context, *, query: str):
    """
    Download and add music to the library.
    Accepts URLs (YouTube, SoundCloud, Bandcamp, etc.) or search queries.
    """
    if not is_allowed_channel(ctx):
        return

    if ctx.author.id in active_downloads:
        await ctx.reply("⏳ You already have a download in progress. Please wait.")
        return

    active_downloads.add(ctx.author.id)

    try:
        # Determine if input is a URL or search query
        is_url = query.startswith(("http://", "https://", "www."))
        search = not is_url

        if search:
            status_msg = await ctx.reply(f"🔍 Searching for: **{query}**...")
        else:
            status_msg = await ctx.reply(f"⬇️ Downloading...")

        # Download
        result = await download(query, search=search)

        if result is None:
            await status_msg.edit(content="❌ Download failed. Check the URL or try a different search.")
            return

        # Handle playlist
        if result.is_playlist:
            await _handle_playlist(ctx, status_msg, result)
            return

        # Single track
        await _handle_single_track(ctx, status_msg, result)

    except Exception as e:
        logger.error(f"Error in !add: {e}", exc_info=True)
        await ctx.reply(f"❌ Something went wrong: {str(e)[:200]}")
    finally:
        active_downloads.discard(ctx.author.id)


async def _handle_single_track(ctx: commands.Context, status_msg: discord.Message, result):
    """Process a single downloaded track."""
    await status_msg.edit(content=f"🏷️ Enriching metadata for: **{result.title}**...")

    # Enrich metadata
    final_meta = await enrich_metadata(
        filepath=result.filepath,
        title=result.title,
        artist=result.artist,
        album=result.album,
        year=result.year,
        track_number=result.track_number,
        thumbnail_url=result.thumbnail_url,
        single=True,
    )

    # Organize into library
    await status_msg.edit(content=f"📁 Adding to library...")

    final_path = organize_file(
        filepath=result.filepath,
        artist=final_meta["primary_artist"],
        album=final_meta.get("album", ""),
        title=final_meta["title"],
        track_number=final_meta.get("track_number"),
        single=True,
    )

    # Clean up temp files
    cleanup_temp(result.filepath)

    # Trigger scan
    scan_ok = await trigger_scan()

    # Build response
    embed = discord.Embed(
        title="✅ Added to Library",
        color=discord.Color.green(),
    )
    embed.add_field(name="Title", value=final_meta["title"], inline=True)
    embed.add_field(name="Artist", value=final_meta["artist"], inline=True)

    if final_meta.get("album"):
        embed.add_field(name="Album", value=final_meta["album"], inline=True)
    if final_meta.get("year"):
        embed.add_field(name="Year", value=final_meta["year"], inline=True)
    if final_meta.get("genre"):
        embed.add_field(name="Genre", value=final_meta["genre"], inline=True)

    cover_status = "✅" if final_meta.get("has_cover_art") else "❌"
    embed.add_field(name="Cover Art", value=cover_status, inline=True)

    scan_status = "✅ Scan triggered" if scan_ok else "⚠️ Scan failed (manual scan may be needed)"
    embed.set_footer(text=scan_status)

    await status_msg.edit(content=None, embed=embed)


async def _handle_playlist(ctx: commands.Context, status_msg: discord.Message, result):
    """Process a playlist of tracks."""
    tracks = result.playlist_tracks
    total = len(tracks)
    success = 0
    failed = 0

    await status_msg.edit(
        content=f"📀 Processing playlist: **{result.title}** ({total} tracks)..."
    )

    playlist_album = result.album or result.title
    track_artists = {clean_artist(t.artist) for t in tracks if t.artist}
    playlist_album_artist = (track_artists.pop() if len(track_artists) == 1
                             else Config.SINGLES_ALBUM_ARTIST)

    for i, track in enumerate(tracks, 1):
        try:
            await status_msg.edit(
                content=f"🏷️ Processing track {i}/{total}: **{track.title}**..."
            )

            final_meta = await enrich_metadata(
                filepath=track.filepath,
                title=track.title,
                artist=track.artist,
                album=playlist_album,
                year=track.year,
                track_number=i,
                thumbnail_url=track.thumbnail_url,
                album_artist=playlist_album_artist,
            )

            organize_file(
                filepath=track.filepath,
                artist=final_meta["artist"],
                album=final_meta["album"],
                title=final_meta["title"],
                track_number=final_meta.get("track_number") or i,
                album_artist=final_meta["album_artist"],
            )

            cleanup_temp(track.filepath)
            success += 1

        except Exception as e:
            logger.error(f"Failed to process playlist track {track.title}: {e}")
            failed += 1

    # Trigger scan once after all tracks
    scan_ok = await trigger_scan()

    embed = discord.Embed(
        title="📀 Playlist Added",
        color=discord.Color.green() if failed == 0 else discord.Color.orange(),
    )
    embed.add_field(name="Playlist", value=result.title, inline=False)
    embed.add_field(name="Succeeded", value=str(success), inline=True)
    embed.add_field(name="Failed", value=str(failed), inline=True)

    scan_status = "✅ Scan triggered" if scan_ok else "⚠️ Scan failed"
    embed.set_footer(text=scan_status)

    await status_msg.edit(content=None, embed=embed)


@bot.command(name="search")
async def search_music(ctx: commands.Context, *, query: str):
    """Search for music and pick from results."""
    if not is_allowed_channel(ctx):
        return

    status_msg = await ctx.reply(f"🔍 Searching: **{query}**...")

    results = await search_and_pick(query, max_results=5)

    if not results:
        await status_msg.edit(content="❌ No results found.")
        return

    # Build selection embed
    embed = discord.Embed(
        title=f"Search Results: {query}",
        description="React with a number to download, or ❌ to cancel.",
        color=discord.Color.blue(),
    )

    number_emojis = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]

    for i, r in enumerate(results):
        duration = _format_duration(r.get("duration", 0))
        embed.add_field(
            name=f"{number_emojis[i]} {r['title'][:80]}",
            value=f"by {r['uploader']} • {duration}",
            inline=False,
        )

    await status_msg.edit(content=None, embed=embed)

    # Add reaction options
    for i in range(len(results)):
        await status_msg.add_reaction(number_emojis[i])
    await status_msg.add_reaction("❌")

    # Wait for reaction
    def check(reaction, user):
        return (
            user == ctx.author
            and reaction.message.id == status_msg.id
            and str(reaction.emoji) in number_emojis[:len(results)] + ["❌"]
        )

    try:
        reaction, user = await bot.wait_for("reaction_add", timeout=60.0, check=check)
    except asyncio.TimeoutError:
        await status_msg.edit(content="⏰ Search timed out.", embed=None)
        return

    if str(reaction.emoji) == "❌":
        await status_msg.edit(content="🚫 Search cancelled.", embed=None)
        return

    # Get selection
    idx = number_emojis.index(str(reaction.emoji))
    selected = results[idx]

    await status_msg.edit(
        content=f"⬇️ Downloading: **{selected['title']}**...",
        embed=None,
    )

    # Download and process
    active_downloads.add(ctx.author.id)
    try:
        result = await download(selected["url"])
        if result is None:
            await status_msg.edit(content="❌ Download failed.")
            return

        await _handle_single_track(ctx, status_msg, result)
    except Exception as e:
        logger.error(f"Error in !search download: {e}", exc_info=True)
        await ctx.reply(f"❌ Something went wrong: {str(e)[:200]}")
    finally:
        active_downloads.discard(ctx.author.id)


@bot.command(name="scan")
async def scan_library(ctx: commands.Context):
    """Trigger a Navidrome library rescan."""
    if not is_allowed_channel(ctx):
        return

    msg = await ctx.reply("🔄 Triggering library scan...")
    ok = await trigger_scan()

    if ok:
        await msg.edit(content="✅ Library scan triggered! New music should appear shortly.")
    else:
        await msg.edit(content="❌ Failed to trigger scan. Check bot logs.")


@bot.command(name="status")
async def bot_status(ctx: commands.Context):
    """Show bot and Navidrome status."""
    if not is_allowed_channel(ctx):
        return

    scan = await get_scan_status()

    embed = discord.Embed(title="🤖 Bot Status", color=discord.Color.blue())
    embed.add_field(name="Library Path", value=Config.MUSIC_LIBRARY_PATH, inline=False)
    embed.add_field(name="Format", value=Config.DOWNLOAD_FORMAT.upper(), inline=True)
    embed.add_field(name="Active Downloads", value=str(len(active_downloads)), inline=True)

    if scan:
        scanning = scan.get("scanning", False)
        count = scan.get("count", 0)
        embed.add_field(
            name="Scan Status",
            value=f"{'🔄 Scanning...' if scanning else '✅ Idle'} ({count} items)",
            inline=False,
        )

    await ctx.reply(embed=embed)


@bot.command(name="help")
async def show_help(ctx: commands.Context):
    """Show bot commands."""
    embed = discord.Embed(
        title="🎵 Navidrome Bot",
        description="Add music to your Navidrome library from Discord!",
        color=discord.Color.purple(),
    )
    embed.add_field(
        name="!add <url>",
        value="Download from YouTube, SoundCloud, Bandcamp, etc.",
        inline=False,
    )
    embed.add_field(
        name="!add <search query>",
        value="Search YouTube and download the top result.",
        inline=False,
    )
    embed.add_field(
        name="!search <query>",
        value="Search YouTube and pick from 5 results.",
        inline=False,
    )
    embed.add_field(
        name="!scan",
        value="Trigger a Navidrome library rescan.",
        inline=False,
    )
    embed.add_field(
        name="!status",
        value="Check bot and Navidrome status.",
        inline=False,
    )

    await ctx.reply(embed=embed)


# ── Helpers ──────────────────────────────────────────────────────────

def _format_duration(seconds: float) -> str:
    """Format seconds as M:SS."""
    if not seconds:
        return "?"
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


# ── Entry Point ──────────────────────────────────────────────────────

def main():
    errors = Config.validate()
    if errors:
        for e in errors:
            logger.error(f"Config error: {e}")
        logger.error("Fix the above errors in your .env file.")
        sys.exit(1)

    logger.info("Starting Navidrome Discord Bot...")
    bot.run(Config.DISCORD_TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
