"""Python port & simulator for 'UT Bot | Stepped Trailing SL (Long & Short)' Pine v5 strategy."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import math
from typing import Any

import numpy as np
import pandas as pd

from app.sleeping_stock_strategy import (
    _max_drawdown_amt,
    _max_drawdown_pct,
    compute_tv_atr,
)


@dataclass(frozen=True)
class UtBotTslConfig:
    """Adjustable parameters matching the Pine v5 UT Bot + Stepped TSL strategy."""

    key_value: float = 6.0
    atr_period: int = 2
    target_pts: float = 8.0
    initial_sl_pts: float = 4.0
    trail_step_pts: float = 3.0
    trail_shift_pts: float = 1.0
    qty: int = 1
    initial_capital: float = 100000.0
    fee_pct: float = 0.0
    tick_size: float = 0.05


def normalize_candles_series(candles: list[list[Any]]) -> pd.DataFrame:
    """Convert Upstox OHLCV candle arrays into a chronologically sorted DataFrame."""
    if not candles:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    frame = pd.DataFrame(candles, columns=["datetime", "open", "high", "low", "close", "volume", "oi"])
    frame["timestamp"] = pd.to_datetime(frame["datetime"])
    for col in ("open", "high", "low", "close", "volume"):
        frame[col] = frame[col].astype(float)

    frame = (
        frame[["timestamp", "open", "high", "low", "close", "volume"]]
        .sort_values("timestamp")
        .drop_duplicates("timestamp")
        .reset_index(drop=True)
    )
    return frame


def prepare_ut_bot_tsl_indicators(frame: pd.DataFrame, config: UtBotTslConfig) -> pd.DataFrame:
    """Compute Pine v5 UT Bot trailing stop and buy/sell crossover signals."""
    df = frame.copy()
    x_atr = compute_tv_atr(df, config.atr_period)
    n_loss = config.key_value * x_atr

    closes = df["close"].to_numpy(dtype=float)
    losses = n_loss.to_numpy(dtype=float)
    stops = np.full(len(df), np.nan, dtype=float)
    ready = np.zeros(len(df), dtype=bool)

    for i in range(len(df)):
        c = closes[i]
        loss = losses[i]
        if i == 0 or math.isnan(stops[i - 1]) or math.isnan(loss):
            stops[i] = c
            if not math.isnan(loss):
                ready[i] = True
            continue

        ready[i] = True
        prev_stop = stops[i - 1]
        prev_c = closes[i - 1]
        if c > prev_stop and prev_c > prev_stop:
            stops[i] = max(prev_stop, c - loss)
        elif c < prev_stop and prev_c < prev_stop:
            stops[i] = min(prev_stop, c + loss)
        elif c > prev_stop:
            stops[i] = c - loss
        else:
            stops[i] = c + loss

    df["ut_atr"] = x_atr
    df["ut_stop"] = stops
    prev_c_s = df["close"].shift(1)
    prev_stop_s = df["ut_stop"].shift(1)
    both_ready = pd.Series(ready, index=df.index) & pd.Series(ready, index=df.index).shift(1, fill_value=False)

    df["buy_signal"] = both_ready & (prev_c_s <= prev_stop_s) & (df["close"] > df["ut_stop"])
    df["sell_signal"] = both_ready & (prev_c_s >= prev_stop_s) & (df["close"] < df["ut_stop"])
    return df


def _format_ts(ts: pd.Timestamp, is_intraday: bool) -> str:
    return ts.strftime("%Y-%m-%d %H:%M") if is_intraday else ts.strftime("%Y-%m-%d")


@dataclass
class TslPositionTracker:
    """Mutable position + stepped trailing stop state shared by backtest and paper trading."""

    side: int = 0  # 1 = Long, -1 = Short, 0 = Flat
    entry_price: float | None = None
    entry_time: str | None = None
    entry_fee: float = 0.0
    initial_sl: float | None = None
    active_sl: float | None = None
    active_target: float | None = None
    applied_steps: int = 0

    def reset(self) -> None:
        self.side = 0
        self.entry_price = None
        self.entry_time = None
        self.entry_fee = 0.0
        self.initial_sl = None
        self.active_sl = None
        self.active_target = None
        self.applied_steps = 0


def build_closed_trade_record(
    tracker: TslPositionTracker,
    symbol: str,
    company: str,
    exit_price: float,
    exit_time: str,
    exit_reason: str,
    config: UtBotTslConfig,
) -> dict[str, Any]:
    """Create a closed trade dict from the current tracker state."""
    assert tracker.entry_price is not None and tracker.entry_time is not None
    qty = float(config.qty)
    fee_rate = config.fee_pct / 100.0
    pts = (exit_price - tracker.entry_price) if tracker.side == 1 else (tracker.entry_price - exit_price)
    gross_pnl = pts * qty
    exit_fee = exit_price * qty * fee_rate
    total_fees = tracker.entry_fee + exit_fee
    net_pnl = gross_pnl - total_fees
    notional = tracker.entry_price * qty + tracker.entry_fee
    ret_pct = (net_pnl / notional * 100.0) if notional > 0 else 0.0

    return {
        "symbol": symbol,
        "company": company,
        "side": "LONG" if tracker.side == 1 else "SHORT",
        "status": "CLOSED",
        "entry_time": tracker.entry_time,
        "entry_price": round(tracker.entry_price, 2),
        "exit_time": exit_time,
        "exit_price": round(exit_price, 2),
        "exit_reason": exit_reason,
        "qty": config.qty,
        "points": round(pts, 2),
        "trailing_steps": tracker.applied_steps,
        "initial_sl": round(tracker.initial_sl, 2) if tracker.initial_sl is not None else None,
        "final_sl": round(tracker.active_sl, 2) if tracker.active_sl is not None else None,
        "target": round(tracker.active_target, 2) if tracker.active_target is not None else None,
        "gross_pnl": round(gross_pnl, 2),
        "fees": round(total_fees, 2),
        "net_pnl": round(net_pnl, 2),
        "return_pct": round(ret_pct, 2),
    }


def step_tsl_bar(
    tracker: TslPositionTracker,
    symbol: str,
    company: str,
    bar_time_str: str,
    open_p: float,
    high_p: float,
    low_p: float,
    close_p: float,
    buy_signal: bool,
    sell_signal: bool,
    config: UtBotTslConfig,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Execute one confirmed bar against SL/Target, UT Bot reversals, and stepped TSL."""
    closed_trades: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    qty = float(config.qty)
    fee_rate = config.fee_pct / 100.0

    # 1. Check active SL / Target placed on previous bar against current bar OHLC.
    if tracker.side == 1 and tracker.active_sl is not None and tracker.active_target is not None:
        if low_p <= tracker.active_sl:
            fill = open_p if open_p < tracker.active_sl else tracker.active_sl
            reason = f"Trailing SL (+{tracker.applied_steps})" if tracker.applied_steps > 0 else "Initial SL"
            trade = build_closed_trade_record(tracker, symbol, company, fill, bar_time_str, reason, config)
            closed_trades.append(trade)
            events.append({
                "time": bar_time_str,
                "symbol": symbol,
                "action": "EXIT_TSL" if tracker.applied_steps > 0 else "EXIT_SL",
                "side": "LONG",
                "price": round(fill, 2),
                "details": f"{reason} | Net P&L: {trade['net_pnl']:+.2f}",
            })
            tracker.reset()
        elif high_p >= tracker.active_target:
            fill = open_p if open_p > tracker.active_target else tracker.active_target
            trade = build_closed_trade_record(tracker, symbol, company, fill, bar_time_str, "Target Hit", config)
            closed_trades.append(trade)
            events.append({
                "time": bar_time_str,
                "symbol": symbol,
                "action": "EXIT_TARGET",
                "side": "LONG",
                "price": round(fill, 2),
                "details": f"Target Hit | Net P&L: {trade['net_pnl']:+.2f}",
            })
            tracker.reset()
    elif tracker.side == -1 and tracker.active_sl is not None and tracker.active_target is not None:
        if high_p >= tracker.active_sl:
            fill = open_p if open_p > tracker.active_sl else tracker.active_sl
            reason = f"Trailing SL (+{tracker.applied_steps})" if tracker.applied_steps > 0 else "Initial SL"
            trade = build_closed_trade_record(tracker, symbol, company, fill, bar_time_str, reason, config)
            closed_trades.append(trade)
            events.append({
                "time": bar_time_str,
                "symbol": symbol,
                "action": "EXIT_TSL" if tracker.applied_steps > 0 else "EXIT_SL",
                "side": "SHORT",
                "price": round(fill, 2),
                "details": f"{reason} | Net P&L: {trade['net_pnl']:+.2f}",
            })
            tracker.reset()
        elif low_p <= tracker.active_target:
            fill = open_p if open_p < tracker.active_target else tracker.active_target
            trade = build_closed_trade_record(tracker, symbol, company, fill, bar_time_str, "Target Hit", config)
            closed_trades.append(trade)
            events.append({
                "time": bar_time_str,
                "symbol": symbol,
                "action": "EXIT_TARGET",
                "side": "SHORT",
                "price": round(fill, 2),
                "details": f"Target Hit | Net P&L: {trade['net_pnl']:+.2f}",
            })
            tracker.reset()

    # 2. Check UT Bot reversal / entry signals at bar close.
    entered_this_bar = False
    if buy_signal and tracker.side <= 0:
        if tracker.side == -1:
            trade = build_closed_trade_record(
                tracker, symbol, company, close_p, bar_time_str, "UT Bot Reversal (Buy)", config
            )
            closed_trades.append(trade)
            events.append({
                "time": bar_time_str,
                "symbol": symbol,
                "action": "REVERSAL_EXIT",
                "side": "SHORT",
                "price": round(close_p, 2),
                "details": f"UT Bot Reversal (Buy) | Net P&L: {trade['net_pnl']:+.2f}",
            })
            tracker.reset()
        tracker.side = 1
        tracker.entry_price = close_p
        tracker.entry_time = bar_time_str
        tracker.entry_fee = close_p * qty * fee_rate
        tracker.initial_sl = close_p - config.initial_sl_pts
        tracker.active_sl = tracker.initial_sl
        tracker.active_target = close_p + config.target_pts
        tracker.applied_steps = 0
        entered_this_bar = True
        events.append({
            "time": bar_time_str,
            "symbol": symbol,
            "action": "BUY_OPEN",
            "side": "LONG",
            "price": round(close_p, 2),
            "details": f"Qty {config.qty} | SL {tracker.active_sl:.2f} | Target {tracker.active_target:.2f}",
        })
    elif sell_signal and tracker.side >= 0:
        if tracker.side == 1:
            trade = build_closed_trade_record(
                tracker, symbol, company, close_p, bar_time_str, "UT Bot Reversal (Sell)", config
            )
            closed_trades.append(trade)
            events.append({
                "time": bar_time_str,
                "symbol": symbol,
                "action": "REVERSAL_EXIT",
                "side": "LONG",
                "price": round(close_p, 2),
                "details": f"UT Bot Reversal (Sell) | Net P&L: {trade['net_pnl']:+.2f}",
            })
            tracker.reset()
        tracker.side = -1
        tracker.entry_price = close_p
        tracker.entry_time = bar_time_str
        tracker.entry_fee = close_p * qty * fee_rate
        tracker.initial_sl = close_p + config.initial_sl_pts
        tracker.active_sl = tracker.initial_sl
        tracker.active_target = close_p - config.target_pts
        tracker.applied_steps = 0
        entered_this_bar = True
        events.append({
            "time": bar_time_str,
            "symbol": symbol,
            "action": "SELL_OPEN",
            "side": "SHORT",
            "price": round(close_p, 2),
            "details": f"Qty {config.qty} | SL {tracker.active_sl:.2f} | Target {tracker.active_target:.2f}",
        })

    # 3. Stepped Trailing SL update for ongoing positions (applies from next bar onward).
    if config.trail_step_pts > 0 and not entered_this_bar and tracker.side == 1 and tracker.entry_price is not None:
        favorable_pts = max(0.0, high_p - tracker.entry_price)
        steps_earned = int(math.floor(favorable_pts / config.trail_step_pts))
        if steps_earned > tracker.applied_steps:
            tracker.applied_steps = steps_earned
            new_sl = (tracker.entry_price - config.initial_sl_pts) + (
                tracker.applied_steps * config.trail_shift_pts
            )
            tracker.active_sl = min(new_sl, close_p - config.tick_size)
            events.append({
                "time": bar_time_str,
                "symbol": symbol,
                "action": "TSL_SHIFT",
                "side": "LONG",
                "price": round(tracker.active_sl, 2),
                "details": f"Step +{tracker.applied_steps} | New SL {tracker.active_sl:.2f}",
            })
    elif config.trail_step_pts > 0 and not entered_this_bar and tracker.side == -1 and tracker.entry_price is not None:
        favorable_pts = max(0.0, tracker.entry_price - low_p)
        steps_earned = int(math.floor(favorable_pts / config.trail_step_pts))
        if steps_earned > tracker.applied_steps:
            tracker.applied_steps = steps_earned
            new_sl = (tracker.entry_price + config.initial_sl_pts) - (
                tracker.applied_steps * config.trail_shift_pts
            )
            tracker.active_sl = max(new_sl, close_p + config.tick_size)
            events.append({
                "time": bar_time_str,
                "symbol": symbol,
                "action": "TSL_SHIFT",
                "side": "SHORT",
                "price": round(tracker.active_sl, 2),
                "details": f"Step +{tracker.applied_steps} | New SL {tracker.active_sl:.2f}",
            })

    return closed_trades, events


