
import json
import os
import threading
from pathlib import Path

from aiohttp import web
from dotenv import load_dotenv

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = ROOT_DIR / "settings.json"
EXAMPLE_SETTINGS_PATH = ROOT_DIR / "settings Example.json"
PORT = 10000
server_ready = threading.Event()


def _required_environment(env):
    required = (
        "DISCORD_TOKEN",
        "DISCORD_CLIENT_ID",
        "TURSO_DATABASE_URL",
        "TURSO_AUTH_TOKEN",
        "LAVALINK_HOST",
        "LAVALINK_PORT",
        "LAVALINK_PASSWORD",
    )
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise RuntimeError(
            "Missing required environment variables: " + ", ".join(missing)
        )

    try:
        client_id = int(env["DISCORD_CLIENT_ID"])
    except ValueError:
        raise RuntimeError("DISCORD_CLIENT_ID must be an integer.") from None

    try:
        lavalink_port = int(env["LAVALINK_PORT"])
    except ValueError:
        raise RuntimeError("LAVALINK_PORT must be an integer.") from None
    if not 1 <= lavalink_port <= 65535:
        raise RuntimeError("LAVALINK_PORT must be between 1 and 65535.")

    try:
        port = int(env.get("PORT", "10000"))
    except ValueError:
        raise RuntimeError("PORT must be an integer.") from None
    if not 1 <= port <= 65535:
        raise RuntimeError("PORT must be between 1 and 65535.")

    secure_value = (env.get("LAVALINK_SECURE") or "false").strip().lower()
    if secure_value not in {"true", "false"}:
        raise RuntimeError("LAVALINK_SECURE must be either true or false.")

    return {
        "client_id": client_id,
        "lavalink_port": lavalink_port,
        "port": port,
        "lavalink_secure": secure_value == "true",
    }


def prepare_settings(env, settings_path=SETTINGS_PATH, example_path=EXAMPLE_SETTINGS_PATH):
    values = _required_environment(env)
    if settings_path.exists():
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
    else:
        settings = json.loads(example_path.read_text(encoding="utf-8"))

    if not isinstance(settings, dict):
        raise RuntimeError("Vocard settings must be a JSON object.")

    settings["token"] = env["DISCORD_TOKEN"]
    settings["client_id"] = values["client_id"]
    settings["genius_token"] = env.get("GENIUS_TOKEN", "")
    settings["turso_database_url"] = env["TURSO_DATABASE_URL"]
    settings["turso_auth_token"] = env["TURSO_AUTH_TOKEN"]

    nodes = settings.setdefault("nodes", {})
    if not isinstance(nodes, dict):
        raise RuntimeError("Vocard settings 'nodes' must be a JSON object.")
    node = nodes.setdefault("DEFAULT", {})
    if not isinstance(node, dict):
        raise RuntimeError("Vocard settings 'nodes.DEFAULT' must be a JSON object.")
    node.update({
        "host": env["LAVALINK_HOST"],
        "port": values["lavalink_port"],
        "password": env["LAVALINK_PASSWORD"],
        "secure": values["lavalink_secure"],
    })
    node.setdefault("identifier", "DEFAULT")

    settings_path.write_text(
        json.dumps(settings, indent=4) + "\n",
        encoding="utf-8",
    )
    return settings, values["port"]


async def health(request):
    return web.json_response({"status": "ok"})


async def on_startup(app):
    server_ready.set()


def run_health_server():
    app = web.Application()
    app.router.add_get("/health", health)
    app.on_startup.append(on_startup)

    web.run_app(
        app,
        host="0.0.0.0",
        port=PORT,
        handle_signals=False,
        print=None
    )


if __name__ == "__main__":
    _, PORT = prepare_settings(os.environ)

    health_thread = threading.Thread(
        target=run_health_server,
        daemon=True
    )
    health_thread.start()

    if not server_ready.wait(timeout=30):
        raise RuntimeError("Health server failed to start")

    print(f"Health server running on port {PORT}")

    import main

    main.update.check_version(with_msg=True)
    main.bot.run(main.bot_config.token, root_logger=True)
