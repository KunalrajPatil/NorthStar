"""Unit tests for the Long & Short UT Bot Stepped Trailing SL strategy."""

from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.sleeping_stock_strategy import _safe_cache_path  # noqa: E402
from app.ut_bot_tsl_paper import UtBotPaperEngine, _config_from_dict, is_nse_market_open  # noqa: E402
from app.ut_bot_tsl_strategy import (  # noqa: E402
    UtBotTslConfig,
    evaluate_ut_bot_tsl_portfolio,
    prepare_ut_bot_tsl_indicators,
    simulate_ut_bot_tsl_stock,
)

IST = ZoneInfo("Asia/Kolkata")


def make_minute_candles(prices: list[tuple[float, float, float, float]]) -> list[list[object]]:
    base = datetime(2026, 12, 9, 9, 15)
    candles = []
    for idx, (o, h, l, c) in enumerate(prices):
        ts = (base + timedelta(minutes=idx)).strftime("%Y-%m-%dT%H:%M:00+05:30")
        candles.append([ts, o, h, l, c, 1000, 0])
    return candles


class UtBotTslStrategyTests(unittest.TestCase):
    def test_long_stepped_trailing_sl_shifts_and_exits(self) -> None:
        # Downtrend -> UT Bot BUY -> gain +4 pts (1 step of +3 => SL shifts +1 from 96 to 97) -> drop to 97 hits Trailing SL (+1).
        prices = [
            (105.0, 105.5, 104.5, 105.0),
            (103.0, 103.5, 102.5, 103.0),
            (101.0, 101.5, 100.5, 101.0),
            (99.0, 99.5, 98.5, 99.0),
            (98.0, 98.5, 97.5, 98.0),
            # Sharp move up crosses above UT stop (100.86) -> BUY at 101.5 (SL = 97.5)
            (98.5, 101.8, 98.5, 101.5),
            # Favorable move: high reaches 105.0 (+3.5 pts >= 3.0 -> 1 step => SL shifts from 97.5 to 98.5)
            (101.5, 105.0, 101.0, 104.0),
            # Pullback hits 98.5 (above initial SL 97.5, triggers Trailing SL (+1) at 98.5!)
            (103.5, 103.8, 98.2, 99.0),
        ]
        candles = make_minute_candles(prices)
        cfg = UtBotTslConfig(
            key_value=1.5,
            atr_period=2,
            target_pts=8.0,
            initial_sl_pts=4.0,
            trail_step_pts=3.0,
            trail_shift_pts=1.0,
            qty=10,
            fee_pct=0.0,
        )
        res = evaluate_ut_bot_tsl_portfolio({"BEML": ("BEML", candles)}, cfg, start_ts=None, is_intraday=True)
        trades = res["trades"]
        self.assertGreaterEqual(len(trades), 1)
        tsl_trades = [t for t in trades if "Trailing SL" in t["exit_reason"]]
        self.assertEqual(len(tsl_trades), 1)
        t = tsl_trades[0]
        self.assertEqual(t["side"], "LONG")
        self.assertEqual(t["trailing_steps"], 1)
        self.assertAlmostEqual(t["final_sl"], t["initial_sl"] + 1.0, places=2)
        self.assertAlmostEqual(t["exit_price"], t["final_sl"], places=2)

    def test_short_target_and_reversal_execution(self) -> None:
        # Uptrend -> drop crosses below UT stop (SHORT) -> hits 8pt target -> rally flips to LONG.
        prices = [
            (100.0, 100.5, 99.5, 100.0),
            (102.0, 102.5, 101.5, 102.0),
            (104.0, 104.5, 103.5, 104.0),
            (106.0, 106.5, 105.5, 106.0),
            # Drop crosses below UT stop -> SHORT at 101.0 (target = 93.0, SL = 105.0)
            (105.0, 105.2, 100.8, 101.0),
            # Low reaches 92.5 -> Target Hit at 93.0 (+8 pts!)
            (100.5, 101.0, 92.5, 94.0),
            # Rally flips back above UT stop -> LONG
            (95.0, 105.0, 95.0, 104.5),
        ]
        candles = make_minute_candles(prices)
        cfg = UtBotTslConfig(
            key_value=1.5,
            atr_period=2,
            target_pts=8.0,
            initial_sl_pts=4.0,
            trail_step_pts=3.0,
            trail_shift_pts=1.0,
            qty=1,
        )
        res = evaluate_ut_bot_tsl_portfolio({"BEML": ("BEML", candles)}, cfg, start_ts=None, is_intraday=True)
        target_hits = [t for t in res["trades"] if t["exit_reason"] == "Target Hit"]
        self.assertEqual(len(target_hits), 1)
        self.assertEqual(target_hits[0]["side"], "SHORT")
        self.assertAlmostEqual(target_hits[0]["points"], 8.0, places=2)
        self.assertEqual(res["current_states"][0]["position"], "LONG")

    def test_paper_engine_live_execution_persistence_and_manual_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "paper.json"
            engine = UtBotPaperEngine(state_path)
            cfg = UtBotTslConfig(
                key_value=1.5,
                atr_period=2,
                target_pts=8.0,
                initial_sl_pts=4.0,
                trail_step_pts=3.0,
                trail_shift_pts=1.0,
                qty=5,
                initial_capital=100000.0,
            )

            # Market hours check
            self.assertTrue(is_nse_market_open(datetime(2026, 12, 11, 10, 0, tzinfo=IST))[0])
            self.assertFalse(is_nse_market_open(datetime(2026, 12, 11, 16, 0, tzinfo=IST))[0])

            # Initial 5 bars (downtrend) before start -> should anchor without trading historically.
            base_prices = [
                (105.0, 105.5, 104.5, 105.0),
                (103.0, 103.5, 102.5, 103.0),
                (101.0, 101.5, 100.5, 101.0),
                (99.0, 99.5, 98.5, 99.0),
                (98.0, 98.5, 97.5, 98.0),
            ]
            t_start = datetime(2026, 12, 9, 9, 20, 10, tzinfo=IST)
            engine.start(["BEML"], "1m", cfg, market_hours_only=True, now_ist=t_start)
            snap0 = engine.process_candles({"BEML": make_minute_candles(base_prices)}, now_ist=t_start)
            self.assertEqual(snap0["summary"]["open_positions_count"], 0)
            self.assertEqual(snap0["summary"]["closed_trades"], 0)

            # New confirmed bar at 09:20 triggers UT Bot BUY at 101.5 (evaluated at 09:21:05).
            prices_buy = base_prices + [(98.5, 101.8, 98.5, 101.5)]
            t_buy = datetime(2026, 12, 9, 9, 21, 5, tzinfo=IST)
            snap1 = engine.process_candles({"BEML": make_minute_candles(prices_buy)}, now_ist=t_buy)
            self.assertEqual(snap1["summary"]["open_positions_count"], 1)
            pos = snap1["open_positions"][0]
            self.assertEqual(pos["side"], "LONG")
            self.assertAlmostEqual(pos["entry_price"], 101.5)
            self.assertAlmostEqual(pos["active_sl"], 97.5)
            self.assertAlmostEqual(pos["active_target"], 109.5)

            # Next confirmed bar moves high to 105.0 (+3.5 pts >= 3.0) -> TSL shifts +1 to 98.5!
            prices_tsl = prices_buy + [(101.5, 105.0, 101.0, 104.0)]
            t_tsl = datetime(2026, 12, 9, 9, 22, 5, tzinfo=IST)
            snap2 = engine.process_candles({"BEML": make_minute_candles(prices_tsl)}, now_ist=t_tsl)
            pos2 = snap2["open_positions"][0]
            self.assertEqual(pos2["trailing_steps"], 1)
            self.assertAlmostEqual(pos2["active_sl"], 98.5)
            self.assertGreater(snap2["summary"]["unrealized_pnl"], 0.0)

            # Reload from disk to verify persistence, then manually close at 104.5.
            reloaded = UtBotPaperEngine(state_path)
            snap_closed = reloaded.manual_close_position("BEML", exit_price=104.5, now_ist=t_tsl)
            self.assertEqual(snap_closed["summary"]["open_positions_count"], 0)
            self.assertEqual(snap_closed["summary"]["closed_trades"], 1)
            self.assertAlmostEqual(snap_closed["summary"]["realized_pnl"], 15.0)  # (104.5 - 101.5) * 5

            # Replay test outside market hours also works cleanly.
            reloaded.reset()
            reloaded.start(["BEML"], "1m", cfg, market_hours_only=True, now_ist=datetime(2026, 12, 9, 18, 0, tzinfo=IST))
            prices_exit = prices_tsl + [(103.5, 103.8, 98.2, 99.0)]
            snap_replay = reloaded.process_candles(
                {"BEML": make_minute_candles(prices_exit)},
                now_ist=datetime(2026, 12, 9, 18, 0, tzinfo=IST),
                replay_unprocessed=True,
            )
            self.assertGreaterEqual(snap_replay["summary"]["closed_trades"], 1)

    def test_security_path_traversal_and_zero_step_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            for bad in ("../secret", "A/B", "A\\B", "", ".."):
                with self.assertRaises(ValueError):
                    _safe_cache_path(cache_dir, bad)
            safe = _safe_cache_path(cache_dir, "M&M")
            self.assertEqual(safe.parent, cache_dir.resolve())

        # Zero / negative config values from tampered state must clamp cleanly without ZeroDivisionError.
        clamped = _config_from_dict({"trail_step_pts": 0, "qty": 0, "atr_period": 0, "key_value": -1})
        self.assertGreater(clamped.trail_step_pts, 0)
        self.assertGreaterEqual(clamped.qty, 1)
        self.assertGreaterEqual(clamped.atr_period, 1)
        self.assertGreater(clamped.key_value, 0)


if __name__ == "__main__":
    unittest.main()
