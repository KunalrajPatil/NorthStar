"""Unit tests for the Share Data OHLC endpoint and instrument search helper."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import main as app_main  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")


class ShareOhlcEndpointTests(unittest.TestCase):
    def test_search_instruments_ranks_exact_prefix_and_name_matches(self) -> None:
        sample_names = {
            "TCS": "Tata Consultancy Services Ltd",
            "TATAMOTORS": "Tata Motors Ltd",
            "TATASTEEL": "Tata Steel Ltd",
            "RELIANCE": "Reliance Industries Ltd",
            "MTARTECH": "MTAR Technologies Ltd",
        }
        with patch.object(app_main, "get_upstox_instrument_names", return_value=sample_names):
            empty = app_main.search_instruments(q="   ", limit=10)
            self.assertEqual(empty, {"results": []})

            tata = app_main.search_instruments(q="tata", limit=10)["results"]
            self.assertEqual([r["symbol"] for r in tata], ["TATASTEEL", "TATAMOTORS", "TCS"])

            exact = app_main.search_instruments(q="tcs", limit=10)["results"]
            self.assertEqual(exact[0]["symbol"], "TCS")

    def test_get_candles_returns_only_ohlc_sorted_deduplicated_and_filtered(self) -> None:
        today = datetime.now(IST).date()
        old_day = today - timedelta(days=10)
        recent_day = today - timedelta(days=1)

        raw_candles = [
            [f"{old_day.isoformat()}T09:15:00+05:30", 90.0, 92.0, 89.0, 91.0, 1000, 0],
            [f"{recent_day.isoformat()}T09:20:00+05:30", 101.234, 105.678, 100.1, 104.555, 2500, 0],
            [f"{recent_day.isoformat()}T09:15:00+05:30", 100.0, 102.0, 99.5, 101.2, 2000, 0],
            [f"{recent_day.isoformat()}T09:15:00+05:30", 100.0, 102.0, 99.5, 101.2, 2000, 0],
        ]

        with (
            patch.object(app_main, "load_access_token", return_value="tok-ok"),
            patch.object(app_main, "get_upstox_instruments", return_value={"BEML": "NSE_EQ|INE258A01016"}),
            patch.object(app_main, "get_upstox_instrument_names", return_value={"BEML": "BEML Limited"}),
            patch.object(app_main, "fetch_candles_for_timeframe", return_value=raw_candles),
        ):
            payload = app_main.get_share_ohlc_candles(symbol=" beml ", timeframe="5m", lookback_days=5)

        self.assertEqual(payload["symbol"], "BEML")
        self.assertEqual(payload["company"], "BEML Limited")
        self.assertEqual(payload["timeframe"], "5m")
        self.assertEqual(payload["count"], 2)
        self.assertEqual(
            payload["candles"],
            [
                {
                    "time": f"{recent_day.isoformat()} 09:15",
                    "open": 100.0,
                    "high": 102.0,
                    "low": 99.5,
                    "close": 101.2,
                },
                {
                    "time": f"{recent_day.isoformat()} 09:20",
                    "open": 101.23,
                    "high": 105.68,
                    "low": 100.1,
                    "close": 104.56,
                },
            ],
        )
        for row in payload["candles"]:
            self.assertEqual(set(row.keys()), {"time", "open", "high", "low", "close"})

    def test_get_candles_daily_formats_date_without_clock_time(self) -> None:
        recent_day = datetime.now(IST).date() - timedelta(days=1)
        raw_candles = [
            [f"{recent_day.isoformat()}T00:00:00+05:30", 500.0, 510.0, 495.0, 505.5, 10000, 0],
        ]

        with (
            patch.object(app_main, "load_access_token", return_value="tok-ok"),
            patch.object(app_main, "get_upstox_instruments", return_value={"TCS": "NSE_EQ|INE467B01029"}),
            patch.object(app_main, "get_upstox_instrument_names", return_value={"TCS": "TCS Ltd"}),
            patch.object(app_main, "fetch_candles_for_timeframe", return_value=raw_candles),
        ):
            payload = app_main.get_share_ohlc_candles(symbol="TCS", timeframe="1D", lookback_days=10)

        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["candles"][0]["time"], recent_day.isoformat())
        self.assertEqual(payload["first_time"], recent_day.isoformat())
        self.assertEqual(payload["last_time"], recent_day.isoformat())

    def test_get_candles_validation_and_auth_guards(self) -> None:
        with self.assertRaises(HTTPException) as bad_tf:
            app_main.get_share_ohlc_candles(symbol="BEML", timeframe="2m", lookback_days=5)
        self.assertEqual(bad_tf.exception.status_code, 422)

        with self.assertRaises(HTTPException) as too_long:
            app_main.get_share_ohlc_candles(symbol="BEML", timeframe="5m", lookback_days=120)
        self.assertEqual(too_long.exception.status_code, 422)

        with patch.object(app_main, "load_access_token", return_value=None):
            with self.assertRaises(HTTPException) as unauth:
                app_main.get_share_ohlc_candles(symbol="BEML", timeframe="5m", lookback_days=5)
            self.assertEqual(unauth.exception.status_code, 401)

        with (
            patch.object(app_main, "load_access_token", return_value="tok-ok"),
            patch.object(app_main, "get_upstox_instruments", return_value={"TCS": "NSE_EQ|INE467B01029"}),
        ):
            with self.assertRaises(HTTPException) as missing:
                app_main.get_share_ohlc_candles(symbol="UNKNOWN", timeframe="5m", lookback_days=5)
            self.assertEqual(missing.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
