"""Dual-mode persistence layer: PostgreSQL via DATABASE_URL (cloud) or SQLite fallback (local)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any, Iterator


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class StorageBackend:
    """Thread-safe key-value & candle cache store supporting PostgreSQL and SQLite."""

    def __init__(self, data_dir: Path, database_url: str | None = None) -> None:
        self.data_dir = data_dir
        raw_url = (database_url if database_url is not None else os.getenv("DATABASE_URL", "")).strip()
        # Normalize Heroku/Render style postgres:// URLs for psycopg.
        if raw_url.startswith("postgres://"):
            raw_url = "postgresql://" + raw_url[len("postgres://") :]
        self.database_url = raw_url
        self.is_postgres = self.database_url.startswith("postgresql://")
        self._lock = threading.RLock()
        self._sqlite_path = self.data_dir / "northstar.db"
        self._initialized = False

    def ensure_schema(self) -> None:
        """Create required tables if they do not yet exist."""
        with self._lock:
            if self._initialized:
                return
            if self.is_postgres:
                with self._pg_conn() as conn:
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS kv_store (
                            key TEXT PRIMARY KEY,
                            value_json TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                        """
                    )
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS daily_candles_cache (
                            symbol TEXT PRIMARY KEY,
                            min_date TEXT NOT NULL,
                            max_date TEXT NOT NULL,
                            csv_data TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                        """
                    )
            else:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                with self._sqlite_conn() as conn:
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS kv_store (
                            key TEXT PRIMARY KEY,
                            value_json TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                        """
                    )
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS daily_candles_cache (
                            symbol TEXT PRIMARY KEY,
                            min_date TEXT NOT NULL,
                            max_date TEXT NOT NULL,
                            csv_data TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                        """
                    )
                    conn.commit()
            self._initialized = True

    @contextmanager
    def _sqlite_conn(self) -> Iterator[sqlite3.Connection]:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._sqlite_path, timeout=30.0, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _pg_conn(self) -> Iterator[Any]:
        try:
            import psycopg  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "DATABASE_URL is configured for PostgreSQL, but 'psycopg' is not installed. "
                "Install dependencies with: pip install -r backend/requirements.txt"
            ) from exc

        conn = psycopg.connect(self.database_url, autocommit=True, connect_timeout=15)
        try:
            yield conn
        finally:
            conn.close()

    def get_json(self, key: str) -> dict[str, Any] | None:
        """Fetch a JSON document by key, returning None if missing."""
        self.ensure_schema()
        with self._lock:
            if self.is_postgres:
                with self._pg_conn() as conn:
                    row = conn.execute("SELECT value_json FROM kv_store WHERE key = %s", (key,)).fetchone()
            else:
                with self._sqlite_conn() as conn:
                    row = conn.execute("SELECT value_json FROM kv_store WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        try:
            parsed = json.loads(row[0])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None

    def set_json(self, key: str, value: dict[str, Any]) -> None:
        """Insert or update a JSON document by key."""
        self.ensure_schema()
        payload = json.dumps(value)
        now_iso = _utc_now_iso()
        with self._lock:
            if self.is_postgres:
                with self._pg_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO kv_store (key, value_json, updated_at)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (key) DO UPDATE
                        SET value_json = EXCLUDED.value_json,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (key, payload, now_iso),
                    )
            else:
                with self._sqlite_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO kv_store (key, value_json, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT (key) DO UPDATE
                        SET value_json = excluded.value_json,
                            updated_at = excluded.updated_at
                        """,
                        (key, payload, now_iso),
                    )
                    conn.commit()

    def delete_key(self, key: str) -> None:
        """Delete a stored JSON key if present."""
        self.ensure_schema()
        with self._lock:
            if self.is_postgres:
                with self._pg_conn() as conn:
                    conn.execute("DELETE FROM kv_store WHERE key = %s", (key,))
            else:
                with self._sqlite_conn() as conn:
                    conn.execute("DELETE FROM kv_store WHERE key = ?", (key,))
                    conn.commit()

    def get_daily_cache(self, symbol: str) -> tuple[str, str, str] | None:
        """Return (min_date, max_date, csv_data) for a cached symbol, or None."""
        self.ensure_schema()
        sym = symbol.strip().upper()
        with self._lock:
            if self.is_postgres:
                with self._pg_conn() as conn:
                    row = conn.execute(
                        "SELECT min_date, max_date, csv_data FROM daily_candles_cache WHERE symbol = %s",
                        (sym,),
                    ).fetchone()
            else:
                with self._sqlite_conn() as conn:
                    row = conn.execute(
                        "SELECT min_date, max_date, csv_data FROM daily_candles_cache WHERE symbol = ?",
                        (sym,),
                    ).fetchone()
        return (str(row[0]), str(row[1]), str(row[2])) if row else None

    def get_daily_cache_dates(self, symbols: list[str]) -> dict[str, tuple[str, str]]:
        """Fetch {symbol: (min_date, max_date)} metadata for a batch of symbols."""
        self.ensure_schema()
        if not symbols:
            return {}
        clean = [s.strip().upper() for s in symbols]
        with self._lock:
            if self.is_postgres:
                with self._pg_conn() as conn:
                    rows = conn.execute(
                        "SELECT symbol, min_date, max_date FROM daily_candles_cache WHERE symbol = ANY(%s)",
                        (clean,),
                    ).fetchall()
            else:
                placeholders = ",".join("?" for _ in clean)
                with self._sqlite_conn() as conn:
                    rows = conn.execute(
                        f"SELECT symbol, min_date, max_date FROM daily_candles_cache WHERE symbol IN ({placeholders})",
                        clean,
                    ).fetchall()
        return {str(r[0]): (str(r[1]), str(r[2])) for r in rows}

    def set_daily_cache(self, symbol: str, min_date: str, max_date: str, csv_data: str) -> None:
        """Persist daily OHLCV CSV text for a symbol."""
        self.ensure_schema()
        sym = symbol.strip().upper()
        now_iso = _utc_now_iso()
        with self._lock:
            if self.is_postgres:
                with self._pg_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO daily_candles_cache (symbol, min_date, max_date, csv_data, updated_at)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (symbol) DO UPDATE
                        SET min_date = EXCLUDED.min_date,
                            max_date = EXCLUDED.max_date,
                            csv_data = EXCLUDED.csv_data,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (sym, min_date, max_date, csv_data, now_iso),
                    )
            else:
                with self._sqlite_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO daily_candles_cache (symbol, min_date, max_date, csv_data, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT (symbol) DO UPDATE
                        SET min_date = excluded.min_date,
                            max_date = excluded.max_date,
                            csv_data = excluded.csv_data,
                            updated_at = excluded.updated_at
                        """,
                        (sym, min_date, max_date, csv_data, now_iso),
                    )
                    conn.commit()