def simulate_ut_bot_tsl_stock(
    prepared_df: pd.DataFrame,
    symbol: str,
    company: str,
    config: UtBotTslConfig,
    start_ts: pd.Timestamp | None,
    is_intraday: bool,
) -> dict[str, Any]:
    """Simulate Long/Short UT Bot reversals + stepped points trailing SL on one stock."""
    if prepared_df.empty:
        return {
            "symbol": symbol,
            "company": company,
            "trades": [],
            "equity_curve": [],
            "current_state": None,
            "summary": _empty_stock_summary(symbol, company, config),
        }

    qty = float(config.qty)
    tracker = TslPositionTracker()
    realized_pnl_total = 0.0
    trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    buy_signals_count = 0
    sell_signals_count = 0
    last_window_row = None

    for row in prepared_df.itertuples(index=False):
        if start_ts is not None:
            cmp_start = start_ts
            row_tz = getattr(row.timestamp, "tzinfo", None)
            if row_tz is not None and cmp_start.tzinfo is None:
                cmp_start = cmp_start.tz_localize(row_tz)
            elif row_tz is None and cmp_start.tzinfo is not None:
                cmp_start = cmp_start.tz_localize(None)
            in_window = row.timestamp >= cmp_start
        else:
            in_window = True
        if not in_window:
            continue

        last_window_row = row
        if row.buy_signal:
            buy_signals_count += 1
        if row.sell_signal:
            sell_signals_count += 1

        bar_str = _format_ts(row.timestamp, is_intraday)
        closed, _events = step_tsl_bar(
            tracker=tracker,
            symbol=symbol,
            company=company,
            bar_time_str=bar_str,
            open_p=float(row.open),
            high_p=float(row.high),
            low_p=float(row.low),
            close_p=float(row.close),
            buy_signal=bool(row.buy_signal),
            sell_signal=bool(row.sell_signal),
            config=config,
        )
        for tr in closed:
            realized_pnl_total += float(tr["net_pnl"])
            trades.append(tr)

        open_unrealized = 0.0
        if tracker.side != 0 and tracker.entry_price is not None:
            pts_open = (
                (float(row.close) - tracker.entry_price)
                if tracker.side == 1
                else (tracker.entry_price - float(row.close))
            )
            open_unrealized = pts_open * qty - tracker.entry_fee

        total_equity = config.initial_capital + realized_pnl_total + open_unrealized
        equity_curve.append({
            "date": bar_str,
            "total_equity": round(total_equity, 2),
            "net_pnl": round(total_equity - config.initial_capital, 2),
            "return_pct": round((total_equity / config.initial_capital - 1.0) * 100.0, 2)
            if config.initial_capital > 0
            else 0.0,
            "open_positions": 1 if tracker.side != 0 else 0,
        })

    # Mark open position at final bar.
    unrealized_pnl = 0.0
    if tracker.side != 0 and tracker.entry_price is not None and tracker.entry_time is not None and last_window_row is not None:
        mark = float(last_window_row.close)
        pts = (mark - tracker.entry_price) if tracker.side == 1 else (tracker.entry_price - mark)
        gross_pnl = pts * qty
        net_pnl = gross_pnl - tracker.entry_fee
        notional = tracker.entry_price * qty + tracker.entry_fee
        ret_pct = (net_pnl / notional * 100.0) if notional > 0 else 0.0
        unrealized_pnl = net_pnl
        trades.append({
            "symbol": symbol,
            "company": company,
            "side": "LONG" if tracker.side == 1 else "SHORT",
            "status": "OPEN (MTM)",
            "entry_time": tracker.entry_time,
            "entry_price": round(tracker.entry_price, 2),
            "exit_time": _format_ts(last_window_row.timestamp, is_intraday),
            "exit_price": round(mark, 2),
            "exit_reason": "Open at end of window",
            "qty": config.qty,
            "points": round(pts, 2),
            "trailing_steps": tracker.applied_steps,
            "initial_sl": round(tracker.initial_sl, 2) if tracker.initial_sl is not None else None,
            "final_sl": round(tracker.active_sl, 2) if tracker.active_sl is not None else None,
            "target": round(tracker.active_target, 2) if tracker.active_target is not None else None,
            "gross_pnl": round(gross_pnl, 2),
            "fees": round(tracker.entry_fee, 2),
            "net_pnl": round(net_pnl, 2),
            "return_pct": round(ret_pct, 2),
        })

    closed_trades = [t for t in trades if t["status"] == "CLOSED"]
    wins = [t for t in closed_trades if t["net_pnl"] > 0]
    losses = [t for t in closed_trades if t["net_pnl"] <= 0]
    net_wins = sum(t["net_pnl"] for t in wins)
    net_losses = abs(sum(t["net_pnl"] for t in losses))
    pf = (net_wins / net_losses) if net_losses > 0 else (float("inf") if net_wins > 0 else 0.0)

    final_equity = equity_curve[-1]["total_equity"] if equity_curve else config.initial_capital
    overall_pnl = final_equity - config.initial_capital
    eq_series = [pt["total_equity"] for pt in equity_curve]

    current_state = None
    if last_window_row is not None:
        latest_sig = "BUY" if last_window_row.buy_signal else ("SELL" if last_window_row.sell_signal else "HOLD")
        current_state = {
            "symbol": symbol,
            "company": company,
            "last_time": _format_ts(last_window_row.timestamp, is_intraday),
            "last_close": round(float(last_window_row.close), 2),
            "ut_stop": round(float(last_window_row.ut_stop), 2),
            "latest_signal": latest_sig,
            "position": "LONG" if tracker.side == 1 else ("SHORT" if tracker.side == -1 else "FLAT"),
            "entry_price": round(tracker.entry_price, 2) if tracker.entry_price is not None else None,
            "active_sl": round(tracker.active_sl, 2) if tracker.active_sl is not None else None,
            "active_target": round(tracker.active_target, 2) if tracker.active_target is not None else None,
            "trailing_steps": tracker.applied_steps if tracker.side != 0 else 0,
            "unrealized_pnl": round(unrealized_pnl, 2),
        }

    summary = {
        "symbol": symbol,
        "company": company,
        "bars_evaluated": len(equity_curve),
        "buy_signals": buy_signals_count,
        "sell_signals": sell_signals_count,
        "total_trades": len(trades),
        "closed_trades": len(closed_trades),
        "open_trades": len(trades) - len(closed_trades),
        "long_trades": sum(1 for t in trades if t["side"] == "LONG"),
        "short_trades": sum(1 for t in trades if t["side"] == "SHORT"),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": round((len(wins) / len(closed_trades) * 100.0), 2) if closed_trades else 0.0,
        "profit_factor": round(pf, 2) if math.isfinite(pf) else "INF",
        "total_points": round(sum(t["points"] for t in trades), 2),
        "initial_capital": round(config.initial_capital, 2),
        "final_equity": round(final_equity, 2),
        "overall_net_pnl": round(overall_pnl, 2),
        "overall_return_pct": round((overall_pnl / config.initial_capital * 100.0), 2)
        if config.initial_capital > 0
        else 0.0,
        "realized_pnl": round(realized_pnl_total, 2),
        "unrealized_pnl": round(unrealized_pnl, 2),
        "total_fees": round(sum(t["fees"] for t in trades), 2),
        "max_drawdown_pct": round(_max_drawdown_pct(eq_series), 2),
        "max_drawdown_amount": round(_max_drawdown_amt(eq_series), 2),
        **asdict(config),
    }

    return {
        "symbol": symbol,
        "company": company,
        "trades": trades,
        "equity_curve": equity_curve,
        "current_state": current_state,
        "summary": summary,
    }


