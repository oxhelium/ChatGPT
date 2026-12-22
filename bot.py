from __future__ import annotations

import asyncio
from decimal import Decimal

from bot_tick1 import (
    BotConfig,
    PerpAutonomousBot,
    SUPPORTED_SYMBOLS,
)
from config import load_config


PCT_VALUE = Decimal("0.00015")
PCT_POLL_INTERVAL = 0.10


class PerpDashboardBot(PerpAutonomousBot):

    def __init__(self, cfg: BotConfig) -> None:
        super().__init__(cfg)
        self.current_mode = None
        self.current_sides = {}

    def _next_initial_side(self, sym: str) -> bool:
        config = load_config()
        pair = config["pairs"].get(sym.upper(), {})
        return pair.get("initial_side", "LONG").upper() == "LONG"

    def _apply_notional(self, config: dict) -> None:
        low, high = config["notional_range"]
        self.cfg.min_notional_usdc = Decimal(str(low))
        self.cfg.max_notional_usdc = Decimal(str(high))

    def _pct_price_raw(
        self,
        mark_price_raw: int,
        sym: str,
        is_long: bool,
    ) -> int:
        spec = self._get_spec(sym)

        mark = Decimal(mark_price_raw)

        if is_long:
            target = mark * (Decimal("1") - PCT_VALUE)
        else:
            target = mark * (Decimal("1") + PCT_VALUE)

        return self._snap_price_raw(
            int(target),
            spec,
            is_long=is_long,
        )

    async def _pct_symbol_loop(self, sym: str) -> None:

        while not self._stop.is_set() and sym in self._enabled:

            try:
                config = load_config()

                if config["mode"] != "PCT":
                    return

                self._apply_notional(config)

                (
                    spec,
                    mark_raw,
                    best_bid_raw,
                    best_ask_raw,
                    active_pos,
                    active_orders,
                ) = await asyncio.to_thread(
                    self._read_snapshot,
                    sym,
                )

                if mark_raw <= 0:
                    await asyncio.sleep(PCT_POLL_INTERVAL)
                    continue

                if active_pos is not None:

                    pos_size_raw, pos_is_long, pos_entry_raw = active_pos

                    close_is_long = not pos_is_long

                    target_price = self._pct_price_raw(
                        mark_raw,
                        sym,
                        close_is_long,
                    )

                    if active_orders:

                        order = active_orders[0]
                        oid = int(getattr(order, "order_id"))

                        detail = await asyncio.to_thread(
                            self._fetch_order_detail,
                            oid,
                        )

                        remaining = (
                            int(getattr(detail, "size_remain", 0))
                            if detail is not None
                            else pos_size_raw
                        )

                        remaining = min(pos_size_raw, remaining)

                        previous = self._tracked.get(sym)

                        last_price = (
                            previous.target_price_raw
                            if previous and previous.is_close_order
                            else -1
                        )

                        if remaining > 0 and target_price != last_price:

                            await self._atomic_modify_maker(
                                sym=sym,
                                market_id=spec.market_id,
                                order_id=oid,
                                is_long=close_is_long,
                                new_price_raw=target_price,
                                remaining_size_raw=remaining,
                                is_close_order=True,
                            )

                    else:

                        await self._submit_limit_maker(
                            sym=sym,
                            market_id=spec.market_id,
                            is_long=close_is_long,
                            size_raw=pos_size_raw,
                            price_raw=target_price,
                            is_close_order=True,
                        )

                else:

                    self._entry_price_raw.pop(sym, None)

                    open_side = self._next_initial_side(sym)

                    if active_orders:

                        order = active_orders[0]
                        oid = int(getattr(order, "order_id"))

                        detail = await asyncio.to_thread(
                            self._fetch_order_detail,
                            oid,
                        )

                        if detail is None:
                            self._tracked.pop(sym, None)
                            await asyncio.sleep(PCT_POLL_INTERVAL)
                            continue

                        original_size = int(
                            getattr(detail, "size", 0)
                        )

                        remaining = int(
                            getattr(detail, "size_remain", 0)
                        )

                        filled = int(
                            getattr(
                                detail,
                                "size_filled",
                                max(0, original_size - remaining),
                            )
                        )

                        if remaining <= 0:
                            self._tracked.pop(sym, None)
                            await asyncio.sleep(PCT_POLL_INTERVAL)
                            continue

                        target_price = self._pct_price_raw(
                            mark_raw,
                            sym,
                            open_side,
                        )

                        previous = self._tracked.get(sym)

                        last_price = (
                            previous.target_price_raw
                            if previous and not previous.is_close_order
                            else -1
                        )

                        if target_price != last_price:

                            if filled > 0:
                                await self._cancel_order(
                                    sym,
                                    spec.market_id,
                                    oid,
                                )
                                continue

                            await self._atomic_modify_maker(
                                sym=sym,
                                market_id=spec.market_id,
                                order_id=oid,
                                is_long=open_side,
                                new_price_raw=target_price,
                                remaining_size_raw=remaining,
                                is_close_order=False,
                            )

                    else:

                        self._tracked.pop(sym, None)

                        open_size = self._open_size_raw(
                            mark_raw,
                            sym,
                        )

                        target_price = self._pct_price_raw(
                            mark_raw,
                            sym,
                            open_side,
                        )

                        await self._submit_limit_maker(
                            sym=sym,
                            market_id=spec.market_id,
                            is_long=open_side,
                            size_raw=open_size,
                            price_raw=target_price,
                            is_close_order=False,
                        )

            except asyncio.CancelledError:
                break

            except Exception as exc:
                await self.log_error(sym, exc)

                if not self.cfg.auto_restart_loop:
                    break

            await asyncio.sleep(PCT_POLL_INTERVAL)

    async def _symbol_loop(self, sym: str) -> None:

        config = load_config()

        if config["mode"] == "TICK":
            await super()._symbol_loop(sym)
        else:
            await self._pct_symbol_loop(sym)

    async def _restart_running_pairs(self) -> None:

        async with self._ctrl_lock:

            running = list(self._enabled)

            for sym in running:
                await self._disable_locked(sym)

            for sym in running:
                await self._enable_locked(sym)

    async def dashboard_loop(self) -> None:

        try:
            while not self._stop.is_set():

                config = load_config()

                mode = config["mode"]

                self._apply_notional(config)

                target = {
                    sym
                    for sym, pair in config["pairs"].items()
                    if sym in SUPPORTED_SYMBOLS and pair["enabled"]
                }

                sides = {
                    sym: pair["initial_side"]
                    for sym, pair in config["pairs"].items()
                }

                mode_changed = (
                    self.current_mode is not None
                    and self.current_mode != mode
                )

                sides_changed = (
                    self.current_sides != sides
                )

                if mode_changed or sides_changed:
                    await self._restart_running_pairs()

                await self.set_symbols(list(target))

                self.current_mode = mode
                self.current_sides = sides

                await asyncio.sleep(0.20)

        finally:
            self._stop.set()
            await self.set_symbols([])
            self.client.close()


async def run_dashboard_bot() -> None:

    cfg = BotConfig()

    # Load Dashboard notional range before bot initialization
    dashboard_config = load_config()
    low, high = dashboard_config["notional_range"]

    cfg.min_notional_usdc = Decimal(str(low))
    cfg.max_notional_usdc = Decimal(str(high))

    bot = PerpDashboardBot(cfg)

    await bot.dashboard_loop()

if __name__ == "__main__":
    asyncio.run(run_dashboard_bot())
