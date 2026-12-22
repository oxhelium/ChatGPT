from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

CONFIG_FILE = Path(__file__).resolve().parent / "bot_config.json"
LOCK = threading.RLock()

FIXED_PCT = 0.00015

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
    "pct": FIXED_PCT,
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
    if not isinstance(data, dict):
        raise ValueError("Config must be an object")

    cfg = json.loads(json.dumps(DEFAULT_CONFIG))

    mode = str(data.get("mode", cfg["mode"])).upper()
    if mode not in ("PCT", "TICK"):
        raise ValueError("mode must be PCT or TICK")
    cfg["mode"] = mode

    # PCT is intentionally fixed; legacy client values are ignored.
    cfg["pct"] = FIXED_PCT

    selected_range = data.get("notional_range", cfg["notional_range"])
    if not isinstance(selected_range, (list, tuple)) or len(selected_range) != 2:
        raise ValueError("notional_range must contain two values")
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
            return save_config(DEFAULT_CONFIG)

        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            return _validate(data)
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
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
    if not isinstance(changes, dict):
        raise ValueError("Config changes must be an object")

    with LOCK:
        current = load_config()
        changed_pairs = changes.get("pairs", {})
        if not isinstance(changed_pairs, dict):
            raise ValueError("pairs must be an object")

        merged = {
            **current,
            **changes,
            "pairs": {
                **current["pairs"],
                **changed_pairs,
            },
        }
        return save_config(merged)
