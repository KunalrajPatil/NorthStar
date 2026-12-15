"""Python port and portfolio backtester for 'Long-Term Sleeping Stock Breakout + Retest'."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from io import StringIO
import math
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests

UPSTOX_HISTORICAL_URL = "https://api.upstox.com/v3/historical-candle"


class UpstoxAuthError(RuntimeError):
    """Raised when Upstox rejects an access token with 401/403."""


VALID_STRATEGY_MODES = ("sleeping_stock", "ut_bot", "sleeping_ut_bot")


@dataclass(frozen=True)
class StrategyConfig:
    """Parameters matching the Pine Script strategy inputs and execution settings."""

    strategy_mode: str = "sleeping_stock"
    rsi_length: int = 14
    rsi_min: float = 65.0
    rsi_max: float = 70.0
    fast_length: int = 50
    slow_length: int = 200
    resistance_years: int = 3
    golden_cross_bars: int = 60
    min_2y_return: float = -40.0
    max_2y_return: float = 50.0
    min_5y_return: float = -50.0
    max_5y_return: float = 100.0
    volume_multiple: float = 1.5
    retest_tolerance: float = 2.0
    retest_window: int = 20
    atr_length: int = 14
    atr_multiplier: float = 2.0
    ut_key_value: float = 1.0
    ut_atr_period: int = 10
    ut_use_heikin: bool = False
    initial_capital: float = 100000.0
    position_pct: float = 10.0
    fee_pct: float = 0.0  # One-way transaction cost (%) applied on buy and sell.


@dataclass
class _SetupState:
    breakout_level: float | None = None
    breakout_bar: int | None = None
    breakout_date: date | None = None
    retest_touched: bool = False
    retest_low: float | None = None

    def reset(self) -> None:
        self.breakout_level = None
        self.breakout_bar = None
        self.breakout_date = None
        self.retest_touched = False
        self.retest_low = None


@dataclass
class _PositionState:
    symbol: str
    company: str
    entry_bar: int
    entry_date: date
    entry_price: float
    shares: float
    allocated_capital: float
    entry_fee: float
    trade_stop: float
    breakout_date: date | None
    breakout_level: float | None
    retest_low: float | None


def compute_tv_rma(series: pd.Series, length: int) -> pd.Series:
    """Wilder's RMA seeded by the first `length` valid values' SMA, matching TradingView ta.rma."""
    values = series.to_numpy(dtype=float)
    out = np.full(len(values), np.nan, dtype=float)
    if length <= 0 or len(values) < length:
        return pd.Series(out, index=series.index)

    valid_idx = np.flatnonzero(~np.isnan(values))
    if len(valid_idx) < length:
        return pd.Series(out, index=series.index)

    # Pine initializes ta.rma with the SMA of the first `length` valid bars.
    first_window = valid_idx[:length]
    seed_pos = first_window[-1]
    prev = float(np.mean(values[first_window]))
    out[seed_pos] = prev

    alpha = 1.0 / length
    for i in range(seed_pos + 1, len(values)):
        val = values[i]
        if math.isnan(val):
            out[i] = prev
        else:
            prev = alpha * val + (1.0 - alpha) * prev
            out[i] = prev

    return pd.Series(out, index=series.index)


def compute_tv_rsi(close: pd.Series, length: int = 14) -> pd.Series:
    """Relative Strength Index matching TradingView's ta.rsi."""
    delta = close.diff()
    gains = delta.clip(lower=0.0)
    losses = (-delta).clip(lower=0.0)
    avg_up = compute_tv_rma(gains, length)
    avg_down = compute_tv_rma(losses, length)

    rsi = np.full(len(close), np.nan, dtype=float)
    up_vals = avg_up.to_numpy(dtype=float)
    down_vals = avg_down.to_numpy(dtype=float)
    for i in range(len(close)):
        u = up_vals[i]
        d = down_vals[i]
        if math.isnan(u) or math.isnan(d):
            continue
        if d == 0.0:
            rsi[i] = 100.0
        elif u == 0.0:
            rsi[i] = 0.0
        else:
            rs = u / d
            rsi[i] = 100.0 - (100.0 / (1.0 + rs))
    return pd.Series(rsi, index=close.index)


def compute_tv_atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """Average True Range matching TradingView's ta.atr(length)."""
    prev_close = df["close"].shift(1).fillna(df["close"])
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return compute_tv_rma(tr, length)


