from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from config import load_config, update_config
from stats import get_stats, clear_logs


BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"
FAVICON_FILE = BASE_DIR / "1777494463091.png"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("jojo-market-maker")


async def start_trading_bot() -> None:
    from bot import run_dashboard_bot

    logger.info("Starting Jojo Market Maker Bot")
    await run_dashboard_bot()


@asynccontextmanager
async def lifespan(app: FastAPI):
    bot_task = asyncio.create_task(start_trading_bot(), name="jojo-market-maker-bot")
    app.state.bot_task = bot_task

    def report_bot_exit(task: asyncio.Task) -> None:
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.exception(
                "Trading bot task stopped with an error",
                exc_info=(type(error), error, error.__traceback__),
            )
        else:
            logger.error("Trading bot task stopped unexpectedly")

    bot_task.add_done_callback(report_bot_exit)

    yield

    bot_task.cancel()
    try:
        await bot_task
    except asyncio.CancelledError:
        pass
    except Exception:
        logger.exception("Error while shutting down trading bot")


app = FastAPI(
    title="Jojo Market Maker Bot",
    version="1.2.0",
    lifespan=lifespan,
)


@app.get("/")
def home():
    if not INDEX_FILE.is_file():
        raise HTTPException(status_code=404, detail="index.html not found")
    return FileResponse(INDEX_FILE, media_type="text/html")


@app.get("/favicon.png")
def favicon():
    if not FAVICON_FILE.is_file():
        raise HTTPException(status_code=404, detail="favicon.png not found")
    return FileResponse(FAVICON_FILE, media_type="image/png")


@app.get("/api")
def api_info() -> dict[str, str]:
    return {
        "status": "online",
        "message": "Jojo Market Maker Bot API is running",
    }


@app.get("/api/config")
def api_get_config() -> dict[str, Any]:
    return load_config()


@app.put("/api/config")
def api_update_config(changes: dict[str, Any]) -> dict[str, Any]:
    try:
        updated = update_config(changes)
        return {"success": True, "config": updated}
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/stats")
def api_get_stats() -> dict[str, Any]:
    return get_stats()


@app.post("/api/stats/clear")
def api_clear_stats() -> dict[str, Any]:
    try:
        return {"success": True, "stats": clear_logs()}
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Could not clear logs") from exc


@app.get("/health")
def health(request: Request) -> JSONResponse:
    task = getattr(request.app.state, "bot_task", None)
    if task is None:
        return JSONResponse(
            content={"status": "starting", "bot": "not_started"},
            status_code=503,
        )
    if task.done():
        if task.cancelled():
            detail = "cancelled"
        else:
            error = task.exception()
            detail = type(error).__name__ if error is not None else "stopped"
        return JSONResponse(
            content={"status": "unhealthy", "bot": detail},
            status_code=503,
        )
    return JSONResponse(
        content={"status": "healthy", "bot": "running"},
        status_code=200,
    )
