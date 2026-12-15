"""Persistent live paper-trading engine for the UT Bot Stepped Trailing SL strategy."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, time, timedelta
import json
import math
import os
from pathlib import Path
import threading
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from app.ut_bot_tsl_strategy import (
    TslPositionTracker,
    UtBotTslConfig,
    build_closed_trade_record,
    normalize_candles_series,
    prepare_ut_bot_tsl_indicators,
    step_tsl_bar,
)

IST = ZoneInfo("Asia/Kolkata")
NSE_OPEN_TIME = time(9, 15)
NSE_CLOSE_TIME = time(15, 30)

TIMEFRAME_MINUTES: dict[str, int] = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "60m": 60,
    "1D": 1440,
}


def is_nse_market_open(now_ist: datetime | None = None) -> tuple[bool, str]:
    """Return whether NSE cash market is currently in the 09:15-15:30 IST session."""
    now = now_ist or datetime.now(IST)
    if now.weekday() >= 5:
        return False, "Weekend — NSE closed (opens Mon 09:15 IST)"
    t = now.time()
    if t < NSE_OPEN_TIME:
        return False, "Pre-market — waiting for 09:15 IST open"
    if t > NSE_CLOSE_TIME:
        return False, "Market closed after 15:30 IST"
    return True, "NSE Live Market Session (09:15–15:30 IST)"


def _default_paper_state() -> dict[str, Any]:
    return {
        "enabled": False,
        "started_at": None,
        "last_tick_at": None,
        "last_error": "",
        "market_hours_only": True,
        "timeframe": "1m",
        "symbols": ["BEML"],
        "missing_symbols": [],
        "config": asdict(UtBotTslConfig()),
        "positions": {},
        "last_processed_ts": {},
        "latest_quotes": {},
        "trades": [],
        "order_log": [],
        "realized_pnl": 0.0,
        "total_fees": 0.0,
    }


def _config_from_dict(raw: dict[str, Any]) -> UtBotTslConfig:
    defaults = asdict(UtBotTslConfig())
    merged = {k: raw.get(k, v) for k, v in defaults.items()}
    return UtBotTslConfig(
        key_value=max(0.1, float(merged["key_value"])),
        atr_period=max(1, int(merged["atr_period"])),
        target_pts=max(0.1, float(merged["target_pts"])),
        initial_sl_pts=max(0.1, float(merged["initial_sl_pts"])),
        trail_step_pts=max(0.1, float(merged["trail_step_pts"])),
        trail_shift_pts=max(0.0, float(merged["trail_shift_pts"])),
        qty=max(1, int(merged["qty"])),
        initial_capital=max(1000.0, float(merged["initial_capital"])),
        fee_pct=max(0.0, float(merged["fee_pct"])),
        tick_size=max(0.001, float(merged["tick_size"])),
    )


def _tracker_from_dict(raw: dict[str, Any] | None) -> TslPositionTracker:
    if not raw or not raw.get("side"):
        return TslPositionTracker()
    return TslPositionTracker(
        side=int(raw.get("side", 0)),
        entry_price=float(raw["entry_price"]) if raw.get("entry_price") is not None else None,
        entry_time=raw.get("entry_time"),
        entry_fee=float(raw.get("entry_fee", 0.0)),
        initial_sl=float(raw["initial_sl"]) if raw.get("initial_sl") is not None else None,
        active_sl=float(raw["active_sl"]) if raw.get("active_sl") is not None else None,
        active_target=float(raw["active_target"]) if raw.get("active_target") is not None else None,
        applied_steps=int(raw.get("applied_steps", 0)),
    )


def _is_bar_confirmed(bar_ts: pd.Timestamp, timeframe: str, now_ist: datetime) -> bool:
    """Return True once the candle's close time has passed."""
    ts = bar_ts.to_pydatetime()
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=IST)
    else:
        ts = ts.astimezone(IST)

    if timeframe == "1D":
        if ts.date() < now_ist.date():
            return True
        return ts.date() == now_ist.date() and now_ist.time() >= NSE_CLOSE_TIME

    mins = TIMEFRAME_MINUTES.get(timeframe, 1)
    return now_ist >= (ts + timedelta(minutes=mins))