def normalize_candles_df(candles: list[list[Any]] | pd.DataFrame) -> pd.DataFrame:
    """Convert raw Upstox candle arrays or a DataFrame into a sorted daily OHLCV DataFrame."""
    if isinstance(candles, pd.DataFrame):
        frame = candles.copy()
        rename_map = {
            "DateTime": "datetime",
            "Date": "date",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
        frame = frame.rename(columns=rename_map)
    else:
        if not candles:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
        frame = pd.DataFrame(candles, columns=["datetime", "open", "high", "low", "close", "volume", "oi"])

    if "date" not in frame.columns:
        frame["date"] = pd.to_datetime(frame["datetime"]).dt.date
    else:
        frame["date"] = pd.to_datetime(frame["date"]).dt.date

    for col in ("open", "high", "low", "close", "volume"):
        frame[col] = frame[col].astype(float)

    frame = (
        frame[["date", "open", "high", "low", "close", "volume"]]
        .sort_values("date")
        .drop_duplicates("date")
        .reset_index(drop=True)
    )
    return frame


def prepare_indicators(frame: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    """Compute all Pine Script indicators, filters, and breakout signals on daily OHLCV data."""
    df = frame.copy()
    df["rsi"] = compute_tv_rsi(df["close"], config.rsi_length)
    df["dma50"] = df["close"].rolling(config.fast_length).mean()
    df["dma200"] = df["close"].rolling(config.slow_length).mean()
    df["atr"] = compute_tv_atr(df, config.atr_length)

    prev_dma50 = df["dma50"].shift(1)
    prev_dma200 = df["dma200"].shift(1)
    golden_cross = (prev_dma50 <= prev_dma200) & (df["dma50"] > df["dma200"])

    bars_since_cross = np.full(len(df), np.nan, dtype=float)
    last_cross_idx: int | None = None
    gc_vals = golden_cross.fillna(False).to_numpy(dtype=bool)
    for i, crossed in enumerate(gc_vals):
        if crossed:
            last_cross_idx = i
        if last_cross_idx is not None:
            bars_since_cross[i] = float(i - last_cross_idx)

    df["golden_cross"] = gc_vals
    df["bars_since_cross"] = bars_since_cross
    df["recent_cross"] = df["bars_since_cross"] <= config.golden_cross_bars
    df["trend_ok"] = (df["dma50"] > df["dma200"]) & df["recent_cross"].fillna(False)
    df["momentum_ok"] = (df["rsi"] >= config.rsi_min) & (df["rsi"] <= config.rsi_max)
    df["price_above_50"] = df["close"] > df["dma50"]

    close_2y = df["close"].shift(504)
    close_5y = df["close"].shift(1260)
    df["return_2y"] = np.where(close_2y.notna() & (close_2y > 0), (df["close"] / close_2y - 1.0) * 100.0, np.nan)
    df["return_5y"] = np.where(close_5y.notna() & (close_5y > 0), (df["close"] / close_5y - 1.0) * 100.0, np.nan)

    df["sleeping_stock"] = (
        df["return_2y"].notna()
        & df["return_5y"].notna()
        & (df["return_2y"] >= config.min_2y_return)
        & (df["return_2y"] <= config.max_2y_return)
        & (df["return_5y"] >= config.min_5y_return)
        & (df["return_5y"] <= config.max_5y_return)
    )

    lookback_bars = config.resistance_years * 252
    df["resistance"] = df["high"].shift(20).rolling(lookback_bars).max()
    df["avg_volume"] = df["volume"].rolling(20).mean()
    df["volume_ok"] = df["volume"] > (df["avg_volume"] * config.volume_multiple)

    df["breakout"] = (
        df["sleeping_stock"].fillna(False)
        & df["trend_ok"].fillna(False)
        & df["momentum_ok"].fillna(False)
        & df["price_above_50"].fillna(False)
        & (df["close"] > df["resistance"]).fillna(False)
        & df["volume_ok"].fillna(False)
    )

    # ───── UT Bot Alerts (Pine v4: a = ut_key_value, c = ut_atr_period, h = ut_use_heikin) ─────
    ut_atr = compute_tv_atr(df, config.ut_atr_period)
    n_loss = config.ut_key_value * ut_atr
    ut_src = (
        (df["open"] + df["high"] + df["low"] + df["close"]) / 4.0
        if config.ut_use_heikin
        else df["close"]
    )
    src_vals = ut_src.to_numpy(dtype=float)
    loss_vals = n_loss.to_numpy(dtype=float)
    ut_stops = np.zeros(len(df), dtype=float)
    ut_ready = np.zeros(len(df), dtype=bool)

    for i in range(len(df)):
        loss = loss_vals[i]
        src = src_vals[i]
        if math.isnan(loss) or math.isnan(src):
            ut_stops[i] = 0.0 if i == 0 else ut_stops[i - 1]
            continue
        ut_ready[i] = True
        prev_stop = 0.0 if i == 0 else ut_stops[i - 1]
        prev_src = src if i == 0 else src_vals[i - 1]

        if src > prev_stop and prev_src > prev_stop:
            ut_stops[i] = max(prev_stop, src - loss)
        elif src < prev_stop and prev_src < prev_stop:
            ut_stops[i] = min(prev_stop, src + loss)
        elif src > prev_stop:
            ut_stops[i] = src - loss
        else:
            ut_stops[i] = src + loss

    df["ut_src"] = ut_src
    df["ut_stop"] = ut_stops
    prev_src_s = df["ut_src"].shift(1)
    prev_stop_s = df["ut_stop"].shift(1)
    both_ready = pd.Series(ut_ready, index=df.index) & pd.Series(ut_ready, index=df.index).shift(1, fill_value=False)

    # ema(src, 1) == src, so crossover(ema, stop) & src > stop simplifies cleanly.
    df["ut_buy"] = both_ready & (prev_src_s <= prev_stop_s) & (df["ut_src"] > df["ut_stop"])
    df["ut_sell"] = both_ready & (prev_src_s >= prev_stop_s) & (df["ut_src"] < df["ut_stop"])
    return df


def _step_exit_check(
    pos: _PositionState,
    row: Any,
    fee_rate: float,
    strategy_mode: str = "sleeping_stock",
) -> dict[str, Any] | None:
    """Evaluate exit rules on a bar after entry according to active strategy mode."""
    exit_price: float | None = None
    exit_reason: str | None = None

    if strategy_mode in ("ut_bot", "sleeping_ut_bot"):
        if bool(row.ut_sell):
            exit_price = float(row.close)
            exit_reason = "UT Bot Sell"
    else:
        if row.low <= pos.trade_stop:
            # Handle overnight gap down below stop conservatively at open price.
            exit_price = float(row.open) if row.open < pos.trade_stop else float(pos.trade_stop)
            exit_reason = "ATR Stop"
        elif not math.isnan(row.dma50) and row.close < row.dma50:
            exit_price = float(row.close)
            exit_reason = "Close below 50 DMA"

    if exit_price is None or exit_reason is None:
        return None

    gross_proceeds = pos.shares * exit_price
    exit_fee = gross_proceeds * fee_rate
    gross_pnl = (exit_price - pos.entry_price) * pos.shares
    total_fees = pos.entry_fee + exit_fee
    net_pnl = gross_pnl - total_fees
    cost_basis = pos.allocated_capital + pos.entry_fee
    return_pct = (net_pnl / cost_basis * 100.0) if cost_basis > 0 else 0.0

    return {
        "symbol": pos.symbol,
        "company": pos.company,
        "status": "CLOSED",
        "breakout_date": pos.breakout_date.isoformat() if pos.breakout_date else "",
        "entry_date": pos.entry_date.isoformat(),
        "entry_price": round(pos.entry_price, 2),
        "exit_date": row.date.isoformat(),
        "exit_price": round(exit_price, 2),
        "exit_reason": exit_reason,
        "shares": round(pos.shares, 4),
        "allocated_capital": round(pos.allocated_capital, 2),
        "gross_pnl": round(gross_pnl, 2),
        "fees": round(total_fees, 2),
        "net_pnl": round(net_pnl, 2),
        "return_pct": round(return_pct, 2),
        "holding_days": (row.date - pos.entry_date).days,
        "initial_stop": round(pos.trade_stop, 2),
        "breakout_level": round(pos.breakout_level, 2) if pos.breakout_level is not None else None,
        "retest_low": round(pos.retest_low, 2) if pos.retest_low is not None else None,
        "_gross_proceeds": gross_proceeds,
        "_exit_fee": exit_fee,
    }


def _mark_open_position(pos: _PositionState, last_row: Any) -> dict[str, Any]:
    """Create a mark-to-market trade row for a position still open on the final bar."""
    mark_price = float(last_row.close)
    gross_pnl = (mark_price - pos.entry_price) * pos.shares
    # Only entry fee has been incurred; omit hypothetical exit fee so MTM matches equity curve.
    total_fees = pos.entry_fee
    net_pnl = gross_pnl - total_fees
    cost_basis = pos.allocated_capital + pos.entry_fee
    return_pct = (net_pnl / cost_basis * 100.0) if cost_basis > 0 else 0.0
    return {
        "symbol": pos.symbol,
        "company": pos.company,
        "status": "OPEN (MTM)",
        "breakout_date": pos.breakout_date.isoformat() if pos.breakout_date else "",
        "entry_date": pos.entry_date.isoformat(),
        "entry_price": round(pos.entry_price, 2),
        "exit_date": last_row.date.isoformat(),
        "exit_price": round(mark_price, 2),
        "exit_reason": "Open at end of backtest",
        "shares": round(pos.shares, 4),
        "allocated_capital": round(pos.allocated_capital, 2),
        "gross_pnl": round(gross_pnl, 2),
        "fees": round(total_fees, 2),
        "net_pnl": round(net_pnl, 2),
        "return_pct": round(return_pct, 2),
        "holding_days": (last_row.date - pos.entry_date).days,
        "initial_stop": round(pos.trade_stop, 2),
        "breakout_level": round(pos.breakout_level, 2) if pos.breakout_level is not None else None,
        "retest_low": round(pos.retest_low, 2) if pos.retest_low is not None else None,
    }


def _update_setup_and_check_entry(
    setup: _SetupState,
    row: Any,
    bar_index: int,
    config: StrategyConfig,
    allow_entry: bool,
) -> tuple[bool, bool, bool]:
    """Update Pine breakout/retest state when flat; return (breakout_hit, retest_touch, retest_entry)."""
    breakout_hit = bool(row.breakout)
    retest_touch = False

    if breakout_hit:
        setup.breakout_level = float(row.resistance)
        setup.breakout_bar = bar_index
        setup.breakout_date = row.date
        setup.retest_touched = False
        setup.retest_low = None

    if setup.breakout_bar is not None and (bar_index - setup.breakout_bar) > config.retest_window:
        setup.reset()

    if setup.breakout_level is not None and setup.breakout_bar is not None and bar_index > setup.breakout_bar:
        threshold = setup.breakout_level * (1.0 + config.retest_tolerance / 100.0)
        if row.low <= threshold:
            setup.retest_touched = True
            retest_touch = True
            setup.retest_low = float(row.low) if setup.retest_low is None else min(setup.retest_low, float(row.low))

    retest_entry = bool(
        allow_entry
        and setup.breakout_level is not None
        and setup.retest_touched
        and row.close > setup.breakout_level
        and not math.isnan(row.dma50)
        and row.close > row.dma50
        and row.momentum_ok
        and not math.isnan(row.atr)
    )
    return breakout_hit, retest_touch, retest_entry


def _evaluate_entry(
    setup: _SetupState,
    row: Any,
    bar_index: int,
    config: StrategyConfig,
    allow_entry: bool,
) -> tuple[bool, bool, bool]:
    """Evaluate entry signal for the active strategy_mode when flat."""
    if config.strategy_mode == "ut_bot":
        return False, False, bool(allow_entry and row.ut_buy)

    if config.strategy_mode == "sleeping_ut_bot":
        qualified = bool(row.sleeping_stock and row.trend_ok and row.price_above_50)
        return False, False, bool(allow_entry and qualified and row.ut_buy)

    return _update_setup_and_check_entry(setup, row, bar_index, config, allow_entry)


def _build_position(
    symbol: str,
    company: str,
    bar_index: int,
    row: Any,
    shares: float,
    invested: float,
    entry_fee: float,
    setup: _SetupState,
    config: StrategyConfig,
) -> _PositionState:
    """Create an open position state with initial stop matching the active strategy."""
    if config.strategy_mode in ("ut_bot", "sleeping_ut_bot"):
        trade_stop = float(row.ut_stop)
        breakout_date = None
        breakout_level = None
        retest_low_val = None
    else:
        retest_low = setup.retest_low if setup.retest_low is not None else float(row.low)
        trade_stop = min(retest_low, float(row.close) - float(row.atr) * config.atr_multiplier)
        breakout_date = setup.breakout_date
        breakout_level = setup.breakout_level
        retest_low_val = setup.retest_low
        setup.reset()

    return _PositionState(
        symbol=symbol,
        company=company,
        entry_bar=bar_index,
        entry_date=row.date,
        entry_price=float(row.close),
        shares=shares,
        allocated_capital=invested,
        entry_fee=entry_fee,
        trade_stop=trade_stop,
        breakout_date=breakout_date,
        breakout_level=breakout_level,
        retest_low=retest_low_val,
    )


def simulate_single_stock(
    prepared_df: pd.DataFrame,
    symbol: str,
    company: str,
    config: StrategyConfig,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    """Backtest one stock independently with `config.initial_capital` over `[start_date, end_date]`."""
    fee_rate = config.fee_pct / 100.0
    cash = float(config.initial_capital)
    setup = _SetupState()
    pos: _PositionState | None = None
    trades: list[dict[str, Any]] = []
    equity_values: list[float] = []

    funnel = {
        "bars_evaluated": 0,
        "sleeping_bars": 0,
        "trend_ok_bars": 0,
        "momentum_ok_bars": 0,
        "resistance_break_bars": 0,
        "volume_ok_bars": 0,
        "breakout_signals": 0,
        "retest_touches": 0,
        "retest_entries": 0,
        "ut_buy_signals": 0,
        "ut_sell_signals": 0,
    }

    last_in_window_row = None

    for bar_index, row in enumerate(prepared_df.itertuples(index=False)):
        in_window = start_date <= row.date <= end_date
        if row.date > end_date:
            break

        if in_window:
            last_in_window_row = row
            funnel["bars_evaluated"] += 1
            if row.sleeping_stock:
                funnel["sleeping_bars"] += 1
            if row.trend_ok:
                funnel["trend_ok_bars"] += 1
            if row.momentum_ok:
                funnel["momentum_ok_bars"] += 1
            if not math.isnan(row.resistance) and row.close > row.resistance:
                funnel["resistance_break_bars"] += 1
            if row.volume_ok:
                funnel["volume_ok_bars"] += 1
            if row.ut_buy:
                funnel["ut_buy_signals"] += 1
            if row.ut_sell:
                funnel["ut_sell_signals"] += 1

        if pos is not None:
            closed = _step_exit_check(pos, row, fee_rate, config.strategy_mode)
            if closed is not None:
                cash += closed.pop("_gross_proceeds") - closed.pop("_exit_fee")
                trades.append(closed)
                pos = None
        else:
            breakout_hit, retest_touch, should_enter = _evaluate_entry(
                setup, row, bar_index, config, allow_entry=in_window
            )
            if in_window:
                if breakout_hit:
                    funnel["breakout_signals"] += 1
                if retest_touch:
                    funnel["retest_touches"] += 1

            if should_enter:
                equity_now = cash
                alloc = min(cash, equity_now * (config.position_pct / 100.0))
                if alloc > 0 and row.close > 0:
                    entry_fee = alloc * fee_rate
                    invested = alloc - entry_fee
                    shares = invested / float(row.close)
                    cash -= alloc
                    pos = _build_position(
                        symbol, company, bar_index, row, shares, invested, entry_fee, setup, config
                    )
                    funnel["retest_entries"] += 1

        if in_window:
            mark_value = (pos.shares * float(row.close)) if pos is not None else 0.0
            equity_values.append(cash + mark_value)

    if pos is not None and last_in_window_row is not None:
        trades.append(_mark_open_position(pos, last_in_window_row))

    final_equity = equity_values[-1] if equity_values else config.initial_capital
    net_pnl = final_equity - config.initial_capital
    max_dd_pct = _max_drawdown_pct(equity_values)
    closed_trades = [t for t in trades if t["status"] == "CLOSED"]
    wins = [t for t in closed_trades if t["net_pnl"] > 0]

    return {
        "symbol": symbol,
        "company": company,
        "trades": trades,
        "funnel": funnel,
        "summary": {
            "symbol": symbol,
            "company": company,
            "bars_evaluated": funnel["bars_evaluated"],
            "breakout_signals": funnel["breakout_signals"],
            "retest_entries": funnel["retest_entries"],
            "closed_trades": len(closed_trades),
            "open_trades": len(trades) - len(closed_trades),
            "win_rate_pct": round((len(wins) / len(closed_trades) * 100.0), 2) if closed_trades else 0.0,
            "initial_capital": round(config.initial_capital, 2),
            "final_equity": round(final_equity, 2),
            "net_pnl": round(net_pnl, 2),
            "return_pct": round((net_pnl / config.initial_capital * 100.0), 2) if config.initial_capital > 0 else 0.0,
            "max_drawdown_pct": round(max_dd_pct, 2),
        },
    }


def simulate_portfolio(
    stock_data: dict[str, tuple[str, pd.DataFrame]],
    config: StrategyConfig,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    """Run a chronological shared-capital portfolio backtest across all stocks."""
    fee_rate = config.fee_pct / 100.0
    cash = float(config.initial_capital)

    # Index rows by date for O(1) lookup on each trading day.
    rows_by_stock_date: dict[str, dict[date, tuple[int, Any]]] = {}
    all_dates_set: set[date] = set()
    for symbol, (_company, df) in stock_data.items():
        date_map: dict[date, tuple[int, Any]] = {}
        for idx, row in enumerate(df.itertuples(index=False)):
            if row.date <= end_date:
                date_map[row.date] = (idx, row)
                all_dates_set.add(row.date)
        rows_by_stock_date[symbol] = date_map

    sorted_dates = sorted(all_dates_set)
    setups: dict[str, _SetupState] = {sym: _SetupState() for sym in stock_data}
    positions: dict[str, _PositionState] = {}
    last_known_price: dict[str, float] = {}
    last_known_row: dict[str, Any] = {}

    trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    skipped_no_cash = 0

    for current_date in sorted_dates:
        in_window = start_date <= current_date <= end_date

        # Phase 1: Evaluate exits first on this trading day to free cash before new entries.
        exited_today: set[str] = set()
        for symbol in sorted(list(positions.keys())):
            item = rows_by_stock_date[symbol].get(current_date)
            if item is None:
                continue
            _idx, row = item
            last_known_price[symbol] = float(row.close)
            last_known_row[symbol] = row
            pos = positions[symbol]
            closed = _step_exit_check(pos, row, fee_rate, config.strategy_mode)
            if closed is not None:
                cash += closed.pop("_gross_proceeds") - closed.pop("_exit_fee")
                trades.append(closed)
                del positions[symbol]
                exited_today.add(symbol)

        # Phase 2: Update setups for flat stocks and collect valid entries.
        pending_entries: list[tuple[str, int, Any]] = []
        for symbol in sorted(stock_data.keys()):
            item = rows_by_stock_date[symbol].get(current_date)
            if item is None:
                continue
            idx, row = item
            last_known_price[symbol] = float(row.close)
            last_known_row[symbol] = row
            if symbol in positions or symbol in exited_today:
                continue
            _b, _rt, should_enter = _evaluate_entry(
                setups[symbol], row, idx, config, allow_entry=in_window
            )
            if should_enter:
                pending_entries.append((symbol, idx, row))

        # Phase 3: Execute entries using `position_pct` of current portfolio equity.
        if pending_entries and in_window:
            open_value = sum(pos.shares * last_known_price.get(sym, pos.entry_price) for sym, pos in positions.items())
            portfolio_equity = cash + open_value
            target_alloc = portfolio_equity * (config.position_pct / 100.0)

            for symbol, idx, row in pending_entries:
                if cash < 1.0 or target_alloc <= 0.0:
                    skipped_no_cash += 1
                    continue
                alloc = min(cash, target_alloc)
                if alloc <= 0.0 or row.close <= 0.0:
                    skipped_no_cash += 1
                    continue

                entry_fee = alloc * fee_rate
                invested = alloc - entry_fee
                shares = invested / float(row.close)
                cash -= alloc

                setup = setups[symbol]
                company = stock_data[symbol][0]
                positions[symbol] = _build_position(
                    symbol, company, idx, row, shares, invested, entry_fee, setup, config
                )

        if in_window:
            open_value = sum(pos.shares * last_known_price.get(sym, pos.entry_price) for sym, pos in positions.items())
            total_equity = cash + open_value
            equity_curve.append({
                "date": current_date.isoformat(),
                "cash": round(cash, 2),
                "open_positions_value": round(open_value, 2),
                "total_equity": round(total_equity, 2),
                "open_positions": len(positions),
                "net_pnl": round(total_equity - config.initial_capital, 2),
                "return_pct": round((total_equity / config.initial_capital - 1.0) * 100.0, 2)
                if config.initial_capital > 0
                else 0.0,
            })

    # Mark any positions still open at end_date to market.
    open_mtm_trades: list[dict[str, Any]] = []
    for symbol, pos in sorted(positions.items()):
        row = last_known_row.get(symbol)
        if row is not None:
            open_mtm_trades.append(_mark_open_position(pos, row))

    all_trades = trades + open_mtm_trades
    closed_trades = [t for t in all_trades if t["status"] == "CLOSED"]
    wins = [t for t in closed_trades if t["net_pnl"] > 0]
    losses = [t for t in closed_trades if t["net_pnl"] <= 0]

    gross_profit = sum(t["gross_pnl"] for t in closed_trades if t["gross_pnl"] > 0)
    gross_loss = abs(sum(t["gross_pnl"] for t in closed_trades if t["gross_pnl"] < 0))
    net_profit_wins = sum(t["net_pnl"] for t in wins)
    net_loss_losses = abs(sum(t["net_pnl"] for t in losses))

    realized_pnl = sum(t["net_pnl"] for t in closed_trades)
    unrealized_pnl = sum(t["net_pnl"] for t in open_mtm_trades)
    total_fees = sum(t["fees"] for t in all_trades)

    final_equity = equity_curve[-1]["total_equity"] if equity_curve else config.initial_capital
    overall_net_pnl = final_equity - config.initial_capital
    overall_return_pct = (overall_net_pnl / config.initial_capital * 100.0) if config.initial_capital > 0 else 0.0

    days_span = max((end_date - start_date).days, 1)
    years_span = days_span / 365.25
    cagr_pct = (
        ((final_equity / config.initial_capital) ** (1.0 / years_span) - 1.0) * 100.0
        if config.initial_capital > 0 and final_equity > 0
        else 0.0
    )

    eq_series = [row["total_equity"] for row in equity_curve]
    max_dd_pct = _max_drawdown_pct(eq_series)
    max_dd_amt = _max_drawdown_amt(eq_series)

    profit_factor = (net_profit_wins / net_loss_losses) if net_loss_losses > 0 else (float("inf") if net_profit_wins > 0 else 0.0)
    win_rate = (len(wins) / len(closed_trades) * 100.0) if closed_trades else 0.0
    avg_trade_pnl = (sum(t["net_pnl"] for t in closed_trades) / len(closed_trades)) if closed_trades else 0.0
    avg_hold_days = (sum(t["holding_days"] for t in closed_trades) / len(closed_trades)) if closed_trades else 0.0

    summary = {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "stocks_evaluated": len(stock_data),
        "initial_capital": round(config.initial_capital, 2),
        "final_equity": round(final_equity, 2),
        "overall_net_pnl": round(overall_net_pnl, 2),
        "overall_return_pct": round(overall_return_pct, 2),
        "cagr_pct": round(cagr_pct, 2),
        "realized_pnl": round(realized_pnl, 2),
        "unrealized_pnl": round(unrealized_pnl, 2),
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "total_fees": round(total_fees, 2),
        "total_trades": len(all_trades),
        "closed_trades": len(closed_trades),
        "open_trades": len(open_mtm_trades),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": round(win_rate, 2),
        "profit_factor": round(profit_factor, 2) if math.isfinite(profit_factor) else "INF",
        "avg_closed_trade_pnl": round(avg_trade_pnl, 2),
        "avg_holding_days": round(avg_hold_days, 1),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "max_drawdown_amount": round(max_dd_amt, 2),
        "skipped_no_cash": skipped_no_cash,
        **asdict(config),
    }

    return {
        "summary": summary,
        "trades": all_trades,
        "equity_curve": equity_curve,
    }


def _max_drawdown_pct(equity_values: list[float]) -> float:
    if not equity_values:
        return 0.0
    peak = equity_values[0]
    max_dd = 0.0
    for val in equity_values:
        if val > peak:
            peak = val
        if peak > 0:
            dd = (peak - val) / peak * 100.0
            if dd > max_dd:
                max_dd = dd
    return max_dd


def _max_drawdown_amt(equity_values: list[float]) -> float:
    if not equity_values:
        return 0.0
    peak = equity_values[0]
    max_dd = 0.0
    for val in equity_values:
        if val > peak:
            peak = val
        dd = peak - val
        if dd > max_dd:
            max_dd = dd
    return max_dd


def fetch_daily_history_chunked(
    session: requests.Session,
    instrument_key: str,
    from_date: date,
    to_date: date,
) -> pd.DataFrame:
    """Fetch daily OHLCV candles from Upstox V3, chunking if span > 3600 days."""
    encoded_key = quote(instrument_key, safe="")
    all_candles: list[list[Any]] = []
    chunk_end = to_date
    max_chunk_days = 3600

    while chunk_end >= from_date:
        chunk_start = max(from_date, chunk_end - timedelta(days=max_chunk_days))
        url = (
            f"{UPSTOX_HISTORICAL_URL}/{encoded_key}/days/1/"
            f"{chunk_end.isoformat()}/{chunk_start.isoformat()}"
        )
        response = session.get(url, timeout=30)
        if response.status_code in (401, 403):
            raise UpstoxAuthError("Upstox session expired. Please log in again.")
        if response.ok:
            candles = response.json().get("data", {}).get("candles", [])
            if candles:
                all_candles.extend(candles)
        chunk_end = chunk_start - timedelta(days=1)

    return normalize_candles_df(all_candles)


_SAFE_SYMBOL_RE = re.compile(r"^[A-Z0-9._&-]{1,32}$")


def _safe_cache_path(cache_dir: Path, symbol: str) -> Path:
    """Resolve symbol cache path safely inside `cache_dir`, blocking path traversal."""
    clean = symbol.strip().upper()
    if not _SAFE_SYMBOL_RE.fullmatch(clean) or ".." in clean:
        raise ValueError(f"Invalid ticker symbol for cache access: {symbol!r}")
    base = cache_dir.resolve()
    target = (base / f"{clean}.csv").resolve()
    if target.parent != base:
        raise ValueError(f"Unsafe cache path for symbol: {symbol!r}")
    return target


def all_stocks_cached(
    symbols: list[str],
    cache_dir: Path,
    from_date: date,
    to_date: date,
    storage: Any = None,
) -> bool:
    """Return True when every symbol has a local CSV or DB cache covering [from_date, to_date]."""
    db_dates = storage.get_daily_cache_dates(symbols) if storage is not None else {}
    min_req = from_date + timedelta(days=15)
    max_req = to_date - timedelta(days=5)

    for sym in symbols:
        db_span = db_dates.get(sym.strip().upper())
        if db_span is not None:
            try:
                d_min = date.fromisoformat(db_span[0])
                d_max = date.fromisoformat(db_span[1])
                if d_min <= min_req and d_max >= max_req:
                    continue
            except ValueError:
                pass
        try:
            cache_path = _safe_cache_path(cache_dir, sym)
        except ValueError:
            return False
        if not cache_path.exists():
            return False
        try:
            cached = pd.read_csv(cache_path)
            if cached.empty:
                return False
            dates = pd.to_datetime(cached["date"]).dt.date
            if dates.min() > min_req or dates.max() < max_req:
                return False
        except (OSError, ValueError, KeyError):
            return False
    return True


def load_or_fetch_stock_candles(
    session: requests.Session | None,
    symbol: str,
    instrument_key: str,
    cache_dir: Path,
    from_date: date,
    to_date: date,
    refresh_cache: bool,
    storage: Any = None,
) -> tuple[str, pd.DataFrame]:
    """Load cached daily candles (DB or CSV) when covering [from_date, to_date], else fetch from Upstox."""
    cache_path = _safe_cache_path(cache_dir, symbol)
    min_req = from_date + timedelta(days=15)
    max_req = to_date - timedelta(days=5)

    if not refresh_cache and storage is not None:
        db_entry = storage.get_daily_cache(symbol)
        if db_entry is not None:
            try:
                d_min = date.fromisoformat(db_entry[0])
                d_max = date.fromisoformat(db_entry[1])
                if d_min <= min_req and d_max >= max_req:
                    cached = normalize_candles_df(pd.read_csv(StringIO(db_entry[2])))
                    if not cached.empty:
                        return symbol, cached
            except (ValueError, KeyError):
                pass

    if not refresh_cache and cache_path.exists():
        try:
            cached = normalize_candles_df(pd.read_csv(cache_path))
            if not cached.empty:
                min_d = cached["date"].iloc[0]
                max_d = cached["date"].iloc[-1]
                if min_d <= min_req and max_d >= max_req:
                    if storage is not None:
                        storage.set_daily_cache(symbol, min_d.isoformat(), max_d.isoformat(), cached.to_csv(index=False))
                    return symbol, cached
        except (OSError, ValueError, KeyError):
            pass

    if session is None:
        return symbol, pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])

    df = fetch_daily_history_chunked(session, instrument_key, from_date, to_date)
    if not df.empty:
        csv_text = df.to_csv(index=False)
        if storage is not None:
            storage.set_daily_cache(symbol, df["date"].iloc[0].isoformat(), df["date"].iloc[-1].isoformat(), csv_text)
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(".tmp")
        tmp_path.write_text(csv_text, encoding="utf-8")
        tmp_path.replace(cache_path)
    return symbol, df


def compute_warmup_start(
    start_date: date,
    resistance_years: int,
    strategy_mode: str = "sleeping_stock",
    ut_atr_period: int = 10,
) -> date:
    """Compute earliest daily candle date needed for the selected strategy's indicator warmup."""
    if strategy_mode == "ut_bot":
        warmup_calendar_days = max(90, ut_atr_period * 4 + 30)
        return start_date - timedelta(days=warmup_calendar_days)
    warmup_bars = max(1260, resistance_years * 252 + 20)
    warmup_calendar_days = int(warmup_bars * 1.55) + 60
    return start_date - timedelta(days=warmup_calendar_days)


def run_sleeping_backtest_pipeline(
    mapped: list[tuple[str, str, str]],
    access_token: str | None,
    cache_dir: Path,
    config: StrategyConfig,
    start_date: date,
    end_date: date,
    refresh_cache: bool = False,
    progress_callback: Any = None,
    storage: Any = None,
) -> dict[str, Any]:
    """Fetch/load candles for mapped instruments and run single-stock + portfolio backtests."""
    history_from_date = compute_warmup_start(
        start_date, config.resistance_years, config.strategy_mode, config.ut_atr_period
    )

    session: requests.Session | None = None
    if access_token:
        session = requests.Session()
        session.headers.update({"Accept": "application/json", "Authorization": f"Bearer {access_token}"})

    raw_frames: dict[str, tuple[str, pd.DataFrame]] = {}
    company_map = {sym: comp for sym, comp, _ in mapped}

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(
                load_or_fetch_stock_candles,
                session,
                sym,
                key,
                cache_dir,
                history_from_date,
                end_date,
                refresh_cache,
                storage,
            ): sym
            for sym, _comp, key in mapped
        }
        done_count = 0
        for future in as_completed(futures):
            sym, df = future.result()
            done_count += 1
            if not df.empty:
                raw_frames[sym] = (company_map[sym], df)
            if progress_callback is not None:
                progress_callback(done_count, len(mapped))

    prepared_frames: dict[str, tuple[str, pd.DataFrame]] = {}
    single_stock_rows: list[dict[str, Any]] = []
    aggregate_funnel = {
        "bars_evaluated": 0,
        "sleeping_bars": 0,
        "trend_ok_bars": 0,
        "momentum_ok_bars": 0,
        "resistance_break_bars": 0,
        "volume_ok_bars": 0,
        "breakout_signals": 0,
        "retest_touches": 0,
        "retest_entries": 0,
        "ut_buy_signals": 0,
        "ut_sell_signals": 0,
    }
    insufficient_history: list[str] = []

    for sym in sorted(raw_frames.keys()):
        comp, raw_df = raw_frames[sym]
        prep_df = prepare_indicators(raw_df, config)
        prepared_frames[sym] = (comp, prep_df)
        res = simulate_single_stock(prep_df, sym, comp, config, start_date, end_date)
        single_stock_rows.append(res["summary"])
        for k, v in res["funnel"].items():
            aggregate_funnel[k] += v
        if (
            config.strategy_mode != "ut_bot"
            and res["funnel"]["bars_evaluated"] > 0
            and prep_df["return_5y"].notna().sum() == 0
        ):
            insufficient_history.append(sym)

    portfolio = simulate_portfolio(prepared_frames, config, start_date, end_date)
    trades = portfolio["trades"]

    # Attach portfolio trade counts and net P&L per symbol onto single-stock rows.
    port_counts: dict[str, int] = {}
    port_pnl: dict[str, float] = {}
    for t in trades:
        sym = t["symbol"]
        port_counts[sym] = port_counts.get(sym, 0) + 1
        port_pnl[sym] = port_pnl.get(sym, 0.0) + float(t["net_pnl"])

    for row in single_stock_rows:
        sym = row["symbol"]
        row["portfolio_trades"] = port_counts.get(sym, 0)
        row["portfolio_net_pnl"] = round(port_pnl.get(sym, 0.0), 2)

    single_stock_rows.sort(
        key=lambda r: (r["portfolio_net_pnl"], r["net_pnl"], r["breakout_signals"]),
        reverse=True,
    )

    summary = portfolio["summary"]
    summary["insufficient_history_count"] = len(insufficient_history)

    return {
        "summary": summary,
        "funnel": aggregate_funnel,
        "trades": trades,
        "stocks": single_stock_rows,
        "equity_curve": portfolio["equity_curve"],
        "insufficient_history_symbols": insufficient_history,
        "history_from_date": history_from_date.isoformat(),
    }
