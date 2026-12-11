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

    fee_rate = config.fee_pct / 100.0
    qty = float(config.qty)

    side = 0  # 1 = Long, -1 = Short, 0 = Flat
    entry_price: float | None = None
    entry_ts: pd.Timestamp | None = None
    entry_fee = 0.0
    active_sl: float | None = None
    initial_sl: float | None = None
    active_target: float | None = None
    applied_steps = 0

    realized_pnl_total = 0.0
    trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    buy_signals_count = 0
    sell_signals_count = 0
    last_window_row = None

    def close_position(exit_price: float, exit_ts: pd.Timestamp, exit_reason: str) -> None:
        nonlocal side, entry_price, entry_ts, entry_fee, active_sl, initial_sl, active_target, applied_steps
        nonlocal realized_pnl_total

        assert entry_price is not None and entry_ts is not None
        pts = (exit_price - entry_price) if side == 1 else (entry_price - exit_price)
        gross_pnl = pts * qty
        exit_fee = exit_price * qty * fee_rate
        total_fees = entry_fee + exit_fee
        net_pnl = gross_pnl - total_fees
        notional = entry_price * qty + entry_fee
        ret_pct = (net_pnl / notional * 100.0) if notional > 0 else 0.0

        realized_pnl_total += net_pnl
        trades.append({
            "symbol": symbol,
            "company": company,
            "side": "LONG" if side == 1 else "SHORT",
            "status": "CLOSED",
            "entry_time": _format_ts(entry_ts, is_intraday),
            "entry_price": round(entry_price, 2),
            "exit_time": _format_ts(exit_ts, is_intraday),
            "exit_price": round(exit_price, 2),
            "exit_reason": exit_reason,
            "qty": config.qty,
            "points": round(pts, 2),
            "trailing_steps": applied_steps,
            "initial_sl": round(initial_sl, 2) if initial_sl is not None else None,
            "final_sl": round(active_sl, 2) if active_sl is not None else None,
            "target": round(active_target, 2) if active_target is not None else None,
            "gross_pnl": round(gross_pnl, 2),
            "fees": round(total_fees, 2),
            "net_pnl": round(net_pnl, 2),
            "return_pct": round(ret_pct, 2),
        })

        side = 0
        entry_price = None
        entry_ts = None
        entry_fee = 0.0
        active_sl = None
        initial_sl = None
        active_target = None
        applied_steps = 0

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

        # 1. Check active SL / Target placed on previous bar against current bar OHLC.
        if side == 1 and active_sl is not None and active_target is not None:
            if row.low <= active_sl:
                fill = float(row.open) if row.open < active_sl else float(active_sl)
                reason = f"Trailing SL (+{applied_steps})" if applied_steps > 0 else "Initial SL"
                close_position(fill, row.timestamp, reason)
            elif row.high >= active_target:
                fill = float(row.open) if row.open > active_target else float(active_target)
                close_position(fill, row.timestamp, "Target Hit")
        elif side == -1 and active_sl is not None and active_target is not None:
            if row.high >= active_sl:
                fill = float(row.open) if row.open > active_sl else float(active_sl)
                reason = f"Trailing SL (+{applied_steps})" if applied_steps > 0 else "Initial SL"
                close_position(fill, row.timestamp, reason)
            elif row.low <= active_target:
                fill = float(row.open) if row.open < active_target else float(active_target)
                close_position(fill, row.timestamp, "Target Hit")

        # 2. Check UT Bot reversal / entry signals at bar close.
        entered_this_bar = False
        if row.buy_signal and side <= 0:
            if side == -1:
                close_position(float(row.close), row.timestamp, "UT Bot Reversal (Buy)")
            side = 1
            entry_price = float(row.close)
            entry_ts = row.timestamp
            entry_fee = entry_price * qty * fee_rate
            initial_sl = entry_price - config.initial_sl_pts
            active_sl = initial_sl
            active_target = entry_price + config.target_pts
            applied_steps = 0
            entered_this_bar = True
        elif row.sell_signal and side >= 0:
            if side == 1:
                close_position(float(row.close), row.timestamp, "UT Bot Reversal (Sell)")
            side = -1
            entry_price = float(row.close)
            entry_ts = row.timestamp
            entry_fee = entry_price * qty * fee_rate
            initial_sl = entry_price + config.initial_sl_pts
            active_sl = initial_sl
            active_target = entry_price - config.target_pts
            applied_steps = 0
            entered_this_bar = True

        # 3. Stepped Trailing SL update for ongoing positions (applies from next bar onward).
        if not entered_this_bar and side == 1 and entry_price is not None:
            favorable_pts = max(0.0, float(row.high) - entry_price)
            steps_earned = int(math.floor(favorable_pts / config.trail_step_pts))
            if steps_earned > applied_steps:
                applied_steps = steps_earned
                new_sl = (entry_price - config.initial_sl_pts) + (applied_steps * config.trail_shift_pts)
                active_sl = min(new_sl, float(row.close) - config.tick_size)
        elif not entered_this_bar and side == -1 and entry_price is not None:
            favorable_pts = max(0.0, entry_price - float(row.low))
            steps_earned = int(math.floor(favorable_pts / config.trail_step_pts))
            if steps_earned > applied_steps:
                applied_steps = steps_earned
                new_sl = (entry_price + config.initial_sl_pts) - (applied_steps * config.trail_shift_pts)
                active_sl = max(new_sl, float(row.close) + config.tick_size)

        open_unrealized = 0.0
        if side != 0 and entry_price is not None:
            pts_open = (float(row.close) - entry_price) if side == 1 else (entry_price - float(row.close))
            open_unrealized = pts_open * qty - entry_fee

        total_equity = config.initial_capital + realized_pnl_total + open_unrealized
        equity_curve.append({
            "date": _format_ts(row.timestamp, is_intraday),
            "total_equity": round(total_equity, 2),
            "net_pnl": round(total_equity - config.initial_capital, 2),
            "return_pct": round((total_equity / config.initial_capital - 1.0) * 100.0, 2)
            if config.initial_capital > 0
            else 0.0,
            "open_positions": 1 if side != 0 else 0,
        })

    # Mark open position at final bar.
    unrealized_pnl = 0.0
    if side != 0 and entry_price is not None and entry_ts is not None and last_window_row is not None:
        mark = float(last_window_row.close)
        pts = (mark - entry_price) if side == 1 else (entry_price - mark)
        gross_pnl = pts * qty
        net_pnl = gross_pnl - entry_fee
        notional = entry_price * qty + entry_fee
        ret_pct = (net_pnl / notional * 100.0) if notional > 0 else 0.0
        unrealized_pnl = net_pnl
        trades.append({
            "symbol": symbol,
            "company": company,
            "side": "LONG" if side == 1 else "SHORT",
            "status": "OPEN (MTM)",
            "entry_time": _format_ts(entry_ts, is_intraday),
            "entry_price": round(entry_price, 2),
            "exit_time": _format_ts(last_window_row.timestamp, is_intraday),
            "exit_price": round(mark, 2),
            "exit_reason": "Open at end of window",
            "qty": config.qty,
            "points": round(pts, 2),
            "trailing_steps": applied_steps,
            "initial_sl": round(initial_sl, 2) if initial_sl is not None else None,
            "final_sl": round(active_sl, 2) if active_sl is not None else None,
            "target": round(active_target, 2) if active_target is not None else None,
            "gross_pnl": round(gross_pnl, 2),
            "fees": round(entry_fee, 2),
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
            "position": "LONG" if side == 1 else ("SHORT" if side == -1 else "FLAT"),
            "entry_price": round(entry_price, 2) if entry_price is not None else None,
            "active_sl": round(active_sl, 2) if active_sl is not None else None,
            "active_target": round(active_target, 2) if active_target is not None else None,
            "trailing_steps": applied_steps if side != 0 else 0,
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
