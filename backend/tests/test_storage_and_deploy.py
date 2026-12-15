"""Unit tests for dual-mode DB storage, paper-engine DB migration, and deployment guards."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import main as app_main  # noqa: E402
from app.storage import StorageBackend  # noqa: E402
from app.ut_bot_tsl_paper import UtBotPaperEngine  # noqa: E402
from app.ut_bot_tsl_strategy import UtBotTslConfig  # noqa: E402


def _make_request(headers: dict[str, str] | None = None) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": raw_headers})


class StorageBackendTests(unittest.TestCase):
    def test_postgres_scheme_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = StorageBackend(Path(tmp), database_url="postgres://user:pass@db.example.com:5432/app")
            self.assertTrue(store.is_postgres)
            self.assertTrue(store.database_url.startswith("postgresql://"))

    def test_sqlite_kv_and_daily_candle_cache_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = StorageBackend(Path(tmp), database_url="")
            self.assertFalse(store.is_postgres)
            self.assertIsNone(store.get_json("missing"))

            store.set_json("session", {"access_token": "tok-123", "expires_at": "1760000000"})
            self.assertEqual(store.get_json("session"), {"access_token": "tok-123", "expires_at": "1760000000"})

            store.set_json("session", {"access_token": "tok-456"})
            self.assertEqual(store.get_json("session"), {"access_token": "tok-456"})

            store.delete_key("session")
            self.assertIsNone(store.get_json("session"))

            csv_payload = "date,open,high,low,close,volume\n2026-01-01,100,105,99,104,50000\n"
            store.set_daily_cache("tcs", "2024-01-01", "2026-01-01", csv_payload)
            cached = store.get_daily_cache("TCS")
            self.assertEqual(cached, ("2024-01-01", "2026-01-01", csv_payload))

            dates = store.get_daily_cache_dates(["tcs", "INFY"])
            self.assertEqual(dates, {"TCS": ("2024-01-01", "2026-01-01")})


class PaperEnginePersistenceTests(unittest.TestCase):
    def test_migrates_legacy_json_and_persists_across_restarts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            legacy_file = data_dir / "paper_trading_ut_tsl.json"
            legacy_file.write_text(
                json.dumps({
                    "enabled": False,
                    "symbols": ["BEML", "HAL"],
                    "timeframe": "5m",
                    "realized_pnl": 1250.5,
                    "trades": [{"symbol": "BEML", "net_pnl": 1250.5, "points": 8.0}],
                }),
                encoding="utf-8",
            )

            store = StorageBackend(data_dir, database_url="")
            engine1 = UtBotPaperEngine(legacy_file, storage=store)
            snap1 = engine1.get_snapshot()
            self.assertEqual(snap1["symbols"], ["BEML", "HAL"])
            self.assertEqual(snap1["timeframe"], "5m")
            self.assertAlmostEqual(snap1["summary"]["realized_pnl"], 1250.5)
            self.assertEqual(snap1["summary"]["closed_trades"], 1)

            # A second engine pointing to a different (non-existent) file path loads directly from DB.
            engine2 = UtBotPaperEngine(data_dir / "absent.json", storage=store)
            snap2 = engine2.get_snapshot()
            self.assertEqual(snap2["symbols"], ["BEML", "HAL"])
            self.assertEqual(len(snap2["trades"]), 1)
            self.assertAlmostEqual(snap2["summary"]["total_points"], 8.0)

            engine2.start(["INFY"], "1m", UtBotTslConfig(key_value=2.0), market_hours_only=False)
            engine3 = UtBotPaperEngine(data_dir / "absent2.json", storage=store)
            snap3 = engine3.get_snapshot()
            self.assertTrue(snap3["enabled"])
            self.assertEqual(snap3["symbols"], ["INFY"])
            self.assertEqual(snap3["config"]["key_value"], 2.0)

            engine3.stop()
            engine4 = UtBotPaperEngine(data_dir / "absent3.json", storage=store)
            self.assertFalse(engine4.get_snapshot()["enabled"])


class DeploymentSecurityTests(unittest.TestCase):
    def test_workspace_access_guard_rejects_and_accepts(self) -> None:
        with patch.object(app_main, "APP_ACCESS_KEY", ""):
            app_main.require_workspace_access(_make_request())

        with patch.object(app_main, "APP_ACCESS_KEY", "secret-key-99"):
            with self.assertRaises(HTTPException) as missing_exc:
                app_main.require_workspace_access(_make_request())
            self.assertEqual(missing_exc.exception.status_code, 401)

            with self.assertRaises(HTTPException) as wrong_exc:
                app_main.require_workspace_access(_make_request({"X-Access-Key": "wrong"}))
            self.assertEqual(wrong_exc.exception.status_code, 401)

            app_main.require_workspace_access(_make_request({"X-Access-Key": "secret-key-99"}))

    def test_health_and_cron_secret_enforcement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = StorageBackend(Path(tmp), database_url="")
            paper = UtBotPaperEngine(Path(tmp) / "paper.json", storage=store)
            with (
                patch.object(app_main, "STORAGE", store),
                patch.object(app_main, "PAPER_ENGINE", paper),
                patch.object(app_main, "APP_ACCESS_KEY", "app-key"),
                patch.object(app_main, "CRON_SECRET", "cron-secret-1"),
                patch.object(app_main, "REDIRECT_URI", "https://example.vercel.app/callback"),
            ):
                health_payload = app_main.health()
                self.assertEqual(health_payload["status"], "ok")
                self.assertTrue(health_payload["auth_required"])
                self.assertEqual(health_payload["redirect_uri"], "https://example.vercel.app/callback")
                self.assertEqual(health_payload["database"], "sqlite")

                with self.assertRaises(HTTPException) as bad_cron:
                    app_main.cron_paper_tick(_make_request({"X-Cron-Secret": "bad"}), secret="")
                self.assertEqual(bad_cron.exception.status_code, 401)

                cron_ok = app_main.cron_paper_tick(_make_request({"X-Cron-Secret": "cron-secret-1"}), secret="")
                self.assertEqual(cron_ok, {"status": "idle", "paper_enabled": False})

    def test_session_storage_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            store = StorageBackend(data_dir, database_url="")
            session_file = data_dir / "upstox_session.json"
            with (
                patch.object(app_main, "STORAGE", store),
                patch.object(app_main, "SESSION_FILE", session_file),
            ):
                app_main.save_session("tok-live-abc", None)
                self.assertEqual(app_main.load_access_token(), "tok-live-abc")
                app_main.clear_session()
                self.assertIsNone(app_main.load_access_token())


if __name__ == "__main__":
    unittest.main()