def _empty_stock_summary(symbol: str, company: str, config: UtBotTslConfig) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "company": company,
        "bars_evaluated": 0,
        "buy_signals": 0,
        "sell_signals": 0,
        "total_trades": 0,
        "closed_trades": 0,
        "open_trades": 0,
        "long_trades": 0,
        "short_trades": 0,
        "winning_trades": 0,
        "losing_trades": 0,
        "win_rate_pct": 0.0,
        "profit_factor": 0.0,
        "total_points": 0.0,
        "initial_capital": round(config.initial_capital, 2),
        "final_equity": round(config.initial_capital, 2),
        "overall_net_pnl": 0.0,
        "overall_return_pct": 0.0,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "total_fees": 0.0,
        "max_drawdown_pct": 0.0,
        "max_drawdown_amount": 0.0,
        **asdict(config),
    }


def evaluate_ut_bot_tsl_portfolio(
    stock_candles: dict[str, tuple[str, list[list[Any]]]],
    config: UtBotTslConfig,
    start_ts: pd.Timestamp | None,
    is_intraday: bool,
) -> dict[str, Any]:
    """Run UT Bot + Stepped TSL across 1 or more symbols and aggregate overall P&L."""
    per_stock_summaries: list[dict[str, Any]] = []
    current_states: list[dict[str, Any]] = []
    all_trades: list[dict[str, Any]] = []
    pnl_curves_by_sym: dict[str, pd.Series] = {}

    for symbol in sorted(stock_candles.keys()):
        company, raw_candles = stock_candles[symbol]
        norm_df = normalize_candles_series(raw_candles)
        prep_df = prepare_ut_bot_tsl_indicators(norm_df, config)
        res = simulate_ut_bot_tsl_stock(prep_df, symbol, company, config, start_ts, is_intraday)
        per_stock_summaries.append(res["summary"])
        if res["current_state"] is not None:
            current_states.append(res["current_state"])
        all_trades.extend(res["trades"])
        if res["equity_curve"]:
            s = pd.Series(
                [pt["net_pnl"] for pt in res["equity_curve"]],
                index=[pt["date"] for pt in res["equity_curve"]],
                dtype=float,
            )
            pnl_curves_by_sym[symbol] = s

    # Combine per-stock P&L curves on unified timeline.
    equity_curve: list[dict[str, Any]] = []
    if pnl_curves_by_sym:
        combined_df = pd.DataFrame(pnl_curves_by_sym).sort_index().ffill().fillna(0.0)
        total_pnl_series = combined_df.sum(axis=1)
        for dt_str, net_pnl_val in total_pnl_series.items():
            total_eq = config.initial_capital + float(net_pnl_val)
            equity_curve.append({
                "date": str(dt_str),
                "total_equity": round(total_eq, 2),
                "net_pnl": round(float(net_pnl_val), 2),
                "return_pct": round((float(net_pnl_val) / config.initial_capital * 100.0), 2)
                if config.initial_capital > 0
                else 0.0,
                "open_positions": sum(
                    1 for cs in current_states if cs["position"] != "FLAT"
                ),
            })

    closed_trades = [t for t in all_trades if t["status"] == "CLOSED"]
    wins = [t for t in closed_trades if t["net_pnl"] > 0]
    losses = [t for t in closed_trades if t["net_pnl"] <= 0]
    net_wins = sum(t["net_pnl"] for t in wins)
    net_losses = abs(sum(t["net_pnl"] for t in losses))
    pf = (net_wins / net_losses) if net_losses > 0 else (float("inf") if net_wins > 0 else 0.0)

    realized_pnl = sum(s["realized_pnl"] for s in per_stock_summaries)
    unrealized_pnl = sum(s["unrealized_pnl"] for s in per_stock_summaries)
    overall_pnl = realized_pnl + unrealized_pnl
    final_equity = config.initial_capital + overall_pnl
    eq_series = [pt["total_equity"] for pt in equity_curve]

    summary = {
        "stocks_evaluated": len(per_stock_summaries),
        "bars_evaluated": sum(s["bars_evaluated"] for s in per_stock_summaries),
        "buy_signals": sum(s["buy_signals"] for s in per_stock_summaries),
        "sell_signals": sum(s["sell_signals"] for s in per_stock_summaries),
        "total_trades": len(all_trades),
        "closed_trades": len(closed_trades),
        "open_trades": len(all_trades) - len(closed_trades),
        "long_trades": sum(1 for t in all_trades if t["side"] == "LONG"),
        "short_trades": sum(1 for t in all_trades if t["side"] == "SHORT"),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": round((len(wins) / len(closed_trades) * 100.0), 2) if closed_trades else 0.0,
        "profit_factor": round(pf, 2) if math.isfinite(pf) else "INF",
        "total_points": round(sum(t["points"] for t in all_trades), 2),
        "initial_capital": round(config.initial_capital, 2),
        "final_equity": round(final_equity, 2),
        "overall_net_pnl": round(overall_pnl, 2),
        "overall_return_pct": round((overall_pnl / config.initial_capital * 100.0), 2)
        if config.initial_capital > 0
        else 0.0,
        "realized_pnl": round(realized_pnl, 2),
        "unrealized_pnl": round(unrealized_pnl, 2),
        "total_fees": round(sum(t["fees"] for t in all_trades), 2),
        "max_drawdown_pct": round(_max_drawdown_pct(eq_series), 2),
        "max_drawdown_amount": round(_max_drawdown_amt(eq_series), 2),
        **asdict(config),
    }

    per_stock_summaries.sort(key=lambda r: r["overall_net_pnl"], reverse=True)
    all_trades.sort(key=lambda t: (t["entry_time"], t["symbol"]), reverse=True)

    return {
        "summary": summary,
        "current_states": current_states,
        "trades": all_trades,
        "stocks": per_stock_summaries,
        "equity_curve": equity_curve,
    }
