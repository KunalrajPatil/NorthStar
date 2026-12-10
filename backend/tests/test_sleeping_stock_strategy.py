"""Unit tests for the Pine Script Sleeping Stock Breakout + Retest Python port."""

from datetime import date, timedelta
from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.sleeping_stock_strategy import (  # noqa: E402
    StrategyConfig,
    compute_tv_rma,
    compute_tv_rsi,
    prepare_indicators,
    simulate_portfolio,
    simulate_single_stock,
)


def make_daily_dates(count: int, start: date = date(2018, 1, 1)) -> list[date]:
    dates: list[date] = []
    cur = start
    while len(dates) < count:
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)
    return dates


def build_realistic_breakout_df(n: int = 1850) -> tuple[list[date], pd.DataFrame, int]:
    """Construct a synthetic daily OHLCV series that triggers Golden Cross -> Breakout cleanly."""
    dates = make_daily_dates(n)
    close = np.full(n, 100.0)
    high = np.full(n, 102.0)
    low = np.full(n, 98.0)
    open_p = np.full(n, 100.0)
    volume = np.full(n, 1000.0)

    # Historical multi-year resistance at 112.
    high[900:1200] = 112.0

    # Dip below 200 DMA so 50 DMA crosses underneath, then recovers within 60 bars of breakout.
    close[1330:1515] = 85.0
    high[1330:1515] = 87.0
    low[1330:1515] = 83.0
    open_p[1330:1515] = 85.0

    # Recover with realistic up/down oscillation so Golden Cross occurs ~30 bars before breakout
    # and RSI sits right in the default 65-70 zone.
    for i in range(1515, 1570):
        step = i - 1515
        base = 85.0 + step * 0.45
        wiggle = 1.2 if step % 3 != 0 else -0.9
        c = base + wiggle
        close[i] = c
        open_p[i] = c - 0.3
        high[i] = c + 1.0
        low[i] = c - 1.0

    breakout_idx = 1570
    df = pd.DataFrame({
        "date": dates,
        "open": open_p,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    })
    return dates, df, breakout_idx


