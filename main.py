"""
Unified launcher — runs the Discord bot AND FastAPI server concurrently.

Usage:
    python main.py          # both bot + API
    python main.py --api    # API only (no Discord bot)
    python main.py --bot    # bot only  (original behaviour)

The API server runs in a background thread using uvicorn, while the
Discord bot runs on the main asyncio event loop (required by discord.py).
"""

import argparse
import asyncio
import logging
import os
import signal
import sys
import threading

import config
from api.runtime_status import configure_bot

WORKERS = int(os.getenv("API_WORKERS", "1"))

# ── Logging (must happen before any module-level loggers) ────────────────────

os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(name)-30s | %(levelname)-7s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler("logs/bot.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("dsa_bot.launcher")


# ── API Server ───────────────────────────────────────────────────────────────

def start_api_server(host: str = "0.0.0.0", port: int = 8000, workers: int = 1) -> None:
    """Start the FastAPI server with uvicorn (blocking)."""
    import uvicorn
    from api.app import create_app

    app = create_app()
    logger.info("Starting API server on %s:%d (workers=%d) ...", host, port, workers)
    if workers > 1:
        uvicorn.run(app, host=host, port=port, log_level="info", access_log=False, workers=workers)
    else:
        uvicorn.run(app, host=host, port=port, log_level="info", access_log=False)


async def run_combined(host: str, port: int) -> None:
    """Keep the two event loops independent, but fail the service as a unit."""
    import uvicorn
    from api.app import create_app
    from bot import bot
    from api.runtime_status import set_bot_ready, set_scheduler_running

    token = config.DISCORD_BOT_TOKEN
    if not token or token == "your_discord_bot_token_here":
        raise RuntimeError("DISCORD_BOT_TOKEN not set")

    server = uvicorn.Server(uvicorn.Config(
        create_app(), host=host, port=port, access_log=False,
        lifespan="on", timeout_graceful_shutdown=10,
    ))
    thread = threading.Thread(target=server.run, name="api-server", daemon=True)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_stop(*_):
        loop.call_soon_threadsafe(stopping.set)

    previous = {sig: signal.signal(sig, request_stop)
                for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        thread.start()
        deadline = loop.time() + 60
        # Uvicorn sets started only after ASGI startup and socket binding.
        while not stopping.is_set() and not server.started:
            if not thread.is_alive() or loop.time() >= deadline:
                raise RuntimeError("API failed to become ready")
            await asyncio.sleep(0.1)
        if stopping.is_set():
            return

        if not thread.is_alive() or server.should_exit:
            raise RuntimeError("API failed to become ready")
        logger.info("API ready, starting Discord bot")
        async with bot:
            task = asyncio.create_task(bot.start(token))
            try:
                while not stopping.is_set():
                    if not thread.is_alive():
                        raise RuntimeError("API exited unexpectedly")
                    if task.done():
                        task.result()  # propagate a Discord startup/runtime exception
                        raise RuntimeError("Discord bot exited unexpectedly")
                    await asyncio.sleep(0.1)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    finally:
        server.should_exit = True
        set_bot_ready(False)
        set_scheduler_running(False)
        if thread.is_alive():
            await asyncio.to_thread(thread.join, 12)
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if thread.is_alive():
            logger.error("API shutdown deadline exceeded")


# -- Discord Bot --------------------------------------------------------------

def start_bot() -> None:
    """Import and run the Discord bot (blocks on bot.run)."""
    # Defer import so bot.py module-level code only runs when needed
    from bot import main as bot_main
    bot_main()


# ── Entry Point ──────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="DSA Accountability Bot Launcher")
    parser.add_argument("--api", action="store_true", help="Run API server only")
    parser.add_argument("--bot", action="store_true", help="Run Discord bot only")
    parser.add_argument("--port", type=int, default=int(os.getenv("API_PORT", "8000")),
                        help="API server port (default: 8000)")
    parser.add_argument("--host", type=str, default=os.getenv("API_HOST", "0.0.0.0"),
                        help="API server host (default: 0.0.0.0)")
    parser.add_argument("--workers", type=int, default=None,
                        help="Number of uvicorn workers (API-only mode; default: env API_WORKERS or 1)")
    args = parser.parse_args()

    if args.api:
        # API-only mode
        configure_bot(False)
        workers = args.workers if args.workers is not None else WORKERS
        logger.info("Launching in API-only mode.")
        start_api_server(args.host, args.port, workers=workers)

    elif args.bot:
        # Bot-only mode (original behaviour)
        configure_bot(True)
        logger.info("Launching in bot-only mode.")
        start_bot()

    else:
        # Default: both
        configure_bot(True)
        asyncio.run(run_combined(args.host, args.port))


if __name__ == "__main__":
    main()
