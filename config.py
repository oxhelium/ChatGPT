from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

CONFIG_FILE = Path("bot_config.json")
LOCK = threading.RLock()

NOTIONAL_RANGES = [
    [1000, 1500],
    [1500, 2000],
    [2000, 3000],
    [3000, 4000],
    [4000, 5000],
    [5000, 7000],
    [7000, 8000],
    [8000, 10000],
]

DEFAULT_CONFIG: dict[str, Any] = {
    "mode": "PCT",
    "pct": 0.00015,
    "tick_target": 1,
    "notional_range": [1000, 1500],
    "pairs": {
        "BTC": {"enabled": False, "initial_side": "LONG"},
        "ETH": {"enabled": False, "initial_side": "LONG"},
        "SOL": {"enabled": False, "initial_side": "LONG"},
        "DOGE": {"enabled": False, "initial_side": "LONG"},
        "HYPE": {"enabled": False, "initial_side": "LONG"},
        "SUI": {"enabled": False, "initial_side": "LONG"},
        "ZEC": {"enabled": False, "initial_side": "LONG"},
        "GOLD": {"enabled": False, "initial_side": "LONG"},
    },
}


def _validate(data: dict[str, Any]) -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))

    mode = str(data.get("mode", cfg["mode"])).upper()
    if mode not in ("PCT", "TICK"):
        raise ValueError("mode must be PCT or TICK")
    cfg["mode"] = mode

    pct = float(data.get("pct", cfg["pct"]))
    if not 0 < pct < 1:
        raise ValueError("pct must be between 0 and 1")
    cfg["pct"] = pct

    tick = int(data.get("tick_target", cfg["tick_target"]))
    if tick not in (1, 2):
        raise ValueError("tick_target must be 1 or 2")
    cfg["tick_target"] = tick

    selected_range = data.get("notional_range", cfg["notional_range"])
    selected_range = [int(selected_range[0]), int(selected_range[1])]
    if selected_range not in NOTIONAL_RANGES:
        raise ValueError("Invalid notional range")
    cfg["notional_range"] = selected_range

    pairs = data.get("pairs", {})
    if not isinstance(pairs, dict):
        raise ValueError("pairs must be an object")

    for symbol, default in cfg["pairs"].items():
        item = pairs.get(symbol, {})
        if not isinstance(item, dict):
            raise ValueError(f"Invalid pair config: {symbol}")

        side = str(item.get("initial_side", default["initial_side"])).upper()
        if side not in ("LONG", "SHORT"):
            raise ValueError(f"Invalid initial side: {symbol}")

        cfg["pairs"][symbol] = {
            "enabled": bool(item.get("enabled", default["enabled"])),
            "initial_side": side,
        }

    return cfg


def load_config() -> dict[str, Any]:
    with LOCK:
        if not CONFIG_FILE.exists():
            save_config(DEFAULT_CONFIG)
            return _validate(DEFAULT_CONFIG)

        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Config must be an object")
            return _validate(data)
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            return _validate(DEFAULT_CONFIG)


def save_config(data: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        cfg = _validate(data)
        temp_file = CONFIG_FILE.with_suffix(".tmp")
        temp_file.write_text(
            json.dumps(cfg, indent=2),
            encoding="utf-8",
        )
        os.replace(temp_file, CONFIG_FILE)
        return cfg


def update_config(changes: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        current = load_config()
        merged = {
            **current,
            **changes,
            "pairs": {
                **current["pairs"],
                **changes.get("pairs", {}),
            },
        }
        return save_config(merged)
