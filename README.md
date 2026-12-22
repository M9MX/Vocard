<a href="https://discord.gg/wRCgB7vBQv">
    <img src="https://img.shields.io/discord/811542332678996008?color=7289DA&label=Support&logo=discord&style=for-the-badge" alt="Discord">
</a>

# Vocard Bot
Vocard is a highly customizable Discord music bot, designed to deliver a user-friendly experience. It offers support for a wide range of streaming platforms including Youtube, Soundcloud, Spotify, Twitch, and more.

## Features
* Fast song loading
* Works with slash and message commands
* Lightweight design
* Smooth playback
* Clean and nice interface
* Supports many music platforms (YouTube, SoundCloud, Spotify, Apple Music etc.)
* Built-in playlist support
* Fully customizable settings
* Lyrics support
* Various sound effects
* Multiple languages available
* Easy to update
* Supports docker
* [One Click Installer](https://github.com/ChocoMeow/Vocard-Installer)
* [Premium dashboard](https://github.com/ChocoMeow/Vocard-Dashboard)

## Screenshot
![features](https://github.com/user-attachments/assets/2a1baf75-d1c8-41d1-a66f-7011e96d5feb)

## Requirements
* [Python 3.11+](https://www.python.org/downloads/)
* [Lavalink Server (Requires 4.0.0+)](https://github.com/freyacodes/Lavalink)

## Setup
Please see the [Setup Page](https://docs.vocard.xyz/latest/bot/setup) in the docs to run this bot yourself!

## Turso database
Vocard stores guild settings and user data (playlists, playlist permissions, history, and inbox) in a remote Turso database. Create a Turso database and set `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` in the environment. At startup, Vocard creates `guild_settings(guild_id INTEGER PRIMARY KEY, document TEXT NOT NULL)` and `users(user_id INTEGER PRIMARY KEY, document TEXT NOT NULL)`. Each `document` column contains the complete JSON record, retaining the existing nested data shape. For local configuration, the same values can be set in `settings.json` using the fields in `settings Example.json`; environment variables take precedence.

On Render, add `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` as service environment variables. The existing Dockerfile and `render_start.py` startup command remain in use.

### Render environment variables
Set these variables in the Render service's **Environment** settings:

| Variable | Required | Description |
| --- | --- | --- |
| `DISCORD_TOKEN` | Yes | Discord bot token |
| `DISCORD_CLIENT_ID` | Yes | Discord application ID (integer) |
| `GENIUS_TOKEN` | No | Genius API token; only needed for Genius lyrics |
| `TURSO_DATABASE_URL` | Yes | Turso database URL |
| `TURSO_AUTH_TOKEN` | Yes | Authentication token for that Turso database |
| `LAVALINK_HOST` | Yes | Lavalink server hostname |
| `LAVALINK_PORT` | Yes | Lavalink server port (integer) |
| `LAVALINK_PASSWORD` | Yes | Lavalink server password |
| `LAVALINK_SECURE` | No | Whether Lavalink uses TLS (`true` or `false`; defaults to `false`) |
| `PORT` | No | Render web-service port; defaults to `10000` when unset |

`render_start.py` loads these values before importing `main`, creates `settings.json` from `settings Example.json` if needed, and overlays the environment configuration while preserving all other settings. Lavalink values populate the existing `nodes.DEFAULT` configuration; the host and credentials are not hardcoded. Render's health check is available at `GET /health` on `0.0.0.0:$PORT`. Startup reports missing variable names without printing their values.

To carry over existing data, use the database tools for a one-time export of the old collections:

```sh
mongoexport --uri "$LEGACY_MONGODB_URL" --db "$LEGACY_MONGODB_NAME" --collection Settings --out settings-export.json
mongoexport --uri "$LEGACY_MONGODB_URL" --db "$LEGACY_MONGODB_NAME" --collection Users --out users-export.json
python import_legacy_data.py --settings settings-export.json --users users-export.json
```

Set `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` for the importer. The import tool accepts JSON or JSONL exports and handles Extended JSON integer wrappers; the old database credentials are only needed for this manual export and are not used by Vocard at runtime.

### Dashboard compatibility
The linked [Vocard Dashboard](https://github.com/ChocoMeow/Vocard-Dashboard) does not connect to MongoDB or use a database driver; it keeps websocket sessions and connected bot/user state in process memory. No dashboard database migration is needed. The bot-to-dashboard IPC/websocket protocol is unchanged.

## Need Help?
Join the [Vocard Support Discord](https://discord.gg/wRCgB7vBQv) for help or questions.