class SleepingStockStrategyTests(unittest.TestCase):
    def test_tv_rma_and_rsi_wilder_seed(self) -> None:
        s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
        rma = compute_tv_rma(s, 3)
        self.assertTrue(np.isnan(rma.iloc[0]))
        self.assertTrue(np.isnan(rma.iloc[1]))
        self.assertAlmostEqual(rma.iloc[2], 2.0)  # SMA(1,2,3) = 2.0
        self.assertAlmostEqual(rma.iloc[3], (4.0 + 2.0 * 2.0) / 3.0)

        inc = pd.Series([float(i) for i in range(1, 25)])
        rsi = compute_tv_rsi(inc, 14)
        self.assertAlmostEqual(rsi.iloc[-1], 100.0)

    def test_breakout_retest_and_exits_match_pine_rules(self) -> None:
        dates, df, b_idx = build_realistic_breakout_df()
        config = StrategyConfig(rsi_min=55.0, rsi_max=80.0, fee_pct=0.1)

        # Breakout bar at b_idx: close > 112 resistance with 3x volume.
        df.loc[b_idx, ["open", "high", "low", "close", "volume"]] = [110.5, 114.5, 110.0, 113.5, 3000.0]
        # Stay above retest tolerance (112 * 1.02 = 114.24) for 2 bars, then retest at b_idx + 3.
        df.loc[b_idx + 1:b_idx + 2, ["open", "high", "low", "close"]] = [114.6, 116.0, 114.4, 115.2]
        df.loc[b_idx + 3, ["open", "high", "low", "close"]] = [114.5, 115.5, 112.4, 114.8]
        # Hold above 50 DMA briefly, then drop below 50 DMA to trigger exit.
        for i in range(b_idx + 4, b_idx + 12):
            df.loc[i, ["open", "high", "low", "close"]] = [115.0, 120.0, 114.5, 119.0]
        df.loc[b_idx + 12:, ["open", "high", "low", "close"]] = [95.0, 96.0, 90.0, 92.0]

        prep = prepare_indicators(df, config)
        self.assertTrue(bool(prep.loc[b_idx, "breakout"]))

        start_d = dates[1346]  # 504 trading bars before end (~2 years)
        end_d = dates[-1]
        single = simulate_single_stock(prep, "TEST", "Test Co", config, start_d, end_d)
        self.assertEqual(len(single["trades"]), 1)
        trade = single["trades"][0]
        self.assertEqual(trade["breakout_date"], dates[b_idx].isoformat())
        self.assertEqual(trade["entry_date"], dates[b_idx + 3].isoformat())
        self.assertEqual(trade["status"], "CLOSED")
        self.assertIn(trade["exit_reason"], ("ATR Stop", "Close below 50 DMA"))

        port = simulate_portfolio({"TEST": ("Test Co", prep)}, config, start_d, end_d)
        self.assertEqual(port["summary"]["total_trades"], 1)
        self.assertAlmostEqual(
            port["summary"]["overall_net_pnl"],
            port["summary"]["final_equity"] - port["summary"]["initial_capital"],
            places=2,
        )
        self.assertAlmostEqual(port["summary"]["overall_net_pnl"], trade["net_pnl"], places=2)

    def test_retest_window_expiry_blocks_late_entry(self) -> None:
        dates, df, b_idx = build_realistic_breakout_df()
        config = StrategyConfig(rsi_min=55.0, rsi_max=80.0, retest_window=5)

        df.loc[b_idx, ["open", "high", "low", "close", "volume"]] = [110.5, 114.5, 110.0, 113.5, 3000.0]
        # Keep low strictly above 112 * 1.02 = 114.24 for > 5 bars, then dip after expiry.
        df.loc[b_idx + 1:b_idx + 8, ["open", "high", "low", "close"]] = [114.8, 116.5, 114.5, 115.5]
        df.loc[b_idx + 9, ["open", "high", "low", "close"]] = [115.0, 116.0, 112.5, 115.0]

        prep = prepare_indicators(df, config)
        res = simulate_single_stock(prep, "EXP", "Expired Co", config, dates[1346], dates[-1])
        self.assertGreaterEqual(res["funnel"]["breakout_signals"], 1)
        self.assertEqual(len(res["trades"]), 0)

    def test_open_position_at_end_reports_unrealized_and_overall_pnl(self) -> None:
        dates, df, b_idx = build_realistic_breakout_df()
        config = StrategyConfig(rsi_min=55.0, rsi_max=80.0, fee_pct=0.1)

        df.loc[b_idx, ["open", "high", "low", "close", "volume"]] = [110.5, 114.5, 110.0, 113.5, 3000.0]
        df.loc[b_idx + 1, ["open", "high", "low", "close"]] = [114.6, 116.0, 114.4, 115.2]
        df.loc[b_idx + 2, ["open", "high", "low", "close"]] = [114.5, 115.5, 112.4, 114.8]
        # Stay steadily above 50 DMA until the end of the dataset so trade stays OPEN.
        for i in range(b_idx + 3, len(df)):
            val = 115.0 + (i - b_idx - 3) * 0.1
            df.loc[i, ["open", "high", "low", "close"]] = [val - 0.2, val + 0.5, val - 0.5, val]

        prep = prepare_indicators(df, config)
        port = simulate_portfolio({"OPEN1": ("Open Co", prep)}, config, dates[1346], dates[-1])
        s = port["summary"]
        self.assertEqual(s["open_trades"], 1)
        self.assertEqual(s["closed_trades"], 0)
        self.assertGreater(s["unrealized_pnl"], 0.0)
        self.assertAlmostEqual(s["overall_net_pnl"], s["unrealized_pnl"], places=2)
        self.assertAlmostEqual(s["overall_net_pnl"], s["final_equity"] - s["initial_capital"], places=2)

    def test_ut_bot_mode_executes_buy_and_sell_signals(self) -> None:
        dates = make_daily_dates(120)
        close = np.full(120, 100.0)
        # Create a clear downtrend then sharp uptrend then drop so UT Bot flips BUY -> SELL.
        for i in range(20, 45):
            close[i] = 100.0 - (i - 20) * 1.0
        for i in range(45, 75):
            close[i] = 75.0 + (i - 45) * 1.5
        for i in range(75, 120):
            close[i] = 120.0 - (i - 75) * 1.5

        df = pd.DataFrame({
            "date": dates,
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": np.full(120, 1000.0),
        })
        cfg = StrategyConfig(strategy_mode="ut_bot", ut_key_value=1.0, ut_atr_period=10, ut_use_heikin=False)
        prep = prepare_indicators(df, cfg)
        res = simulate_single_stock(prep, "UT1", "UT Bot Test", cfg, dates[20], dates[-1])
        closed = [t for t in res["trades"] if t["status"] == "CLOSED"]
        self.assertGreaterEqual(len(closed), 1)
        self.assertTrue(all(t["exit_reason"] == "UT Bot Sell" for t in closed))

        # Heikin Ashi mode should also run cleanly and produce valid signals.
        cfg_ha = StrategyConfig(strategy_mode="ut_bot", ut_key_value=1.5, ut_atr_period=10, ut_use_heikin=True)
        prep_ha = prepare_indicators(df, cfg_ha)
        port_ha = simulate_portfolio({"UT1": ("UT Bot HA", prep_ha)}, cfg_ha, dates[20], dates[-1])
        self.assertGreaterEqual(port_ha["summary"]["total_trades"], 1)

    def test_sleeping_ut_bot_gates_entries_by_sleeping_filter(self) -> None:
        dates, df, b_idx = build_realistic_breakout_df()
        # Engineer a pullback then rally after b_idx so UT Bot fires BUY during the sleeping uptrend.
        for i in range(b_idx, b_idx + 5):
            c = 113.0 - (i - b_idx) * 1.5
            df.loc[i, ["open", "high", "low", "close"]] = [c + 0.2, c + 1.0, c - 1.0, c]
        for i in range(b_idx + 5, b_idx + 20):
            c = 107.0 + (i - b_idx - 5) * 1.6
            df.loc[i, ["open", "high", "low", "close"]] = [c - 0.3, c + 1.0, c - 1.0, c]
        for i in range(b_idx + 20, b_idx + 40):
            c = 130.0 - (i - b_idx - 20) * 1.8
            df.loc[i, ["open", "high", "low", "close"]] = [c + 0.3, c + 1.0, c - 1.0, c]

        cfg = StrategyConfig(strategy_mode="sleeping_ut_bot", ut_key_value=1.0, ut_atr_period=10)
        prep = prepare_indicators(df, cfg)
        res = simulate_single_stock(prep, "SLUT", "Sleeping UT", cfg, dates[1346], dates[-1])
        self.assertGreaterEqual(len(res["trades"]), 1)
        closed = [t for t in res["trades"] if t["status"] == "CLOSED"]
        self.assertTrue(all(t["exit_reason"] == "UT Bot Sell" for t in closed))


if __name__ == "__main__":
    unittest.main()
