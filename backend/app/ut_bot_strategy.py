"""Python port of the 'Magic SwingEdge Pro + UT Bot + 200 HMA' Pine Script v5 indicator."""

import math
from typing import Any

import numpy as np
import pandas as pd


def compute_rma(series: pd.Series, length: int) -> pd.Series:
    """Wilder's moving average matching TradingView's ta.rma / ta.atr."""
    return series.ewm(alpha=1.0 / length, min_periods=length, adjust=False).mean()


def compute_atr(df: pd.DataFrame, length: int) -> pd.Series:
    """True Range smoothed with Wilder's RMA, matching TradingView's ta.atr."""
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return compute_rma(tr, length)


def compute_wma(series: pd.Series, length: int) -> pd.Series:
    """Linearly weighted moving average matching TradingView's ta.wma."""
    if length <= 1:
        return series.astype(float)
    weights = np.arange(1, length + 1, dtype=float)
    weight_sum = weights.sum()
    return series.rolling(length).apply(lambda values: float(np.dot(values, weights) / weight_sum), raw=True)


def compute_hma(series: pd.Series, length: int) -> pd.Series:
    """Hull Moving Average matching TradingView's ta.hma."""
    half_len = max(1, length // 2)
    sqrt_len = max(1, round(math.sqrt(length)))
    wma_half = compute_wma(series, half_len)
    wma_full = compute_wma(series, length)
    return compute_wma(2.0 * wma_half - wma_full, sqrt_len)


def compute_heikin_ashi_close(df: pd.DataFrame) -> pd.Series:
    """Compute Heikin Ashi close prices matching TradingView's ticker.heikinashi."""
    return (df["open"] + df["high"] + df["low"] + df["close"]) / 4.0


def evaluate_ut_bot_strategy(
    candles: list[list[Any]],
    ticker: str,
    company: str,
    key_value: float = 5.0,
    atr_period: int = 21,
    use_heikin: bool = False,
    hma_length: int = 200,
    fast_ema_len: int = 10,
    slow_ema_len: int = 20,
    lookback_bars: int = 20,
) -> dict[str, Any] | None:
    """Evaluate UT Bot, 200 HMA, and SwingEdge EMAs on OHLC candles."""
    if not candles:
        return None

    frame = pd.DataFrame(candles, columns=["datetime", "open", "high", "low", "close", "volume", "oi"])
    frame["timestamp"] = pd.to_datetime(frame["datetime"])
    frame = frame.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
    if len(frame) < max(atr_period + 2, 30):
        return None

    for col in ("open", "high", "low", "close", "volume"):
        frame[col] = frame[col].astype(float)

    x_atr = compute_atr(frame, atr_period)
    n_loss = key_value * x_atr
    ut_src = compute_heikin_ashi_close(frame) if use_heikin else frame["close"]

    stops = np.full(len(frame), np.nan, dtype=float)
    src_vals = ut_src.to_numpy(dtype=float)
    loss_vals = n_loss.to_numpy(dtype=float)

    for i in range(len(frame)):
        loss = loss_vals[i]
        src = src_vals[i]
        if math.isnan(loss) or math.isnan(src):
            continue
        prev_stop = 0.0 if i == 0 or math.isnan(stops[i - 1]) else stops[i - 1]
        prev_src = src if i == 0 else src_vals[i - 1]

        if src > prev_stop and prev_src > prev_stop:
            stops[i] = max(prev_stop, src - loss)
        elif src < prev_stop and prev_src < prev_stop:
            stops[i] = min(prev_stop, src + loss)
        elif src > prev_stop:
            stops[i] = src - loss
        else:
            stops[i] = src + loss

    frame["ut_src"] = ut_src
    frame["trailing_stop"] = stops

    prev_src_series = frame["ut_src"].shift(1)
    prev_stop_series = frame["trailing_stop"].shift(1)
    ut_buy = (prev_src_series <= prev_stop_series) & (frame["ut_src"] > frame["trailing_stop"])
    ut_sell = (prev_src_series >= prev_stop_series) & (frame["ut_src"] < frame["trailing_stop"])

    frame["ut_signal"] = None
    frame.loc[ut_buy, "ut_signal"] = "BUY"
    frame.loc[ut_sell, "ut_signal"] = "SELL"

    # 200 HMA (gracefully null until enough candles exist)
    if len(frame) >= hma_length + max(1, round(math.sqrt(hma_length))):
        frame["hma_200"] = compute_hma(frame["close"], hma_length)
    else:
        frame["hma_200"] = np.nan

    frame["hma_bull"] = frame["hma_200"] > frame["hma_200"].shift(1)
    frame["hma_bear"] = frame["hma_200"] < frame["hma_200"].shift(1)
    frame["hma_bull_flip"] = frame["hma_bull"] & (~frame["hma_bull"].shift(1, fill_value=False))
    frame["hma_bear_flip"] = frame["hma_bear"] & (~frame["hma_bear"].shift(1, fill_value=False))

    # Magic SwingEdge Pro fast/slow EMAs (p1=10, p2=20)
    frame["fast_ema"] = frame["close"].ewm(span=fast_ema_len, adjust=False).mean()
    frame["slow_ema"] = frame["close"].ewm(span=slow_ema_len, adjust=False).mean()

    last_idx = len(frame) - 1
    latest = frame.iloc[last_idx]
    if pd.isna(latest["trailing_stop"]):
        return None

    window_start = max(0, len(frame) - lookback_bars)
    recent_ut = frame.iloc[window_start:][frame.iloc[window_start:]["ut_signal"].notna()]

    latest_signal = "NONE"
    signal_time = None
    bars_ago = None
    if not recent_ut.empty:
        sig_row = recent_ut.iloc[-1]
        latest_signal = str(sig_row["ut_signal"])
        signal_time = sig_row["timestamp"].isoformat()
        bars_ago = int(last_idx - recent_ut.index[-1])

    hma_val = None if pd.isna(latest["hma_200"]) else round(float(latest["hma_200"]), 2)
    if pd.isna(latest["hma_200"]):
        hma_trend = "Unavailable"
    elif bool(latest["hma_bull"]):
        hma_trend = "Bullish"
    elif bool(latest["hma_bear"]):
        hma_trend = "Bearish"
    else:
        hma_trend = "Flat"

    hma_flip = None
    if bool(latest["hma_bull_flip"]):
        hma_flip = "Bullish Flip"
    elif bool(latest["hma_bear_flip"]):
        hma_flip = "Bearish Flip"

    ut_position = "Long" if float(latest["ut_src"]) > float(latest["trailing_stop"]) else "Short"
    confluence = (
        (latest_signal == "BUY" and hma_trend == "Bullish")
        or (latest_signal == "SELL" and hma_trend == "Bearish")
    )

    return {
        "ticker": ticker,
        "company": company,
        "signal": latest_signal,
        "bars_ago": bars_ago,
        "signal_time": signal_time,
        "last_candle_time": latest["timestamp"].isoformat(),
        "close": round(float(latest["close"]), 2),
        "trailing_stop": round(float(latest["trailing_stop"]), 2),
        "ut_position": ut_position,
        "hma_200": hma_val,
        "hma_trend": hma_trend,
        "hma_flip": hma_flip,
        "fast_ema": round(float(latest["fast_ema"]), 2),
        "slow_ema": round(float(latest["slow_ema"]), 2),
        "ema_trend": "Bullish" if float(latest["fast_ema"]) > float(latest["slow_ema"]) else "Bearish",
        "confluence": confluence,
        "candle_count": len(frame),
    }
