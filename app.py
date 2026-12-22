from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

from config import load_config, update_config
from stats import get_stats, clear_logs


app = FastAPI(
    title="DeepX Trading Dashboard API",
    version="1.0.0",
)


def verify_control_token(
    x_control_token: str | None = Header(default=None),
) -> None:
    expected = os.getenv("CONTROL_TOKEN", "").strip()

    if not expected:
        raise HTTPException(
            status_code=503,
            detail="CONTROL_TOKEN is not configured",
        )

    supplied = (x_control_token or "").strip()

    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid control token",
        )


@app.get("/")
def home() -> dict[str, str]:
    return {
        "service": "DeepX Trading Dashboard",
        "status": "online",
        "api": "/api",
    }


@app.get("/api")
def api_info() -> dict[str, str]:
    return {
        "status": "online",
        "message": "DeepX Dashboard API is running",
    }


@app.get("/api/config")
def api_get_config(
    x_control_token: str | None = Header(default=None),
) -> dict[str, Any]:
    verify_control_token(x_control_token)
    return load_config()


@app.put("/api/config")
def api_update_config(
    changes: dict[str, Any],
    x_control_token: str | None = Header(default=None),
) -> dict[str, Any]:
    verify_control_token(x_control_token)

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
def api_get_stats(
    x_control_token: str | None = Header(default=None),
) -> dict[str, Any]:
    verify_control_token(x_control_token)
    return get_stats()


@app.post("/api/stats/clear")
def api_clear_stats(
    x_control_token: str | None = Header(default=None),
) -> dict[str, Any]:
    verify_control_token(x_control_token)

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
