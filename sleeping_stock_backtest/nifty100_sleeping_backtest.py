"""CLI backtester for the Pine Script 'Long-Term Sleeping Stock Breakout + Retest' on Nifty 100.

Usage:
    backend\\.venv\\Scripts\\python.exe sleeping_stock_backtest\\nifty100_sleeping_backtest.py
    backend\\.venv\\Scripts\\python.exe sleeping_stock_backtest\\nifty100_sleeping_backtest.py --years 3 --fee-pct 0.1
    backend\\.venv\\Scripts\\python.exe sleeping_stock_backtest\\nifty100_sleeping_backtest.py --symbols RELIANCE,TCS,INFY

Auth:
    Uses the saved Upstox token from backend/.data/upstox_session.json if valid,
    or falls back to credentials.txt browser OAuth (same as nifty100_sma_scanner.py).
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import gzip
from io import BytesIO
import json
import os
from pathlib import Path
import sys

import pandas as pd
import requests

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
BACKEND_DIR = ROOT_DIR / "backend"
for _path in (ROOT_DIR, BACKEND_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from app.sleeping_stock_strategy import (  # noqa: E402
    StrategyConfig,
    UpstoxAuthError,
    VALID_STRATEGY_MODES,
    all_stocks_cached,
    compute_warmup_start,
    run_sleeping_backtest_pipeline,
)
from nifty100_sma_scanner import (  # noqa: E402
    NIFTY100_CSV_URL,
    UPSTOX_INSTRUMENTS_URL,
    get_access_token,
    load_credentials,
)

SESSION_FILE = BACKEND_DIR / ".data" / "upstox_session.json"
CACHE_DIR = BACKEND_DIR / ".data" / "daily_cache"
OUTPUT_DIR = SCRIPT_DIR / "outputs"
IST = timezone(timedelta(hours=5, minutes=30))
PROFILE_URL = "https://api.upstox.com/v2/user/profile"


def load_saved_token() -> str | None:
    """Read access token stored by the FastAPI dashboard if available."""
    if not SESSION_FILE.exists():
        return None
    try:
        data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        token = data.get("access_token")
        return token if isinstance(token, str) and token.strip() else None
    except (OSError, json.JSONDecodeError):
        return None


def is_token_valid(access_token: str) -> bool:
    """Verify an Upstox access token against the profile endpoint."""
    try:
        response = requests.get(
            PROFILE_URL,
            headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        return response.ok
    except requests.RequestException:
        return False


def resolve_access_token(explicit_token: str | None) -> str:
    """Obtain a working Upstox token from CLI arg, saved session, or credentials.txt."""
    if explicit_token:
        return explicit_token.strip()

    saved = load_saved_token()
    if saved and is_token_valid(saved):
        print("Using valid Upstox session from backend/.data/upstox_session.json.")
        return saved
    if saved:
        print("Saved Upstox session expired; checking credentials.txt for fresh login...")

    cred_path = ROOT_DIR / "credentials.txt"
    if cred_path.exists():
        api_key, api_secret, redirect_uri = load_credentials()
        token = get_access_token(api_key, api_secret, redirect_uri)
        SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SESSION_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"access_token": token}), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(SESSION_FILE)
        return token

    raise RuntimeError(
        "No valid Upstox access token found. Either log in via the dashboard first "
        "(saved to backend/.data/upstox_session.json), create credentials.txt beside "
        "nifty100_sma_scanner.py, or pass --token <ACCESS_TOKEN>."
    )


def download_nifty100() -> pd.DataFrame:
    """Download the latest Nifty 100 constituent symbols and company names from NSE."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept": "text/csv,*/*",
        "Referer": "https://www.niftyindices.com/",
    }
    response = requests.get(NIFTY100_CSV_URL, headers=headers, timeout=30)
    response.raise_for_status()
    constituents = pd.read_csv(BytesIO(response.content))
    lower_names = {str(col).strip().lower(): col for col in constituents.columns}
    symbol_col = next((lower_names[k] for k in ("symbol", "company symbol") if k in lower_names), None)
    company_col = next((lower_names[k] for k in ("company name", "company", "name") if k in lower_names), None)
    if symbol_col is None:
        raise ValueError(f"Could not find Symbol column in Nifty 100 CSV: {list(constituents.columns)}")
    if company_col is None:
        constituents["Company"] = constituents[symbol_col]
        company_col = "Company"

    frame = constituents[[symbol_col, company_col]].copy()
    frame.columns = ["symbol", "company"]
    frame["symbol"] = frame["symbol"].astype(str).str.strip().str.upper()
    frame["company"] = frame["company"].astype(str).str.strip()
    return frame.drop_duplicates("symbol").reset_index(drop=True)