def _format_bar_time(bar_ts: pd.Timestamp, timeframe: str) -> str:
    return bar_ts.strftime("%Y-%m-%d") if timeframe == "1D" else bar_ts.strftime("%Y-%m-%d %H:%M")


class UtBotPaperEngine:
    """Thread-safe, DB/JSON-persisted paper trading state machine for UT Bot TSL."""

    STORAGE_KEY = "paper_trading_ut_tsl"

    def __init__(self, state_file: Path, storage: Any = None) -> None:
        self.state_file = state_file
        self.storage = storage
        self._lock = threading.RLock()
        self._state = self._load()

    def _load(self) -> dict[str, Any]:
        if self.storage is not None:
            stored = self.storage.get_json(self.STORAGE_KEY)
            if isinstance(stored, dict):
                base = _default_paper_state()
                base.update(stored)
                return base
        if not self.state_file.exists():
            return _default_paper_state()
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            base = _default_paper_state()
            base.update(raw)
            if self.storage is not None:
                self.storage.set_json(self.STORAGE_KEY, base)
            return base
        except (OSError, json.JSONDecodeError):
            return _default_paper_state()

    def _save(self) -> None:
        if self.storage is not None:
            self.storage.set_json(self.STORAGE_KEY, self._state)
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.state_file)

    def start(
        self,
        symbols: list[str],
        timeframe: str,
        config: UtBotTslConfig,
        market_hours_only: bool,
        now_ist: datetime | None = None,
        missing_symbols: list[str] | None = None,
    ) -> dict[str, Any]:
        """Enable live paper trading with the given symbols, timeframe, and strategy config."""
        now = now_ist or datetime.now(IST)
        with self._lock:
            self._state["enabled"] = True
            self._state["started_at"] = now.isoformat(timespec="seconds")
            self._state["last_error"] = ""
            self._state["market_hours_only"] = bool(market_hours_only)
            self._state["timeframe"] = timeframe
            self._state["symbols"] = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
            self._state["missing_symbols"] = list(missing_symbols or [])
            self._state["config"] = asdict(config)
            # Reset cursors for flat symbols so newly started paper trading anchors at the live bar
            # rather than replaying historical signals since a prior stopped session.
            for sym in list(self._state["last_processed_ts"].keys()):
                if sym not in self._state["positions"]:
                    del self._state["last_processed_ts"][sym]
            self._state["order_log"].insert(0, {
                "time": now.strftime("%Y-%m-%d %H:%M:%S"),
                "symbol": ", ".join(self._state["symbols"]),
                "action": "ENGINE_STARTED",
                "side": "SYSTEM",
                "price": None,
                "details": (
                    f"TF {timeframe} | Key {config.key_value} | ATR {config.atr_period} | "
                    f"Tgt {config.target_pts} | SL {config.initial_sl_pts} | "
                    f"TSL +{config.trail_shift_pts}/+{config.trail_step_pts}"
                ),
            })
            self._state["order_log"] = self._state["order_log"][:250]
            self._save()
            return self.get_snapshot(now)

    def stop(self, now_ist: datetime | None = None) -> dict[str, Any]:
        """Pause live paper trading while keeping open positions and history."""
        now = now_ist or datetime.now(IST)
        with self._lock:
            self._state["enabled"] = False
            self._state["order_log"].insert(0, {
                "time": now.strftime("%Y-%m-%d %H:%M:%S"),
                "symbol": "ALL",
                "action": "ENGINE_STOPPED",
                "side": "SYSTEM",
                "price": None,
                "details": "Paper trading paused by user.",
            })
            self._state["order_log"] = self._state["order_log"][:250]
            self._save()
            return self.get_snapshot(now)

    def reset(self, initial_capital: float | None = None, now_ist: datetime | None = None) -> dict[str, Any]:
        """Reset all paper trades, positions, logs, and P&L."""
        now = now_ist or datetime.now(IST)
        with self._lock:
            prev_cfg = _config_from_dict(self._state.get("config", {}))
            cap = float(initial_capital) if initial_capital is not None else prev_cfg.initial_capital
            new_cfg = UtBotTslConfig(**{**asdict(prev_cfg), "initial_capital": cap})
            symbols = self._state.get("symbols", ["BEML"])
            timeframe = self._state.get("timeframe", "1m")
            market_hours_only = self._state.get("market_hours_only", True)
            self._state = _default_paper_state()
            self._state["symbols"] = symbols
            self._state["timeframe"] = timeframe
            self._state["market_hours_only"] = market_hours_only
            self._state["config"] = asdict(new_cfg)
            self._save()
            return self.get_snapshot(now)

    def set_error(self, message: str) -> None:
        with self._lock:
            self._state["last_error"] = message
            self._save()

    def manual_close_position(
        self,
        symbol: str,
        exit_price: float | None = None,
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        """Square off an open paper position immediately at provided or latest price."""
        now = now_ist or datetime.now(IST)
        sym = symbol.strip().upper()
        with self._lock:
            raw_pos = self._state["positions"].get(sym)
            if not raw_pos or not raw_pos.get("side"):
                raise ValueError(f"No open paper position found for {sym}.")

            config = _config_from_dict(self._state["config"])
            tracker = _tracker_from_dict(raw_pos)
            quote = self._state["latest_quotes"].get(sym, {})
            fill = float(exit_price) if exit_price is not None else float(quote.get("last_close") or tracker.entry_price)
            exit_time_str = now.strftime("%Y-%m-%d %H:%M")

            trade = build_closed_trade_record(
                tracker, sym, sym, fill, exit_time_str, "Manual Square-Off", config
            )
            self._state["trades"].insert(0, trade)
            self._state["realized_pnl"] = round(float(self._state["realized_pnl"]) + float(trade["net_pnl"]), 2)
            self._state["total_fees"] = round(float(self._state["total_fees"]) + float(trade["fees"]), 2)
            self._state["order_log"].insert(0, {
                "time": now.strftime("%Y-%m-%d %H:%M:%S"),
                "symbol": sym,
                "action": "MANUAL_EXIT",
                "side": trade["side"],
                "price": round(fill, 2),
                "details": f"Manual Square-Off | Net P&L: {trade['net_pnl']:+.2f}",
            })
            self._state["order_log"] = self._state["order_log"][:250]
            del self._state["positions"][sym]
            self._save()
            return self.get_snapshot(now)

    def process_candles(
        self,
        candles_by_symbol: dict[str, list[list[Any]]],
        now_ist: datetime | None = None,
        replay_unprocessed: bool = False,
    ) -> dict[str, Any]:
        """Evaluate newly confirmed candles and update open positions, orders, and MTM P&L."""
        now = now_ist or datetime.now(IST)
        market_open, _ = is_nse_market_open(now)

        with self._lock:
            config = _config_from_dict(self._state["config"])
            timeframe = str(self._state.get("timeframe", "1m"))
            market_hours_only = bool(self._state.get("market_hours_only", True))
            can_execute = bool(self._state.get("enabled")) and (market_open or not market_hours_only or replay_unprocessed)

            for sym, raw_candles in candles_by_symbol.items():
                norm_df = normalize_candles_series(raw_candles)
                if norm_df.empty:
                    continue
                prep_df = prepare_ut_bot_tsl_indicators(norm_df, config)

                # Always update live quote (LTP & UT stop) even if market is closed or bar is forming.
                last_row = prep_df.iloc[-1]
                self._state["latest_quotes"][sym] = {
                    "symbol": sym,
                    "last_time": _format_bar_time(last_row["timestamp"], timeframe),
                    "last_close": round(float(last_row["close"]), 2),
                    "ut_stop": round(float(last_row["ut_stop"]), 2),
                    "latest_signal": (
                        "BUY"
                        if bool(last_row["buy_signal"])
                        else ("SELL" if bool(last_row["sell_signal"]) else "HOLD")
                    ),
                }

                if not can_execute:
                    continue

                confirmed_rows = [
                    row
                    for row in prep_df.itertuples(index=False)
                    if _is_bar_confirmed(row.timestamp, timeframe, now)
                ]
                if not confirmed_rows:
                    continue

                last_cursor_iso = self._state["last_processed_ts"].get(sym)
                if last_cursor_iso is None and not replay_unprocessed:
                    # First live tick after clicking Start: anchor at latest confirmed bar so
                    # historical bars before Start are NOT traded retroactively.
                    latest_confirmed = confirmed_rows[-1]
                    self._state["last_processed_ts"][sym] = latest_confirmed.timestamp.isoformat()
                    continue

                if last_cursor_iso is None and replay_unprocessed:
                    # Replay test mode: start from the beginning of the latest trading date in candles.
                    latest_date = confirmed_rows[-1].timestamp.date()
                    last_cursor_ts = pd.Timestamp(datetime.combine(latest_date, time(0, 0)) - timedelta(seconds=1))
                else:
                    last_cursor_ts = pd.Timestamp(last_cursor_iso) if last_cursor_iso else None
                tracker = _tracker_from_dict(self._state["positions"].get(sym))
                processed_any = False

                for row in confirmed_rows:
                    if last_cursor_ts is not None:
                        cmp_cursor = last_cursor_ts
                        row_tz = getattr(row.timestamp, "tzinfo", None)
                        if row_tz is not None and cmp_cursor.tzinfo is None:
                            cmp_cursor = cmp_cursor.tz_localize(row_tz)
                        elif row_tz is None and cmp_cursor.tzinfo is not None:
                            cmp_cursor = cmp_cursor.tz_localize(None)
                        if row.timestamp <= cmp_cursor:
                            continue

                    bar_str = _format_bar_time(row.timestamp, timeframe)
                    closed_list, events = step_tsl_bar(
                        tracker=tracker,
                        symbol=sym,
                        company=sym,
                        bar_time_str=bar_str,
                        open_p=float(row.open),
                        high_p=float(row.high),
                        low_p=float(row.low),
                        close_p=float(row.close),
                        buy_signal=bool(row.buy_signal),
                        sell_signal=bool(row.sell_signal),
                        config=config,
                    )
                    for trade in closed_list:
                        self._state["trades"].insert(0, trade)
                        self._state["realized_pnl"] = round(
                            float(self._state["realized_pnl"]) + float(trade["net_pnl"]), 2
                        )
                        self._state["total_fees"] = round(
                            float(self._state["total_fees"]) + float(trade["fees"]), 2
                        )

                    for ev in events:
                        self._state["order_log"].insert(0, ev)

                    last_cursor_ts = row.timestamp
                    self._state["last_processed_ts"][sym] = row.timestamp.isoformat()
                    processed_any = True

                if processed_any:
                    if tracker.side != 0:
                        self._state["positions"][sym] = asdict(tracker)
                    elif sym in self._state["positions"]:
                        del self._state["positions"][sym]

            self._state["order_log"] = self._state["order_log"][:250]
            self._state["last_tick_at"] = now.isoformat(timespec="seconds")
            self._state["last_error"] = ""
            self._save()
            return self.get_snapshot(now)

    def get_snapshot(self, now_ist: datetime | None = None) -> dict[str, Any]:
        """Build the current paper trading dashboard payload with live MTM P&L."""
        now = now_ist or datetime.now(IST)
        market_open, market_status = is_nse_market_open(now)

        with self._lock:
            config = _config_from_dict(self._state.get("config", {}))
            qty = float(config.qty)
            open_positions: list[dict[str, Any]] = []
            unrealized_total = 0.0

            for sym, raw_pos in sorted(self._state.get("positions", {}).items()):
                tracker = _tracker_from_dict(raw_pos)
                if tracker.side == 0 or tracker.entry_price is None:
                    continue
                quote = self._state.get("latest_quotes", {}).get(sym, {})
                ltp = float(quote.get("last_close") or tracker.entry_price)
                pts = (ltp - tracker.entry_price) if tracker.side == 1 else (tracker.entry_price - ltp)
                mtm_pnl = pts * qty - tracker.entry_fee
                notional = tracker.entry_price * qty + tracker.entry_fee
                ret_pct = (mtm_pnl / notional * 100.0) if notional > 0 else 0.0
                unrealized_total += mtm_pnl

                open_positions.append({
                    "symbol": sym,
                    "side": "LONG" if tracker.side == 1 else "SHORT",
                    "entry_time": tracker.entry_time,
                    "entry_price": round(tracker.entry_price, 2),
                    "ltp": round(ltp, 2),
                    "active_sl": round(tracker.active_sl, 2) if tracker.active_sl is not None else None,
                    "active_target": round(tracker.active_target, 2) if tracker.active_target is not None else None,
                    "trailing_steps": tracker.applied_steps,
                    "qty": config.qty,
                    "points": round(pts, 2),
                    "unrealized_pnl": round(mtm_pnl, 2),
                    "return_pct": round(ret_pct, 2),
                })

            trades = list(self._state.get("trades", []))
            wins = [t for t in trades if t["net_pnl"] > 0]
            losses = [t for t in trades if t["net_pnl"] <= 0]
            net_wins = sum(t["net_pnl"] for t in wins)
            net_losses = abs(sum(t["net_pnl"] for t in losses))
            pf = (net_wins / net_losses) if net_losses > 0 else (float("inf") if net_wins > 0 else 0.0)

            realized_pnl = float(self._state.get("realized_pnl", 0.0))
            overall_pnl = realized_pnl + unrealized_total
            final_equity = config.initial_capital + overall_pnl

            return {
                "enabled": bool(self._state.get("enabled", False)),
                "started_at": self._state.get("started_at"),
                "last_tick_at": self._state.get("last_tick_at"),
                "last_error": self._state.get("last_error", ""),
                "market_open": market_open,
                "market_status": market_status,
                "market_hours_only": bool(self._state.get("market_hours_only", True)),
                "timeframe": self._state.get("timeframe", "1m"),
                "symbols": list(self._state.get("symbols", ["BEML"])),
                "missing_symbols": list(self._state.get("missing_symbols", [])),
                "config": asdict(config),
                "summary": {
                    "initial_capital": round(config.initial_capital, 2),
                    "final_equity": round(final_equity, 2),
                    "overall_net_pnl": round(overall_pnl, 2),
                    "overall_return_pct": round((overall_pnl / config.initial_capital * 100.0), 2)
                    if config.initial_capital > 0
                    else 0.0,
                    "realized_pnl": round(realized_pnl, 2),
                    "unrealized_pnl": round(unrealized_total, 2),
                    "total_fees": round(float(self._state.get("total_fees", 0.0)), 2),
                    "open_positions_count": len(open_positions),
                    "closed_trades": len(trades),
                    "winning_trades": len(wins),
                    "losing_trades": len(losses),
                    "win_rate_pct": round((len(wins) / len(trades) * 100.0), 2) if trades else 0.0,
                    "profit_factor": round(pf, 2) if math.isfinite(pf) else "INF",
                    "total_points": round(
                        sum(t["points"] for t in trades) + sum(p["points"] for p in open_positions), 2
                    ),
                },
                "open_positions": open_positions,
                "latest_quotes": list(self._state.get("latest_quotes", {}).values()),
                "trades": trades,
                "order_log": list(self._state.get("order_log", [])),
            }
