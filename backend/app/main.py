"""Local FastAPI backend for the Upstox scanner dashboard."""

from contextlib import asynccontextmanager
import gzip
import hmac
import html
import io
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.sleeping_stock_strategy import (
    StrategyConfig,
    UpstoxAuthError,
    VALID_STRATEGY_MODES,
    all_stocks_cached,
    compute_warmup_start,
    run_sleeping_backtest_pipeline,
)
from app.storage import StorageBackend
from app.ut_bot_strategy import evaluate_ut_bot_strategy
from app.ut_bot_tsl_paper import UtBotPaperEngine
from app.ut_bot_tsl_strategy import (
    UtBotTslConfig,
    evaluate_ut_bot_tsl_portfolio,
    normalize_candles_series,
)


APP_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = APP_DIR.parent
SESSION_FILE = APP_DIR / ".data" / "upstox_session.json"
DAILY_CACHE_DIR = APP_DIR / ".data" / "daily_cache"
PAPER_STATE_FILE = APP_DIR / ".data" / "paper_trading_ut_tsl.json"
STORAGE = StorageBackend(APP_DIR / ".data")
PAPER_ENGINE = UtBotPaperEngine(PAPER_STATE_FILE, storage=STORAGE)
PAPER_STOP_EVENT = threading.Event()
TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
PROFILE_URL = "https://api.upstox.com/v2/user/profile"
NIFTY100_CSV_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv"
UPSTOX_INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
UPSTOX_HISTORICAL_URL = "https://api.upstox.com/v3/historical-candle"
UPSTOX_INTRADAY_URL = "https://api.upstox.com/v3/historical-candle/intraday"
REDIRECT_URI = os.getenv("UPSTOX_REDIRECT_URI", "http://localhost:8000/callback").strip()
APP_ACCESS_KEY = os.getenv("APP_ACCESS_KEY", "").strip()
CRON_SECRET = os.getenv("CRON_SECRET", "").strip()
SERVE_STATIC_FRONTEND = os.getenv("SERVE_STATIC_FRONTEND", "").strip().lower() in ("1", "true", "yes")


def _parse_allowed_origins() -> list[str]:
    defaults = ["http://localhost:5173", "http://127.0.0.1:5173"]
    extra_raw = ",".join(
        part for part in (os.getenv("FRONTEND_ORIGINS", ""), os.getenv("FRONTEND_ORIGIN", "")) if part
    )
    extras = [origin.strip().rstrip("/") for origin in extra_raw.split(",") if origin.strip()]
    return list(dict.fromkeys(defaults + extras))


ALLOWED_ORIGINS = _parse_allowed_origins()
INSTRUMENTS_CACHE: dict[str, Any] = {"loaded_at": None, "rows": None, "names": None}
NIFTY100_CACHE: dict[str, Any] = {"loaded_at": None, "frame": None}
HIST_MINUTE_CACHE: dict[tuple[str, int, str], list[list[Any]]] = {}
CACHE_LOCK = threading.RLock()
PAPER_TICK_LOCK = threading.Lock()


def require_workspace_access(request: Request) -> None:
    """Enforce APP_ACCESS_KEY when configured for public/cloud deployment."""
    if not APP_ACCESS_KEY:
        return
    provided = request.headers.get("X-Access-Key", "").strip()
    if not provided or not hmac.compare_digest(provided, APP_ACCESS_KEY):
        raise HTTPException(
            status_code=401,
            detail="Workspace access key required. Enter the APP_ACCESS_KEY to unlock this server.",
        )


def _paper_worker_loop() -> None:
    """Background loop ticking live paper trading every 20s when enabled."""
    while not PAPER_STOP_EVENT.wait(20.0):
        try:
            snap = PAPER_ENGINE.get_snapshot()
            if snap["enabled"]:
                if not load_access_token():
                    if not snap.get("last_error"):
                        PAPER_ENGINE.set_error("Upstox session missing or expired. Log in to resume paper ticks.")
                    continue
                run_paper_tick(replay_unprocessed=False, raise_on_auth=False)
        except Exception as exc:  # pragma: no cover - defensive worker guard
            PAPER_ENGINE.set_error(str(exc))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    STORAGE.ensure_schema()
    PAPER_STOP_EVENT.clear()
    worker = threading.Thread(target=_paper_worker_loop, name="ut-bot-paper-worker", daemon=True)
    worker.start()
    try:
        yield
    finally:
        PAPER_STOP_EVENT.set()
        worker.join(timeout=2.0)


app = FastAPI(title="Nifty Scanner API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Access-Key"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


class LoginRequest(BaseModel):
    api_key: str = Field(min_length=1, max_length=300)
    api_secret: str = Field(min_length=1, max_length=300)
    request_token: str = Field(min_length=1, max_length=2000)


class UserProfile(BaseModel):
    user_name: str
    user_id: str
    products: list[str]
    exchanges: list[str]


SESSION_STORAGE_KEY = "upstox_session"


def clear_session() -> None:
    """Remove persisted Upstox access token from DB and legacy local file."""
    STORAGE.delete_key(SESSION_STORAGE_KEY)
    SESSION_FILE.unlink(missing_ok=True)


def save_session(access_token: str, expires_at: Any = None) -> None:
    """Persist the token in DB (and local file when not Postgres) so reloads do not require login."""
    payload = {"access_token": access_token, "expires_at": expires_at}
    STORAGE.set_json(SESSION_STORAGE_KEY, payload)
    if not STORAGE.is_postgres:
        SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary_file = SESSION_FILE.with_suffix(".tmp")
        temporary_file.write_text(json.dumps(payload), encoding="utf-8")
        try:
            os.chmod(temporary_file, 0o600)
        except OSError:
            pass  # Windows uses filesystem ACLs rather than POSIX file modes.
        temporary_file.replace(SESSION_FILE)


def load_access_token() -> str | None:
    stored = STORAGE.get_json(SESSION_STORAGE_KEY)
    if isinstance(stored, dict):
        token = stored.get("access_token")
        if isinstance(token, str) and token:
            return token
    if not SESSION_FILE.exists():
        return None
    try:
        file_data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        token = file_data.get("access_token")
        if isinstance(token, str) and token:
            STORAGE.set_json(SESSION_STORAGE_KEY, file_data)
            return token
        return None
    except (OSError, json.JSONDecodeError):
        return None


def fetch_profile(access_token: str) -> dict[str, Any]:
    try:
        response = requests.get(
            PROFILE_URL,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {access_token}",
            },
            timeout=20,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail="Could not reach Upstox profile service.") from exc

    if response.status_code in (401, 403):
        clear_session()
        raise HTTPException(status_code=401, detail="Upstox session expired. Please log in again.")
    if not response.ok:
        raise HTTPException(status_code=502, detail="Upstox could not load the user profile.")

    try:
        return response.json().get("data", {})
    except (ValueError, AttributeError) as exc:
        raise HTTPException(status_code=502, detail="Upstox returned an unreadable profile response.") from exc


