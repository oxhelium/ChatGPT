from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Any

DATA_FILE = Path(__file__).resolve().parent / "bot_stats.json"
BD_TIMEZONE = ZoneInfo("Asia/Dhaka")
LOCK = threading.RLock()
MAX_LOGS = 50

EVENT_KEYS = {
    "open": "open_orders",
    "close": "close_orders",
    "modify": "modifications",
    "fully_closed": "fully_closed",
    "error": "errors",
}


def _now() -> datetime:
    return datetime.now(BD_TIMEZONE)


def _today() -> str:
    return _now().strftime("%Y-%m-%d")


def _empty_stats() -> dict[str, Any]:
    return {
        "date": _today(),
        "counts": {
            "open_orders": 0,
            "close_orders": 0,
            "modifications": 0,
            "fully_closed": 0,
            "errors": 0,
        },
        "logs": [],
    }


def _read_data() -> dict[str, Any]:
    if not DATA_FILE.exists():
        return _empty_stats()

    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_stats()

        if data.get("date") != _today():
            return _empty_stats()

        if not isinstance(data.get("counts"), dict):
            return _empty_stats()

        if not isinstance(data.get("logs"), list):
            data["logs"] = []

        defaults = _empty_stats()["counts"]
        for key, value in defaults.items():
            data["counts"].setdefault(key, value)

        data["logs"] = data["logs"][-MAX_LOGS:]
        return data

    except (OSError, ValueError, TypeError):
        return _empty_stats()


def _write_data(data: dict[str, Any]) -> None:
    temp_file = DATA_FILE.with_suffix(".tmp")
    temp_file.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp_file.replace(DATA_FILE)


def record_event(
    event: str,
    symbol: str = "",
    side: str = "",
    error_name: str = "",
) -> dict[str, Any]:
    event = event.strip().lower()

    if event not in EVENT_KEYS:
        raise ValueError("Unknown event type")

    with LOCK:
        data = _read_data()
        now = _now()
        time_text = now.strftime("%H:%M:%S")

        data["counts"][EVENT_KEYS[event]] += 1

        if event == "error":
            message = f"🔴 {time_text} ➖ {error_name or 'Error'}"
            color = "brown"
        elif event == "fully_closed":
            message = (
                f"🟡 {time_text} ➖ Fully Closed ➖ "
                f"{symbol} ➖ {side}"
            )
            color = "yellow"
        elif event == "close":
            message = f"🟡 {time_text} ➖ Close ➖ {symbol} ➖ {side}"
            color = "yellow"
        elif event == "modify":
            message = f"🔵 {time_text} ➖ Modify ➖ {symbol} ➖ {side}"
            color = "blue"
        else:
            color = "green" if side.upper() == "LONG" else "red"
            message = (
                f"{'🟢' if color == 'green' else '🔴'} "
                f"{time_text} ➖ Open ➖ {symbol} ➖ {side}"
            )

        data["logs"].append({
            "time": now.isoformat(),
            "event": event,
            "symbol": symbol,
            "side": side.upper(),
            "message": message,
            "color": color,
        })

        data["logs"] = data["logs"][-MAX_LOGS:]
        _write_data(data)
        return data


def get_stats() -> dict[str, Any]:
    with LOCK:
        data = _read_data()
        _write_data(data)
        return data


def clear_logs() -> dict[str, Any]:
    with LOCK:
        data = _read_data()
        data["logs"] = []
        _write_data(data)
        return data
