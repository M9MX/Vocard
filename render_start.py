
import os
import threading

from aiohttp import web
from dotenv import load_dotenv

load_dotenv()

PORT = int(os.environ.get("PORT", "10000"))
server_ready = threading.Event()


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
    turso_database_url = os.getenv("TURSO_DATABASE_URL")
    turso_auth_token = os.getenv("TURSO_AUTH_TOKEN")
    if not turso_database_url or not turso_auth_token:
        raise RuntimeError("TURSO_DATABASE_URL and TURSO_AUTH_TOKEN must be configured")

    health_thread = threading.Thread(
        target=run_health_server,
        daemon=True
    )
    health_thread.start()

    if not server_ready.wait(timeout=30):
        raise RuntimeError("Health server failed to start")

    print(f"Health server running on port {PORT}")

    import main

    main.bot_config.turso_database_url = turso_database_url
    main.bot_config.turso_auth_token = turso_auth_token
    main.update.check_version(with_msg=True)
    main.bot.run(main.bot_config.token, root_logger=True)