def fetch_instrument_map() -> dict[str, str]:
    """Download Upstox NSE equity master mapping trading_symbol -> instrument_key."""
    response = requests.get(UPSTOX_INSTRUMENTS_URL, timeout=60)
    response.raise_for_status()
    instruments = json.loads(gzip.decompress(response.content).decode("utf-8"))
    return {
        item["trading_symbol"].upper(): item["instrument_key"]
        for item in instruments
        if item.get("segment") == "NSE_EQ"
        and item.get("instrument_type") == "EQ"
        and item.get("trading_symbol")
        and item.get("instrument_key")
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backtest 'Long-Term Sleeping Stock Breakout + Retest' on Nifty 100."
    )
    parser.add_argument(
        "--strategy-mode",
        type=str,
        default="sleeping_stock",
        choices=VALID_STRATEGY_MODES,
        help="Backtest mode: sleeping_stock, ut_bot, or sleeping_ut_bot (default: sleeping_stock).",
    )
    parser.add_argument("--years", type=float, default=2.0, help="Backtest duration in years (default: 2.0).")
    parser.add_argument("--start-date", type=str, default=None, help="Optional explicit backtest start YYYY-MM-DD.")
    parser.add_argument("--end-date", type=str, default=None, help="Optional explicit backtest end YYYY-MM-DD.")
    parser.add_argument("--symbols", type=str, default=None, help="Optional comma-separated subset of NSE symbols.")
    parser.add_argument("--max-stocks", type=int, default=100, help="Max Nifty 100 stocks to evaluate (default: 100).")
    parser.add_argument("--capital", type=float, default=100000.0, help="Initial portfolio capital (default: 100000).")
    parser.add_argument("--position-pct", type=float, default=10.0, help="Percent of equity per trade (default: 10).")
    parser.add_argument("--fee-pct", type=float, default=0.0, help="One-way brokerage/tax/slippage %% (default: 0.0).")
    parser.add_argument("--rsi-length", type=int, default=14, help="RSI length (default: 14).")
    parser.add_argument("--rsi-min", type=float, default=65.0, help="Minimum RSI (default: 65).")
    parser.add_argument("--rsi-max", type=float, default=70.0, help="Maximum RSI (default: 70).")
    parser.add_argument("--fast-length", type=int, default=50, help="Fast DMA length (default: 50).")
    parser.add_argument("--slow-length", type=int, default=200, help="Slow DMA length (default: 200).")
    parser.add_argument("--golden-cross-bars", type=int, default=60, help="Golden cross lookback days (default: 60).")
    parser.add_argument("--resistance-years", type=int, default=3, help="Resistance lookback years (default: 3).")
    parser.add_argument("--retest-window", type=int, default=20, help="Max days to wait for retest (default: 20).")
    parser.add_argument("--retest-tolerance", type=float, default=2.0, help="Retest tolerance %% (default: 2.0).")
    parser.add_argument("--atr-mult", type=float, default=2.0, help="ATR stop-loss multiplier (default: 2.0).")
    parser.add_argument("--ut-key-value", type=float, default=1.0, help="UT Bot Key Value sensitivity 'a' (default: 1.0).")
    parser.add_argument("--ut-atr-period", type=int, default=10, help="UT Bot ATR Period 'c' (default: 10).")
    parser.add_argument("--ut-heikin", action="store_true", help="Use Heikin Ashi close for UT Bot signals.")
    parser.add_argument("--token", type=str, default=None, help="Optional Upstox access token override.")
    parser.add_argument("--refresh-cache", action="store_true", help="Ignore cached candles and re-fetch from Upstox.")
    parser.add_argument(
        "--output-prefix",
        type=str,
        default="sleeping_backtest",
        help="CSV filename prefix in sleeping_stock_backtest/outputs/.",
    )
    return parser.parse_args()