def public_profile(data: dict[str, Any]) -> dict[str, Any]:
    """Return only fields requested by the dashboard; never return credentials."""
    return {
        "user_name": str(data.get("user_name") or "Not provided"),
        "user_id": str(data.get("user_id") or "Not provided"),
        "products": data.get("products") or [],
        "exchanges": data.get("exchanges") or [],
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "auth_required": bool(APP_ACCESS_KEY),
        "redirect_uri": REDIRECT_URI,
        "database": "postgres" if STORAGE.is_postgres else "sqlite",
    }


@app.get("/api/auth/verify")
def verify_workspace_access(_: None = Depends(require_workspace_access)) -> dict[str, bool]:
    return {"authorized": True}


@app.get("/callback", response_class=HTMLResponse)
def upstox_callback(code: str = "", error: str = "") -> HTMLResponse:
    """Friendly fallback page when UPSTOX_REDIRECT_URI points directly to the backend /callback."""
    if error:
        safe_err = html.escape(error)
        return HTMLResponse(
            f"<html><body style='font-family:sans-serif;background:#0e1523;color:#e5edf7;padding:32px;'>"
            f"<h2>Upstox authorization was not completed</h2><p>Error: {safe_err}</p></body></html>",
            status_code=400,
        )
    safe_code = html.escape(code)
    external_origin = next(
        (o for o in ALLOWED_ORIGINS if not o.startswith("http://localhost") and not o.startswith("http://127.0.0.1")),
        "",
    )
    if SERVE_STATIC_FRONTEND and not external_origin:
        redirect_href = f"/?code={quote(code)}" if code else ""
    else:
        front_target = external_origin or (ALLOWED_ORIGINS[0] if ALLOWED_ORIGINS else "")
        redirect_href = f"{html.escape(front_target)}/?code={quote(code)}" if front_target and code else ""
    redirect_link = (
        f"<p><a href='{redirect_href}' "
        f"style='color:#5ce0b8;'>Return to Northstar Dashboard with code</a></p>"
        if redirect_href
        else ""
    )
    return HTMLResponse(
        "<html><body style='font-family:sans-serif;background:#0e1523;color:#e5edf7;padding:32px;'>"
        "<h2>Upstox Request Token Received</h2>"
        f"<p>Copy this one-time code into the Northstar login screen:</p>"
        f"<pre style='background:#162033;padding:12px 16px;border-radius:8px;color:#5ce0b8;font-size:15px;'>"
        f"{safe_code or 'No code query parameter present.'}</pre>"
        f"{redirect_link}</body></html>"
    )


@app.post("/api/login", response_model=UserProfile)
def login(credentials: LoginRequest, _: None = Depends(require_workspace_access)) -> dict[str, Any]:
    """Exchange the one-time Upstox authorization code; keep the token server-side."""
    try:
        response = requests.post(
            TOKEN_URL,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "code": credentials.request_token,
                "client_id": credentials.api_key,
                "client_secret": credentials.api_secret,
                "redirect_uri": REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            timeout=20,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail="Could not reach Upstox token service.") from exc

    if not response.ok:
        raise HTTPException(
            status_code=400,
            detail="Upstox rejected the authorization code or credentials. Codes are single-use; try a fresh login code.",
        )
    try:
        token_data = response.json()
        access_token = token_data.get("access_token")
    except (ValueError, AttributeError) as exc:
        raise HTTPException(status_code=502, detail="Upstox returned an unreadable token response.") from exc
    if not access_token:
        raise HTTPException(status_code=502, detail="Upstox did not return an access token.")

    # Save before fetching profile so a hot-reload during development won't lose it.
    save_session(access_token, token_data.get("expires_at"))
    profile = fetch_profile(access_token)
    return public_profile(profile)


@app.get("/api/profile", response_model=UserProfile)
def profile(_: None = Depends(require_workspace_access)) -> dict[str, Any]:
    access_token = load_access_token()
    if not access_token:
        raise HTTPException(status_code=401, detail="Please log in to Upstox first.")
    return public_profile(fetch_profile(access_token))


