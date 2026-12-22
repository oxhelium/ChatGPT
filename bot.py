from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

from bot_tick1 import (
    BotConfig,
    PerpAutonomousBot,
    SUPPORTED_SYMBOLS,
)
from config import load_config
from stats import record_event


PCT_VALUE = Decimal("0.00015")
PCT_POLL_INTERVAL = 0.10


class PerpDashboardBot(PerpAutonomousBot):

    def __init__(self, cfg: BotConfig) -> None:
        super().__init__(cfg)
        self.current_mode = None
        self.current_sides = {}
        self._position_seen: set[str] = set()

    @staticmethod
    def _safe_record_event(
        event: str,
        symbol: str = "",
        side: str = "",
        error_name: str = "",
    ) -> None:
        try:
            record_event(
                event,
                symbol=symbol,
                side=side,
                error_name=error_name,
            )
        except Exception as exc:
            # Statistics must never interrupt an exchange operation.
            print(f"Statistics write failed: {type(exc).__name__}", flush=True)

    async def log_open(self, sym: str, is_long: bool, price_raw: int) -> None:
        await super().log_open(sym, is_long, price_raw)
        self._safe_record_event("open", sym, "LONG" if is_long else "SHORT")

    async def log_close(self, sym: str, is_long: bool, price_raw: int) -> None:
        await super().log_close(sym, is_long, price_raw)
        self._safe_record_event("close", sym, "LONG" if is_long else "SHORT")

    async def log_modify(self, sym: str, is_long: bool, price_raw: int) -> None:
        await super().log_modify(sym, is_long, price_raw)
        self._safe_record_event("modify", sym, "LONG" if is_long else "SHORT")

    async def log_error(self, sym: str, exc: Exception) -> None:
        await super().log_error(sym, exc)
        self._safe_record_event("error", sym, error_name=type(exc).__name__)

    def _read_snapshot(self, sym: str):
        snapshot = list(super()._read_snapshot(sym))
        active_pos = snapshot[4]
        active_orders = list(snapshot[5])

        # The base Tick engine and PCT engine both consume this snapshot.
        # Remove an opposite-purpose leftover order before it can be mistaken
        # for a close order (when a position exists) or a fresh entry (when it
        # does not). Orders without an exposed side field are left untouched.
        if active_pos is not None:
            expected_order_side = not active_pos[1]  # close side
        else:
            expected_order_side = self._next_initial_side(sym)  # entry side

        kept_orders = []
        for order in active_orders:
            order_side = self._order_is_long(order)
            if order_side is not None and order_side != expected_order_side:
                order_id = int(getattr(order, "order_id"))
                try:
                    self.client.perp_market.cancel_order(
                        market_id=int(snapshot[0].market_id),
                        order_id=order_id,
                    )
                except Exception as exc:
                    if "OrderNotFound" not in str(exc) and "22_13" not in str(exc):
                        raise
                self._tracked.pop(sym, None)
            else:
                kept_orders.append(order)

        snapshot[5] = kept_orders
        active_orders = kept_orders

        if active_pos is not None:
            self._position_seen.add(sym)
        elif sym in self._position_seen and not active_orders:
            self._position_seen.discard(sym)
            self._safe_record_event("fully_closed", sym)

        return tuple(snapshot)

    @staticmethod
    def _order_is_long(order: Any) -> bool | None:
        value = getattr(order, "is_long", None)
        if value is None:
            return None
        return bool(value)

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
                    _best_bid_raw,
                    _best_ask_raw,
                    active_pos,
                    active_orders,
                ) = await asyncio.to_thread(self._read_snapshot, sym)

                if mark_raw <= 0:
                    await asyncio.sleep(PCT_POLL_INTERVAL)
                    continue

                if active_pos is not None:
                    pos_size_raw, pos_is_long, _pos_entry_raw = active_pos
                    close_is_long = not pos_is_long

                    if active_orders:
                        order = active_orders[0]
                        order_side = self._order_is_long(order)

                        # A same-direction order is an unfilled entry remainder,
                        # not a close order. Remove it before managing the exit.
                        if order_side is not None and order_side == pos_is_long:
                            await self._cancel_order(
                                sym, spec.market_id, int(getattr(order, "order_id"))
                            )
                            await asyncio.sleep(PCT_POLL_INTERVAL)
                            continue

                        oid = int(getattr(order, "order_id"))
                        detail = await asyncio.to_thread(self._fetch_order_detail, oid)
                        remaining = (
                            int(getattr(detail, "size_remain", 0))
                            if detail is not None
                            else pos_size_raw
                        )
                        remaining = min(pos_size_raw, remaining)
                        target_price = self._pct_price_raw(
                            mark_raw, sym, close_is_long
                        )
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
                        target_price = self._pct_price_raw(
                            mark_raw, sym, close_is_long
                        )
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
                        order_side = self._order_is_long(order)

                        # A close order left after its position disappeared must
                        # not be re-labelled or modified into a new entry order.
                        if order_side is not None and order_side != open_side:
                            await self._cancel_order(sym, spec.market_id, oid)
                            await asyncio.sleep(PCT_POLL_INTERVAL)
                            continue

                        detail = await asyncio.to_thread(self._fetch_order_detail, oid)
                        if detail is None:
                            self._tracked.pop(sym, None)
                            await asyncio.sleep(PCT_POLL_INTERVAL)
                            continue

                        original_size = int(getattr(detail, "size", 0))
                        remaining = int(getattr(detail, "size_remain", 0))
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

                        target_price = self._pct_price_raw(mark_raw, sym, open_side)
                        previous = self._tracked.get(sym)
                        last_price = (
                            previous.target_price_raw
                            if previous and not previous.is_close_order
                            else -1
                        )

                        if target_price != last_price:
                            if filled > 0:
                                # A partially filled entry may have a position
                                # update in flight. Cancel only its unfilled
                                # remainder; the next snapshot manages the position.
                                await self._cancel_order(sym, spec.market_id, oid)
                                await asyncio.sleep(PCT_POLL_INTERVAL)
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
                        open_size = self._open_size_raw(mark_raw, sym)
                        target_price = self._pct_price_raw(mark_raw, sym, open_side)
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
                sides_changed = self.current_sides != sides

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
    dashboard_config = load_config()
    low, high = dashboard_config["notional_range"]
    cfg.min_notional_usdc = Decimal(str(low))
    cfg.max_notional_usdc = Decimal(str(high))

    bot = PerpDashboardBot(cfg)
    await bot.dashboard_loop()


if __name__ == "__main__":
    asyncio.run(run_dashboard_bot())