def format_inr(amount: float) -> str:
    sign = "-" if amount < 0 else ""
    return f"{sign}INR {abs(amount):,.2f}"


def main() -> int:
    args = parse_args()
    if args.years < 2.0 and args.start_date is None:
        print("Note: --years is below 2.0; proceeding with requested duration.", file=sys.stderr)

    today_ist = datetime.now(IST).date()
    end_date = date.fromisoformat(args.end_date) if args.end_date else (today_ist - timedelta(days=1))
    start_date = (
        date.fromisoformat(args.start_date)
        if args.start_date
        else (end_date - timedelta(days=round(args.years * 365.25)))
    )
    if start_date >= end_date:
        raise ValueError(f"start-date ({start_date}) must be before end-date ({end_date}).")

    if args.fast_length >= args.slow_length:
        raise ValueError(f"--fast-length ({args.fast_length}) must be smaller than --slow-length ({args.slow_length}).")

    history_from_date = compute_warmup_start(
        start_date, args.resistance_years, args.strategy_mode, args.ut_atr_period
    )
    config = StrategyConfig(
        strategy_mode=args.strategy_mode,
        rsi_length=args.rsi_length,
        rsi_min=args.rsi_min,
        rsi_max=args.rsi_max,
        fast_length=args.fast_length,
        slow_length=args.slow_length,
        resistance_years=args.resistance_years,
        golden_cross_bars=args.golden_cross_bars,
        retest_tolerance=args.retest_tolerance,
        retest_window=args.retest_window,
        atr_multiplier=args.atr_mult,
        ut_key_value=args.ut_key_value,
        ut_atr_period=args.ut_atr_period,
        ut_use_heikin=args.ut_heikin,
        initial_capital=args.capital,
        position_pct=args.position_pct,
        fee_pct=args.fee_pct,
    )

    print("Downloading Nifty 100 constituents and Upstox NSE instrument keys...")
    constituents = download_nifty100()
    if args.symbols:
        wanted = {s.strip().upper() for s in args.symbols.split(",") if s.strip()}
        constituents = constituents[constituents["symbol"].isin(wanted)].reset_index(drop=True)
    else:
        constituents = constituents.head(args.max_stocks)

    instrument_map = fetch_instrument_map()
    mapped: list[tuple[str, str, str]] = [
        (row.symbol, row.company, instrument_map[row.symbol])
        for row in constituents.itertuples(index=False)
        if row.symbol in instrument_map
    ]
    if not mapped:
        raise RuntimeError("No Nifty 100 symbols matched Upstox NSE_EQ equity instruments.")

    symbols_only = [sym for sym, _, _ in mapped]
    need_network = args.refresh_cache or not all_stocks_cached(symbols_only, CACHE_DIR, history_from_date, end_date)
    token: str | None = None
    if need_network:
        token = resolve_access_token(args.token)
    else:
        print("Using cached daily candles from backend/.data/daily_cache/ (pass --refresh-cache to update).")

    print(
        f"Loading daily history ({history_from_date} to {end_date}) for {len(mapped)} stocks "
        f"[backtest window: {start_date} to {end_date}]..."
    )

    def log_progress(done: int, total: int) -> None:
        if done % 20 == 0 or done == total:
            print(f"  Loaded {done}/{total} stocks...")

    result = run_sleeping_backtest_pipeline(
        mapped=mapped,
        access_token=token,
        cache_dir=CACHE_DIR,
        config=config,
        start_date=start_date,
        end_date=end_date,
        refresh_cache=args.refresh_cache,
        progress_callback=log_progress,
    )

    summary = result["summary"]
    aggregate_funnel = result["funnel"]
    insufficient_history = result["insufficient_history_symbols"]

    trade_cols = [
        "symbol", "company", "status", "breakout_date", "entry_date", "entry_price",
        "exit_date", "exit_price", "exit_reason", "shares", "allocated_capital",
        "gross_pnl", "fees", "net_pnl", "return_pct", "holding_days",
        "initial_stop", "breakout_level", "retest_low",
    ]
    equity_cols = [
        "date", "cash", "open_positions_value", "total_equity",
        "open_positions", "net_pnl", "return_pct",
    ]
    trades_df = pd.DataFrame(result["trades"], columns=trade_cols)
    equity_df = pd.DataFrame(result["equity_curve"], columns=equity_cols)
    stocks_df = pd.DataFrame(result["stocks"])

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = OUTPUT_DIR / f"{args.output_prefix}_summary.csv"
    trades_path = OUTPUT_DIR / f"{args.output_prefix}_trades.csv"
    stocks_path = OUTPUT_DIR / f"{args.output_prefix}_stocks.csv"
    equity_path = OUTPUT_DIR / f"{args.output_prefix}_equity.csv"

    pd.DataFrame([summary]).to_csv(summary_path, index=False)
    trades_df.to_csv(trades_path, index=False)
    stocks_df.to_csv(stocks_path, index=False)
    equity_df.to_csv(equity_path, index=False)

    print("\n" + "=" * 72)
    print("NIFTY 100 BACKTEST REPORT: Long-Term Sleeping Stock Breakout + Retest")
    print("=" * 72)
    print(f"Backtest Window     : {summary['start_date']} to {summary['end_date']}")
    print(f"Stocks Evaluated    : {summary['stocks_evaluated']} (Insufficient <5Y history: {len(insufficient_history)})")
    print(f"Starting Capital    : {format_inr(summary['initial_capital'])}")
    print(f"Final Portfolio Val : {format_inr(summary['final_equity'])}")
    print(f"OVERALL NET P&L     : {format_inr(summary['overall_net_pnl'])} ({summary['overall_return_pct']:+.2f}%)")
    print(f"  - Realized P&L    : {format_inr(summary['realized_pnl'])}")
    print(f"  - Unrealized P&L  : {format_inr(summary['unrealized_pnl'])}")
    print(f"  - Total Fees      : {format_inr(summary['total_fees'])}")
    print(f"CAGR                : {summary['cagr_pct']:.2f}%")
    print(f"Max Drawdown        : {summary['max_drawdown_pct']:.2f}% ({format_inr(summary['max_drawdown_amount'])})")
    print("-" * 72)
    print(
        f"Trades              : {summary['total_trades']} total "
        f"({summary['closed_trades']} closed, {summary['open_trades']} open)"
    )
    print(
        f"Win / Loss          : {summary['winning_trades']}W / {summary['losing_trades']}L "
        f"(Win Rate: {summary['win_rate_pct']:.2f}%, Profit Factor: {summary['profit_factor']})"
    )
    print(
        f"Avg Closed Trade    : {format_inr(summary['avg_closed_trade_pnl'])} | "
        f"Avg Holding: {summary['avg_holding_days']} days"
    )
    if summary["skipped_no_cash"] > 0:
        print(f"Skipped (No Cash)   : {summary['skipped_no_cash']} entries")
    print("-" * 72)
    print("Signal Funnel (Total Stock-Days Across All Symbols in Window):")
    print(
        f"  Bars: {aggregate_funnel['bars_evaluated']:,} | "
        f"Sleeping(2Y/5Y): {aggregate_funnel['sleeping_bars']:,} | "
        f"Trend(GC<=60d): {aggregate_funnel['trend_ok_bars']:,} | "
        f"RSI[{config.rsi_min:g}-{config.rsi_max:g}]: {aggregate_funnel['momentum_ok_bars']:,}"
    )
    print(
        f"  Breakout Signals: {aggregate_funnel['breakout_signals']} | "
        f"Retest Touches: {aggregate_funnel['retest_touches']} | "
        f"Retest Entries: {aggregate_funnel['retest_entries']}"
    )

    if not trades_df.empty:
        print("\nTrades Executed:")
        cols = [
            "symbol", "status", "entry_date", "entry_price",
            "exit_date", "exit_price", "exit_reason", "net_pnl", "return_pct",
        ]
        print(trades_df[cols].to_string(index=False))
    else:
        print("\nNo trades triggered under the current Pine Script filters in this window.")

    print("\nSaved CSV files:")
    print(f"  Summary : {summary_path}")
    print(f"  Trades  : {trades_path}")
    print(f"  Stocks  : {stocks_path}")
    print(f"  Equity  : {equity_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (requests.RequestException, OSError, ValueError, RuntimeError, TimeoutError, UpstoxAuthError) as exc:
        print(f"\nBacktest stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
