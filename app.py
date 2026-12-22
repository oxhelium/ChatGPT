from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from config import load_config, update_config
from stats import get_stats, clear_logs


BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("deepx-dashboard")


async def start_trading_bot() -> None:
    try:
        from bot import run_dashboard_bot

        logger.info("Starting DeepX Trading Bot")
        await run_dashboard_bot()

    except asyncio.CancelledError:
        raise

    except Exception:
        logger.exception("Trading Bot stopped بسبب error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    bot_task = asyncio.create_task(start_trading_bot())
    app.state.bot_task = bot_task

    yield

    bot_task.cancel()

    try:
        await bot_task
    except asyncio.CancelledError:
        pass


app = FastAPI(
    title="DeepX Trading Dashboard",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/")
def home():
    if not INDEX_FILE.is_file():
        raise HTTPException(
            status_code=404,
            detail="index.html not found",
        )

    return FileResponse(
        INDEX_FILE,
        media_type="text/html",
    )


@app.get("/api")
def api_info() -> dict[str, str]:
    return {
        "status": "online",
        "message": "DeepX Dashboard API is running",
    }


@app.get("/api/config")
def api_get_config() -> dict[str, Any]:
    return load_config()


@app.put("/api/config")
def api_update_config(
    changes: dict[str, Any],
) -> dict[str, Any]:
    try:
        updated = update_config(changes)

        return {
            "success": True,
            "config": updated,
        }

    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@app.get("/api/stats")
def api_get_stats() -> dict[str, Any]:
    return get_stats()


@app.post("/api/stats/clear")
def api_clear_stats() -> dict[str, Any]:
    try:
        data = clear_logs()

        return {
            "success": True,
            "stats": data,
        }

    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="Could not clear logs",
        ) from exc


@app.get("/health")
def health() -> JSONResponse:
    return JSONResponse(
        content={"status": "healthy"},
        status_code=200,
    )