def get_nifty100_constituents() -> pd.DataFrame:
    """Download the current Nifty 100 symbols and company names from NSE (cached 6h)."""
    with CACHE_LOCK:
        cached_at = NIFTY100_CACHE["loaded_at"]
        cached_frame = NIFTY100_CACHE["frame"]
        if cached_at and cached_frame is not None and datetime.now() - cached_at < timedelta(hours=6):
            return cached_frame.copy()

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept": "text/csv,*/*",
        "Referer": "https://www.niftyindices.com/",
    }
    try:
        response = requests.get(NIFTY100_CSV_URL, headers=headers, timeout=30)
        response.raise_for_status()
        frame = pd.read_csv(io.BytesIO(response.content))
    except (requests.RequestException, pd.errors.ParserError) as exc:
        raise HTTPException(status_code=502, detail="Could not download the official Nifty 100 constituent CSV.") from exc

    columns = {str(name).strip().lower(): name for name in frame.columns}
    symbol_column = columns.get("symbol")
    company_column = columns.get("company name") or columns.get("company") or columns.get("name")
    if symbol_column is None:
        raise HTTPException(status_code=502, detail="The Nifty 100 CSV does not contain a Symbol column.")
    if company_column is None:
        frame["Company"] = frame[symbol_column]
        company_column = "Company"
    frame = frame[[symbol_column, company_column]].copy()
    frame.columns = ["ticker", "company"]
    frame["ticker"] = frame["ticker"].astype(str).str.strip().str.upper()
    frame["company"] = frame["company"].astype(str).str.strip()
    result = frame.drop_duplicates("ticker").reset_index(drop=True)
    with CACHE_LOCK:
        NIFTY100_CACHE.update({"loaded_at": datetime.now(), "frame": result})
    return result.copy()


def get_upstox_instruments() -> dict[str, str]:
    """Load Upstox instrument keys, caching the daily instrument master in memory."""
    with CACHE_LOCK:
        cached_at = INSTRUMENTS_CACHE["loaded_at"]
        if cached_at and datetime.now() - cached_at < timedelta(hours=6):
            return dict(INSTRUMENTS_CACHE["rows"])
    try:
        response = requests.get(UPSTOX_INSTRUMENTS_URL, timeout=60)
        response.raise_for_status()
        data = json.loads(gzip.decompress(response.content).decode("utf-8"))
    except (requests.RequestException, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Could not load Upstox's NSE instrument master.") from exc
    mapping = {
        item["trading_symbol"].upper(): item["instrument_key"]
        for item in data
        if item.get("segment") == "NSE_EQ"
        and item.get("instrument_type") == "EQ"
        and item.get("trading_symbol")
        and item.get("instrument_key")
    }
    names = {
        item["trading_symbol"].upper(): str(item.get("name") or item["trading_symbol"]).strip()
        for item in data
        if item.get("segment") == "NSE_EQ"
        and item.get("instrument_type") == "EQ"
        and item.get("trading_symbol")
        and item.get("instrument_key")
    }
    with CACHE_LOCK:
        INSTRUMENTS_CACHE.update({"loaded_at": datetime.now(), "rows": mapping, "names": names})
    return dict(mapping)


def get_upstox_instrument_names() -> dict[str, str]:
    """Return cached {ticker: company_name} mapping populated by get_upstox_instruments."""
    with CACHE_LOCK:
        cached_at = INSTRUMENTS_CACHE["loaded_at"]
        names = INSTRUMENTS_CACHE.get("names")
        if cached_at and names is not None and datetime.now() - cached_at < timedelta(hours=6):
            return dict(names)
    get_upstox_instruments()
    with CACHE_LOCK:
        return dict(INSTRUMENTS_CACHE.get("names") or {})


def scan_one_stock(
    ticker: str,
    company: str,
    instrument_key: str,
    access_token: str,
    from_date: str,
    to_date: str,
    short_sma: int,
    long_sma: int,
    cutoff_date,
) -> dict[str, Any] | None:
    """Fetch daily history and return that ticker's latest recent crossover."""
    url = f"{UPSTOX_HISTORICAL_URL}/{quote(instrument_key, safe='')}/days/1/{to_date}/{from_date}"
    try:
        response = requests.get(
            url,
            headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
            timeout=30,
        )
    except requests.RequestException as exc:
        print(f"Could not fetch historical candles for {ticker}: {exc}")
        return None
    if response.status_code in (401, 403):
        raise HTTPException(status_code=401, detail="Upstox session expired. Please log in again.")
    if not response.ok:
        return None
    try:
        candles = response.json().get("data", {}).get("candles", [])
    except (ValueError, AttributeError):
        return None
    if not candles:
        return None

    frame = pd.DataFrame(candles, columns=["datetime", "open", "high", "low", "close", "volume", "oi"])
    frame["date"] = pd.to_datetime(frame["datetime"]).dt.date
    frame = frame.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    frame["sma_short"] = frame["close"].rolling(short_sma).mean()
    frame["sma_long"] = frame["close"].rolling(long_sma).mean()
    frame["volume_average_20d"] = frame["volume"].rolling(20).mean()
    previous_gap = (frame["sma_short"] - frame["sma_long"]).shift(1)
    current_gap = frame["sma_short"] - frame["sma_long"]
    bullish = (previous_gap <= 0) & (current_gap > 0)
    bearish = (previous_gap >= 0) & (current_gap < 0)
    frame["crossover"] = None
    frame.loc[bullish, "crossover"] = "Bullish"
    frame.loc[bearish, "crossover"] = "Bearish"
    matches = frame[(frame["crossover"].notna()) & (frame["date"] >= cutoff_date)]
    if matches.empty:
        return None
    row = matches.iloc[-1]
    volume_average = row["volume_average_20d"]
    volume_ratio = (float(row["volume"]) / float(volume_average) * 100) if pd.notna(volume_average) and volume_average else None
    return {
        "ticker": ticker,
        "company": company,
        "crossover_type": row["crossover"],
        "crossover_date": row["date"].isoformat(),
        "close": round(float(row["close"]), 2),
        "sma_short": round(float(row["sma_short"]), 2),
        "sma_long": round(float(row["sma_long"]), 2),
        "volume": int(row["volume"]),
        "volume_vs_20d_avg_pct": round(volume_ratio, 1) if volume_ratio is not None else None,
    }


@app.get("/api/signals")
def signals(
    short_sma: int = Query(default=6, ge=2, le=100),
    long_sma: int = Query(default=30, ge=3, le=200),
    lookback_days: int = Query(default=180, ge=1, le=3050),
    max_stocks: int = Query(default=100, ge=1, le=100),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Scan current Nifty 100 membership using the stored Upstox market-data token."""
    if short_sma >= long_sma:
        raise HTTPException(status_code=422, detail="Short SMA must be smaller than Long SMA.")
    access_token = load_access_token()
    if not access_token:
        raise HTTPException(status_code=401, detail="Please log in to Upstox before generating signals.")

    constituents = get_nifty100_constituents()
    instrument_keys = get_upstox_instruments()
    mapped = [
        (row.ticker, row.company, instrument_keys[row.ticker])
        for row in constituents.itertuples(index=False)
        if row.ticker in instrument_keys
    ][:max_stocks]
    if not mapped:
        raise HTTPException(status_code=502, detail="No current Nifty 100 symbols matched Upstox NSE instruments.")

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    end_date = today - timedelta(days=1)  # Exclude today's still-forming daily candle.
    cutoff_date = end_date - timedelta(days=lookback_days)
    history_start = cutoff_date - timedelta(days=max(long_sma, 20) * 3)
    if (end_date - history_start).days > 3650:
        history_start = end_date - timedelta(days=3650)
    results = []
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(
                scan_one_stock, ticker, company, key, access_token,
                history_start.isoformat(), end_date.isoformat(),
                short_sma, long_sma, cutoff_date,
            ) for ticker, company, key in mapped]
            for future in as_completed(futures):
                row = future.result()
                if row:
                    results.append(row)
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            clear_session()
        raise
    results.sort(key=lambda row: (row["crossover_date"], row["ticker"]), reverse=True)
    for rank, row in enumerate(results, start=1):
        row["rank"] = rank
    return {
        "signals": results,
        "scanned_count": len(mapped),
        "matched_count": len(results),
        "unmapped_count": len(constituents) - len([row for row in constituents["ticker"] if row in instrument_keys]),
        "lookback_days": lookback_days,
        "generated_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds"),
    }


def fetch_minute_candles(
    instrument_key: str,
    access_token: str,
    interval: int,
    today_date,
) -> list[list[Any]]:
    """Combine cached prior-day minute candles with today's live intraday candles."""
    today_iso = today_date.isoformat()
    cache_key = (instrument_key, interval, today_iso)
    with CACHE_LOCK:
        historical_candles = HIST_MINUTE_CACHE.get(cache_key)

    if historical_candles is None:
        end_date = today_date - timedelta(days=1)
        lookback_days = 27 if interval <= 15 else 55
        start_date = end_date - timedelta(days=lookback_days)
        hist_url = (
            f"{UPSTOX_HISTORICAL_URL}/{quote(instrument_key, safe='')}"
            f"/minutes/{interval}/{end_date.isoformat()}/{start_date.isoformat()}"
        )
        try:
            hist_resp = requests.get(
                hist_url,
                headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
                timeout=30,
            )
        except requests.RequestException:
            hist_resp = None

        if hist_resp is not None and hist_resp.status_code in (401, 403):
            raise HTTPException(status_code=401, detail="Upstox session expired. Please log in again.")
        if hist_resp is not None and hist_resp.ok:
            try:
                historical_candles = hist_resp.json().get("data", {}).get("candles", []) or []
                with CACHE_LOCK:
                    stale = [k for k in HIST_MINUTE_CACHE if k[2] != today_iso]
                    for k in stale:
                        del HIST_MINUTE_CACHE[k]
                    HIST_MINUTE_CACHE[cache_key] = historical_candles
            except (ValueError, AttributeError):
                historical_candles = []
        else:
            historical_candles = []

    intraday_url = f"{UPSTOX_INTRADAY_URL}/{quote(instrument_key, safe='')}/minutes/{interval}"
    intraday_candles: list[list[Any]] = []
    try:
        intra_resp = requests.get(
            intraday_url,
            headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        if intra_resp.status_code in (401, 403):
            raise HTTPException(status_code=401, detail="Upstox session expired. Please log in again.")
        if intra_resp.ok:
            intraday_candles = intra_resp.json().get("data", {}).get("candles", []) or []
    except requests.RequestException:
        intraday_candles = []

    return historical_candles + intraday_candles


def scan_ut_bot_stock(
    ticker: str,
    company: str,
    instrument_key: str,
    access_token: str,
    interval: int,
    today_date,
    ut_keyvalue: float,
    ut_atrperiod: int,
    ut_heikin: bool,
    hma_length: int,
    fast_ema: int,
    slow_ema: int,
    lookback_bars: int,
) -> dict[str, Any] | None:
    candles = fetch_minute_candles(instrument_key, access_token, interval, today_date)
    return evaluate_ut_bot_strategy(
        candles=candles,
        ticker=ticker,
        company=company,
        key_value=ut_keyvalue,
        atr_period=ut_atrperiod,
        use_heikin=ut_heikin,
        hma_length=hma_length,
        fast_ema_len=fast_ema,
        slow_ema_len=slow_ema,
        lookback_bars=lookback_bars,
    )


@app.get("/api/strategy/ut-bot")
def ut_bot_strategy_scan(
    symbols: str = Query(default="", max_length=1500),
    interval: int = Query(default=5, ge=1, le=60),
    ut_keyvalue: float = Query(default=5.0, ge=0.5, le=20.0),
    ut_atrperiod: int = Query(default=21, ge=2, le=100),
    ut_heikin: bool = Query(default=False),
    hma_length: int = Query(default=200, ge=10, le=300),
    fast_ema: int = Query(default=10, ge=2, le=100),
    slow_ema: int = Query(default=20, ge=3, le=200),
    lookback_bars: int = Query(default=20, ge=1, le=100),
    max_stocks: int = Query(default=20, ge=1, le=50),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Run the Magic SwingEdge + UT Bot + 200 HMA strategy on live intraday candles."""
    access_token = load_access_token()
    if not access_token:
        raise HTTPException(status_code=401, detail="Please log in to Upstox before running live signals.")

    instrument_keys = get_upstox_instruments()
    requested = [sym.strip().upper() for sym in symbols.split(",") if sym.strip()]

    if requested:
        unique_tickers = list(dict.fromkeys(requested))[:50]
        mapped = [
            (ticker, ticker, instrument_keys[ticker])
            for ticker in unique_tickers
            if ticker in instrument_keys
        ]
        missing = [ticker for ticker in unique_tickers if ticker not in instrument_keys]
    else:
        constituents = get_nifty100_constituents()
        mapped = [
            (row.ticker, row.company, instrument_keys[row.ticker])
            for row in constituents.itertuples(index=False)
            if row.ticker in instrument_keys
        ][:max_stocks]
        missing = []

    if not mapped:
        raise HTTPException(status_code=400, detail="No valid NSE equity tickers matched Upstox instruments.")

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    rows: list[dict[str, Any]] = []
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [
                pool.submit(
                    scan_ut_bot_stock,
                    ticker,
                    company,
                    key,
                    access_token,
                    interval,
                    today,
                    ut_keyvalue,
                    ut_atrperiod,
                    ut_heikin,
                    hma_length,
                    fast_ema,
                    slow_ema,
                    lookback_bars,
                )
                for ticker, company, key in mapped
            ]
            for future in as_completed(futures):
                result = future.result()
                if result:
                    rows.append(result)
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            clear_session()
        raise

    # Sort active BUY/SELL signals first (most recent bar first), then remaining watched symbols.
    rows.sort(
        key=lambda item: (
            0 if item["signal"] in ("BUY", "SELL") else 1,
            item["bars_ago"] if item["bars_ago"] is not None else 9999,
            item["ticker"],
        )
    )
    return {
        "results": rows,
        "scanned_count": len(mapped),
        "buy_count": sum(1 for r in rows if r["signal"] == "BUY"),
        "sell_count": sum(1 for r in rows if r["signal"] == "SELL"),
        "missing_symbols": missing,
        "interval_minutes": interval,
        "generated_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds"),
    }


@app.get("/api/backtest/sleeping-stock")
def backtest_sleeping_stock(
    strategy_mode: str = Query(default="sleeping_stock"),
    years: float = Query(default=2.0, ge=0.5, le=5.0),
    symbols: str = Query(default="", max_length=1500),
    max_stocks: int = Query(default=100, ge=1, le=100),
    initial_capital: float = Query(default=100000.0, ge=1000.0, le=100000000.0),
    position_pct: float = Query(default=10.0, ge=1.0, le=100.0),
    fee_pct: float = Query(default=0.0, ge=0.0, le=5.0),
    rsi_length: int = Query(default=14, ge=2, le=100),
    rsi_min: float = Query(default=65.0, ge=1.0, le=99.0),
    rsi_max: float = Query(default=70.0, ge=1.0, le=99.0),
    fast_length: int = Query(default=50, ge=5, le=200),
    slow_length: int = Query(default=200, ge=10, le=400),
    golden_cross_bars: int = Query(default=60, ge=1, le=300),
    resistance_years: int = Query(default=3, ge=2, le=5),
    retest_window: int = Query(default=20, ge=1, le=120),
    retest_tolerance: float = Query(default=2.0, ge=0.1, le=20.0),
    atr_multiplier: float = Query(default=2.0, ge=0.5, le=10.0),
    min_2y_return: float = Query(default=-40.0, ge=-99.0, le=500.0),
    max_2y_return: float = Query(default=50.0, ge=-99.0, le=1000.0),
    min_5y_return: float = Query(default=-50.0, ge=-99.0, le=1000.0),
    max_5y_return: float = Query(default=100.0, ge=-99.0, le=2000.0),
    volume_multiple: float = Query(default=1.5, ge=1.0, le=10.0),
    ut_key_value: float = Query(default=1.0, ge=0.1, le=20.0),
    ut_atr_period: int = Query(default=10, ge=1, le=100),
    ut_use_heikin: bool = Query(default=False),
    refresh_cache: bool = Query(default=False),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Run Sleeping Stock, UT Bot Alerts, or Combined backtest across Nifty 100 or selected tickers."""
    if strategy_mode not in VALID_STRATEGY_MODES:
        raise HTTPException(
            status_code=422,
            detail=f"strategy_mode must be one of: {', '.join(VALID_STRATEGY_MODES)}.",
        )
    if fast_length >= slow_length:
        raise HTTPException(status_code=422, detail="Fast DMA length must be smaller than Slow DMA length.")
    if rsi_min > rsi_max:
        raise HTTPException(status_code=422, detail="Minimum RSI must not exceed Maximum RSI.")
    if min_2y_return > max_2y_return:
        raise HTTPException(status_code=422, detail="Minimum 2-Year Return must not exceed Maximum 2-Year Return.")
    if min_5y_return > max_5y_return:
        raise HTTPException(status_code=422, detail="Minimum 5-Year Return must not exceed Maximum 5-Year Return.")

    access_token = load_access_token()
    if not access_token:
        raise HTTPException(status_code=401, detail="Please log in to Upstox before running a backtest.")

    instrument_keys = get_upstox_instruments()
    requested = [sym.strip().upper() for sym in symbols.split(",") if sym.strip()]

    if requested:
        unique_tickers = list(dict.fromkeys(requested))[:100]
        mapped = [
            (ticker, ticker, instrument_keys[ticker])
            for ticker in unique_tickers
            if ticker in instrument_keys
        ]
        missing = [ticker for ticker in unique_tickers if ticker not in instrument_keys]
    else:
        constituents = get_nifty100_constituents()
        mapped = [
            (row.ticker, row.company, instrument_keys[row.ticker])
            for row in constituents.itertuples(index=False)
            if row.ticker in instrument_keys
        ][:max_stocks]
        missing = [
            row.ticker for row in constituents.itertuples(index=False) if row.ticker not in instrument_keys
        ]

    if not mapped:
        raise HTTPException(status_code=400, detail="No valid NSE equity tickers matched Upstox instruments.")

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    end_date = today - timedelta(days=1)
    start_date = end_date - timedelta(days=round(years * 365.25))
    history_from_date = compute_warmup_start(start_date, resistance_years, strategy_mode, ut_atr_period)

    symbols_only = [sym for sym, _, _ in mapped]
    need_network = refresh_cache or not all_stocks_cached(
        symbols_only, DAILY_CACHE_DIR, history_from_date, end_date, storage=STORAGE
    )
    config = StrategyConfig(
        strategy_mode=strategy_mode,
        rsi_length=rsi_length,
        rsi_min=rsi_min,
        rsi_max=rsi_max,
        fast_length=fast_length,
        slow_length=slow_length,
        resistance_years=resistance_years,
        golden_cross_bars=golden_cross_bars,
        min_2y_return=min_2y_return,
        max_2y_return=max_2y_return,
        min_5y_return=min_5y_return,
        max_5y_return=max_5y_return,
        volume_multiple=volume_multiple,
        retest_tolerance=retest_tolerance,
        retest_window=retest_window,
        atr_multiplier=atr_multiplier,
        ut_key_value=ut_key_value,
        ut_atr_period=ut_atr_period,
        ut_use_heikin=ut_use_heikin,
        initial_capital=initial_capital,
        position_pct=position_pct,
        fee_pct=fee_pct,
    )

    try:
        result = run_sleeping_backtest_pipeline(
            mapped=mapped,
            access_token=access_token if need_network else None,
            cache_dir=DAILY_CACHE_DIR,
            config=config,
            start_date=start_date,
            end_date=end_date,
            refresh_cache=refresh_cache,
            storage=STORAGE,
        )
    except UpstoxAuthError as exc:
        clear_session()
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    return {
        **result,
        "missing_symbols": missing,
        "used_cache": not need_network,
        "generated_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds"),
    }


TIMEFRAME_CONFIG: dict[str, tuple[str, int]] = {
    "1m": ("minutes", 1),
    "3m": ("minutes", 3),
    "5m": ("minutes", 5),
    "15m": ("minutes", 15),
    "30m": ("minutes", 30),
    "60m": ("minutes", 60),
    "1D": ("days", 1),
}
HIST_TF_CACHE: dict[tuple[str, str, str, int], list[list[Any]]] = {}


def fetch_candles_for_timeframe(
    instrument_key: str,
    access_token: str,
    timeframe: str,
    lookback_days: int,
    today_date,
) -> list[list[Any]]:
    """Fetch historical + today's intraday candles for an adjustable timeframe."""
    unit, interval = TIMEFRAME_CONFIG[timeframe]
    today_iso = today_date.isoformat()
    cache_key = (instrument_key, timeframe, today_iso, lookback_days)
    with CACHE_LOCK:
        historical_candles = HIST_TF_CACHE.get(cache_key)

    if historical_candles is None:
        end_date = today_date - timedelta(days=1)
        warmup_days = 45 if unit == "days" else 5
        start_date = end_date - timedelta(days=lookback_days + warmup_days)
        max_chunk = 3600 if unit == "days" else (25 if interval <= 15 else 50)
        collected: list[list[Any]] = []
        chunk_end = end_date

        while chunk_end >= start_date:
            chunk_start = max(start_date, chunk_end - timedelta(days=max_chunk))
            url = (
                f"{UPSTOX_HISTORICAL_URL}/{quote(instrument_key, safe='')}"
                f"/{unit}/{interval}/{chunk_end.isoformat()}/{chunk_start.isoformat()}"
            )
            try:
                resp = requests.get(
                    url,
                    headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
                    timeout=30,
                )
            except requests.RequestException:
                resp = None

            if resp is not None and resp.status_code in (401, 403):
                raise HTTPException(status_code=401, detail="Upstox session expired. Please log in again.")
            if resp is not None and resp.ok:
                try:
                    candles = resp.json().get("data", {}).get("candles", []) or []
                    if candles:
                        collected.extend(candles)
                except (ValueError, AttributeError):
                    pass
            chunk_end = chunk_start - timedelta(days=1)

        historical_candles = collected
        with CACHE_LOCK:
            stale = [k for k in HIST_TF_CACHE if k[2] != today_iso]
            for k in stale:
                del HIST_TF_CACHE[k]
            HIST_TF_CACHE[cache_key] = historical_candles

    intraday_candles: list[list[Any]] = []
    intra_interval = interval if unit == "minutes" else 1
    intraday_url = f"{UPSTOX_INTRADAY_URL}/{quote(instrument_key, safe='')}/minutes/{intra_interval}"
    try:
        intra_resp = requests.get(
            intraday_url,
            headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        if intra_resp.status_code in (401, 403):
            raise HTTPException(status_code=401, detail="Upstox session expired. Please log in again.")
        if intra_resp.ok:
            raw_intra = intra_resp.json().get("data", {}).get("candles", []) or []
            if unit == "minutes":
                intraday_candles = raw_intra
            elif raw_intra:
                # Aggregate today's 1m candles chronologically into today's live daily candle.
                ordered = sorted(raw_intra, key=lambda c: c[0])
                intraday_candles = [[
                    f"{today_iso}T09:15:00+05:30",
                    ordered[0][1],
                    max(float(c[2]) for c in ordered),
                    min(float(c[3]) for c in ordered),
                    ordered[-1][4],
                    sum(float(c[5]) for c in ordered),
                    ordered[-1][6] if len(ordered[-1]) > 6 else 0,
                ]]
    except requests.RequestException:
        intraday_candles = []

    return historical_candles + intraday_candles


@app.get("/api/instruments/search")
def search_instruments(
    q: str = Query(default="", max_length=60),
    limit: int = Query(default=12, ge=1, le=30),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Search NSE equity symbols and company names from Upstox's cached instrument master."""
    query_text = q.strip().upper()
    if not query_text:
        return {"results": []}

    names = get_upstox_instrument_names()
    scored: list[tuple[int, str, str]] = []
    for symbol, name in names.items():
        upper_name = name.upper()
        if symbol == query_text:
            rank = 0
        elif symbol.startswith(query_text):
            rank = 1
        elif query_text in symbol:
            rank = 2
        elif upper_name.startswith(query_text):
            rank = 3
        elif query_text in upper_name:
            rank = 4
        else:
            continue
        scored.append((rank, symbol, name))

    scored.sort(key=lambda item: (item[0], len(item[1]), item[1]))
    return {
        "results": [{"symbol": sym, "name": name} for _, sym, name in scored[:limit]],
    }


@app.get("/api/candles")
def get_share_ohlc_candles(
    symbol: str = Query(min_length=1, max_length=40),
    timeframe: str = Query(default="5m"),
    lookback_days: int = Query(default=5, ge=1, le=3650),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Return clean OHLC candles (time, open, high, low, close) for one NSE stock and timeframe."""
    if timeframe not in TIMEFRAME_CONFIG:
        raise HTTPException(
            status_code=422,
            detail=f"timeframe must be one of: {', '.join(TIMEFRAME_CONFIG.keys())}.",
        )
    unit, _interval = TIMEFRAME_CONFIG[timeframe]
    if unit == "minutes" and lookback_days > 90:
        raise HTTPException(status_code=422, detail="Intraday minute lookback is capped at 90 days.")

    access_token = load_access_token()
    if not access_token:
        raise HTTPException(status_code=401, detail="Please log in to Upstox before fetching share data.")

    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise HTTPException(status_code=422, detail="Please enter a stock ticker symbol.")

    instrument_keys = get_upstox_instruments()
    instrument_key = instrument_keys.get(clean_symbol)
    if not instrument_key:
        raise HTTPException(
            status_code=404,
            detail=f"Ticker '{clean_symbol}' was not found in Upstox NSE equity instruments.",
        )

    company_name = get_upstox_instrument_names().get(clean_symbol, clean_symbol)
    tz_ist = ZoneInfo("Asia/Kolkata")
    today = datetime.now(tz_ist).date()
    cutoff_date = today - timedelta(days=lookback_days)

    try:
        raw_candles = fetch_candles_for_timeframe(
            instrument_key,
            access_token,
            timeframe,
            lookback_days,
            today,
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            clear_session()
        raise

    frame = normalize_candles_series(raw_candles)
    rows: list[dict[str, Any]] = []
    if not frame.empty:
        ts_series = frame["timestamp"]
        if ts_series.dt.tz is not None:
            local_ts = ts_series.dt.tz_convert(tz_ist)
        else:
            local_ts = ts_series
        frame = frame.assign(local_ts=local_ts)
        frame = frame[frame["local_ts"].dt.date >= cutoff_date].reset_index(drop=True)
        time_fmt = "%Y-%m-%d %H:%M" if unit == "minutes" else "%Y-%m-%d"
        rows = [
            {
                "time": item.local_ts.strftime(time_fmt),
                "open": round(float(item.open), 2),
                "high": round(float(item.high), 2),
                "low": round(float(item.low), 2),
                "close": round(float(item.close), 2),
            }
            for item in frame.itertuples(index=False)
        ]

    return {
        "symbol": clean_symbol,
        "company": company_name,
        "timeframe": timeframe,
        "lookback_days": lookback_days,
        "count": len(rows),
        "first_time": rows[0]["time"] if rows else None,
        "last_time": rows[-1]["time"] if rows else None,
        "candles": rows,
        "generated_at": datetime.now(tz_ist).isoformat(timespec="seconds"),
    }


@app.get("/api/strategy/ut-bot-tsl")
def ut_bot_tsl_strategy(
    symbols: str = Query(default="BEML", min_length=1, max_length=1500),
    timeframe: str = Query(default="1m"),
    lookback_days: int = Query(default=10, ge=1, le=730),
    key_value: float = Query(default=6.0, ge=0.1, le=30.0),
    atr_period: int = Query(default=2, ge=1, le=100),
    target_pts: float = Query(default=8.0, ge=0.5, le=5000.0),
    initial_sl_pts: float = Query(default=4.0, ge=0.5, le=5000.0),
    trail_step_pts: float = Query(default=3.0, ge=0.5, le=5000.0),
    trail_shift_pts: float = Query(default=1.0, ge=0.1, le=5000.0),
    qty: int = Query(default=1, ge=1, le=100000),
    initial_capital: float = Query(default=100000.0, ge=1000.0, le=100000000.0),
    fee_pct: float = Query(default=0.0, ge=0.0, le=5.0),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Run the Long & Short UT Bot + Stepped Points Trailing SL strategy on an adjustable timeframe."""
    if timeframe not in TIMEFRAME_CONFIG:
        raise HTTPException(
            status_code=422,
            detail=f"timeframe must be one of: {', '.join(TIMEFRAME_CONFIG.keys())}.",
        )
    unit, _interval = TIMEFRAME_CONFIG[timeframe]
    if unit == "minutes" and lookback_days > 90:
        raise HTTPException(status_code=422, detail="Intraday minute lookback is capped at 90 days.")

    access_token = load_access_token()
    if not access_token:
        raise HTTPException(status_code=401, detail="Please log in to Upstox before running this strategy.")

    instrument_keys = get_upstox_instruments()
    requested = [sym.strip().upper() for sym in symbols.split(",") if sym.strip()]
    unique_tickers = list(dict.fromkeys(requested))[:30]
    mapped = [
        (ticker, ticker, instrument_keys[ticker])
        for ticker in unique_tickers
        if ticker in instrument_keys
    ]
    missing = [ticker for ticker in unique_tickers if ticker not in instrument_keys]
    if not mapped:
        raise HTTPException(status_code=400, detail="No valid NSE equity tickers matched Upstox instruments.")

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    start_date = today - timedelta(days=lookback_days)
    start_ts = pd.Timestamp(start_date)

    stock_candles: dict[str, tuple[str, list[list[Any]]]] = {}
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {
                pool.submit(
                    fetch_candles_for_timeframe,
                    key,
                    access_token,
                    timeframe,
                    lookback_days,
                    today,
                ): (ticker, company)
                for ticker, company, key in mapped
            }
            for future in as_completed(futures):
                ticker, company = futures[future]
                stock_candles[ticker] = (company, future.result())
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            clear_session()
        raise

    config = UtBotTslConfig(
        key_value=key_value,
        atr_period=atr_period,
        target_pts=target_pts,
        initial_sl_pts=initial_sl_pts,
        trail_step_pts=trail_step_pts,
        trail_shift_pts=trail_shift_pts,
        qty=qty,
        initial_capital=initial_capital,
        fee_pct=fee_pct,
    )
    result = evaluate_ut_bot_tsl_portfolio(
        stock_candles=stock_candles,
        config=config,
        start_ts=start_ts,
        is_intraday=(unit == "minutes"),
    )
    return {
        **result,
        "timeframe": timeframe,
        "lookback_days": lookback_days,
        "missing_symbols": missing,
        "generated_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds"),
    }


class PaperStartRequest(BaseModel):
    symbols: str = Field(default="BEML", min_length=1, max_length=1500)
    timeframe: str = Field(default="1m")
    key_value: float = Field(default=6.0, ge=0.1, le=30.0)
    atr_period: int = Field(default=2, ge=1, le=100)
    target_pts: float = Field(default=8.0, ge=0.5, le=5000.0)
    initial_sl_pts: float = Field(default=4.0, ge=0.5, le=5000.0)
    trail_step_pts: float = Field(default=3.0, ge=0.5, le=5000.0)
    trail_shift_pts: float = Field(default=1.0, ge=0.1, le=5000.0)
    qty: int = Field(default=1, ge=1, le=100000)
    initial_capital: float = Field(default=100000.0, ge=1000.0, le=100000000.0)
    fee_pct: float = Field(default=0.0, ge=0.0, le=5.0)
    market_hours_only: bool = True


def run_paper_tick(replay_unprocessed: bool = False, raise_on_auth: bool = True) -> dict[str, Any]:
    """Fetch fresh candles for paper symbols and advance the paper trading engine."""
    with PAPER_TICK_LOCK:
        snap = PAPER_ENGINE.get_snapshot()
        access_token = load_access_token()
        if not access_token:
            msg = "Please log in to Upstox to evaluate live paper trades."
            PAPER_ENGINE.set_error(msg)
            if raise_on_auth:
                raise HTTPException(status_code=401, detail=msg)
            return PAPER_ENGINE.get_snapshot()

        timeframe = snap["timeframe"]
        if timeframe not in TIMEFRAME_CONFIG:
            timeframe = "1m"

        instrument_keys = get_upstox_instruments()
        active_symbols = list(dict.fromkeys(snap["symbols"] + [p["symbol"] for p in snap["open_positions"]]))[:30]
        mapped = [(sym, instrument_keys[sym]) for sym in active_symbols if sym in instrument_keys]
        if not mapped:
            msg = "No valid NSE equity tickers matched Upstox instruments for paper trading."
            PAPER_ENGINE.set_error(msg)
            if raise_on_auth:
                raise HTTPException(status_code=400, detail=msg)
            return PAPER_ENGINE.get_snapshot()

        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        lookback_days = 60 if timeframe == "1D" else 15
        candles_by_symbol: dict[str, list[list[Any]]] = {}
        try:
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = {
                    pool.submit(
                        fetch_candles_for_timeframe,
                        key,
                        access_token,
                        timeframe,
                        lookback_days,
                        today,
                    ): sym
                    for sym, key in mapped
                }
                for future in as_completed(futures):
                    sym = futures[future]
                    candles_by_symbol[sym] = future.result()
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                clear_session()
                PAPER_ENGINE.set_error(exc.detail)
            if raise_on_auth:
                raise
            return PAPER_ENGINE.get_snapshot()

        return PAPER_ENGINE.process_candles(
            candles_by_symbol=candles_by_symbol,
            now_ist=datetime.now(ZoneInfo("Asia/Kolkata")),
            replay_unprocessed=replay_unprocessed,
        )


@app.get("/api/strategy/ut-bot-tsl/paper")
def get_ut_bot_tsl_paper(_: None = Depends(require_workspace_access)) -> dict[str, Any]:
    """Return current live paper trading portfolio, positions, and order log."""
    return PAPER_ENGINE.get_snapshot()


@app.post("/api/strategy/ut-bot-tsl/paper/start")
def start_ut_bot_tsl_paper(
    payload: PaperStartRequest,
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Start or update live paper trading for UT Bot Stepped TSL."""
    if payload.timeframe not in TIMEFRAME_CONFIG:
        raise HTTPException(
            status_code=422,
            detail=f"timeframe must be one of: {', '.join(TIMEFRAME_CONFIG.keys())}.",
        )
    access_token = load_access_token()
    if not access_token:
        raise HTTPException(status_code=401, detail="Please log in to Upstox before starting paper trading.")

    symbols = [s.strip().upper() for s in payload.symbols.split(",") if s.strip()]
    if not symbols:
        raise HTTPException(status_code=422, detail="Provide at least one stock symbol.")

    instrument_keys = get_upstox_instruments()
    unique_symbols = list(dict.fromkeys(symbols))[:30]
    valid_symbols = [s for s in unique_symbols if s in instrument_keys]
    missing_symbols = [s for s in unique_symbols if s not in instrument_keys]
    if not valid_symbols:
        raise HTTPException(status_code=400, detail="No valid NSE equity tickers matched Upstox instruments.")

    config = UtBotTslConfig(
        key_value=payload.key_value,
        atr_period=payload.atr_period,
        target_pts=payload.target_pts,
        initial_sl_pts=payload.initial_sl_pts,
        trail_step_pts=payload.trail_step_pts,
        trail_shift_pts=payload.trail_shift_pts,
        qty=payload.qty,
        initial_capital=payload.initial_capital,
        fee_pct=payload.fee_pct,
    )
    PAPER_ENGINE.start(
        symbols=valid_symbols,
        timeframe=payload.timeframe,
        config=config,
        market_hours_only=payload.market_hours_only,
        missing_symbols=missing_symbols,
    )
    return run_paper_tick(replay_unprocessed=False, raise_on_auth=True)


@app.post("/api/strategy/ut-bot-tsl/paper/stop")
def stop_ut_bot_tsl_paper(_: None = Depends(require_workspace_access)) -> dict[str, Any]:
    """Pause live paper trading execution."""
    return PAPER_ENGINE.stop()


@app.post("/api/strategy/ut-bot-tsl/paper/tick")
def tick_ut_bot_tsl_paper(
    replay: bool = Query(default=False),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Poll latest Upstox candles and execute any newly confirmed paper orders."""
    snap = PAPER_ENGINE.get_snapshot()
    if not snap["enabled"] and not replay:
        return snap
    return run_paper_tick(replay_unprocessed=replay, raise_on_auth=True)


@app.post("/api/strategy/ut-bot-tsl/paper/close")
def close_ut_bot_tsl_paper_position(
    symbol: str = Query(min_length=1, max_length=40),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Manually square off an open paper position at its latest market price."""
    try:
        return PAPER_ENGINE.manual_close_position(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/strategy/ut-bot-tsl/paper/reset")
def reset_ut_bot_tsl_paper(
    initial_capital: float | None = Query(default=None, ge=1000.0, le=100000000.0),
    _: None = Depends(require_workspace_access),
) -> dict[str, Any]:
    """Reset paper trading positions, trade history, and P&L."""
    return PAPER_ENGINE.reset(initial_capital=initial_capital)


@app.api_route("/api/cron/paper-tick", methods=["GET", "POST"])
def cron_paper_tick(request: Request, secret: str = Query(default="")) -> dict[str, Any]:
    """External keep-alive / cron endpoint to keep free cloud hosts awake and tick paper orders."""
    expected = CRON_SECRET or APP_ACCESS_KEY
    if expected:
        auth_header = request.headers.get("Authorization", "")
        bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
        provided = (
            request.headers.get("X-Cron-Secret", "").strip()
            or request.headers.get("X-Access-Key", "").strip()
            or bearer
            or secret.strip()
        )
        if not provided or not hmac.compare_digest(provided, expected):
            raise HTTPException(status_code=401, detail="Invalid cron secret or workspace access key.")

    snap = PAPER_ENGINE.get_snapshot()
    if not snap["enabled"]:
        return {"status": "idle", "paper_enabled": False}
    updated = run_paper_tick(replay_unprocessed=False, raise_on_auth=False)
    return {
        "status": "ticked",
        "paper_enabled": updated["enabled"],
        "last_tick_at": updated["last_tick_at"],
        "open_positions": len(updated["open_positions"]),
        "overall_net_pnl": updated["summary"]["overall_net_pnl"],
    }


@app.post("/api/logout")
def logout(_: None = Depends(require_workspace_access)) -> dict[str, bool]:
    clear_session()
    if PAPER_ENGINE.get_snapshot()["enabled"]:
        PAPER_ENGINE.stop()
    with CACHE_LOCK:
        HIST_MINUTE_CACHE.clear()
        HIST_TF_CACHE.clear()
    return {"logged_out": True}


FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
if SERVE_STATIC_FRONTEND and (FRONTEND_DIST / "index.html").exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (FRONTEND_DIST / full_path).resolve()
        dist_root = FRONTEND_DIST.resolve()
        if full_path and candidate.is_file() and dist_root in candidate.parents:
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
