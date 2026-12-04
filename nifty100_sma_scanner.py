"""Scan Nifty 100 stocks for daily SMA 6 / SMA 30 crossovers.

Before running:
  1. Install dependencies: pip install pandas requests
  2. Create credentials.txt beside this script with:
       api_key=YOUR_UPSTOX_API_KEY
       api_secret=YOUR_UPSTOX_API_SECRET
       redirect_uri=http://localhost:8000/callback
  3. Register that exact redirect URI in your Upstox app.

The script opens Upstox login, receives the one-time authorization code on
localhost, exchanges it for an access token, and then runs the scan.
"""

from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse, quote
import gzip
import json
import secrets
import sys
import threading
import webbrowser
from pathlib import Path

import pandas as pd
import requests


# The exact redirect URI must match the one saved in the Upstox Developer app.
DEFAULT_REDIRECT_URI = "http://localhost:8000/callback"
NIFTY100_CSV_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv"
UPSTOX_INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
UPSTOX_AUTHORIZE_URL = "https://api.upstox.com/v2/login/authorization/dialog"
UPSTOX_TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
UPSTOX_HISTORICAL_URL = "https://api.upstox.com/v3/historical-candle"


def load_credentials():
    """Read API key and secret from a simple key=value credentials file."""
    path = Path(__file__).with_name("credentials.txt")
    if not path.exists():
        raise FileNotFoundError(
            f"Create {path.name} beside this script with api_key=... and api_secret=..."
        )

    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip().lower()] = value.strip()

    api_key = values.get("api_key") or values.get("client_id")
    api_secret = values.get("api_secret") or values.get("client_secret")
    redirect_uri = values.get("redirect_uri", DEFAULT_REDIRECT_URI)
    if not api_key or not api_secret:
        raise ValueError("credentials.txt must contain api_key=... and api_secret=...")
    if redirect_uri != DEFAULT_REDIRECT_URI:
        print(f"Using redirect URI from credentials.txt: {redirect_uri}")
    return api_key, api_secret, redirect_uri


def get_access_token(api_key, api_secret, redirect_uri):
    """Sign in via browser, receive the OAuth code, and exchange it for a token."""
    parsed = urlparse(redirect_uri)
    if parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1"):
        raise ValueError("This beginner-friendly callback listener requires a localhost http redirect URI.")

    expected_state = secrets.token_urlsafe(24)
    callback_result = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            request_url = urlparse(self.path)
            query = parse_qs(request_url.query)
            if request_url.path != (parsed.path or "/"):
                self.send_error(404, "Callback path did not match")
                return
            if query.get("state", [None])[0] != expected_state:
                callback_result["error"] = "State check failed. Please run the script again."
                body = b"Login could not be verified. Return to the scanner window."
                self.send_response(400)
            elif query.get("error"):
                callback_result["error"] = query["error"][0]
                body = b"Upstox login was not completed. Return to the scanner window."
                self.send_response(400)
            else:
                callback_result["code"] = query.get("code", [None])[0]
                body = b"Upstox login received. You can close this browser tab and return to the scanner."
                self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            # Avoid printing the callback URL, which contains the one-time code.
            pass

    host = parsed.hostname
    port = parsed.port or 80
    try:
        server = HTTPServer((host, port), CallbackHandler)
    except OSError as exc:
        raise RuntimeError(f"Could not start callback listener at {redirect_uri}: {exc}") from exc
    server.timeout = 300

    login_url = UPSTOX_AUTHORIZE_URL + "?" + urlencode({
        "response_type": "code",
        "client_id": api_key,
        "redirect_uri": redirect_uri,
        "state": expected_state,
    })
    print("Opening Upstox login in your browser. Complete the login within 5 minutes...")
    if not webbrowser.open(login_url):
        print("Could not open a browser automatically. Open this login URL:")
        print(login_url)

    server.handle_request()
    server.server_close()
    if callback_result.get("error"):
        raise RuntimeError(f"Upstox login failed: {callback_result['error']}")
    auth_code = callback_result.get("code")
    if not auth_code:
        raise TimeoutError("No Upstox callback received within 5 minutes. Run the script again.")

    response = requests.post(
        UPSTOX_TOKEN_URL,
        headers={"accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
        data={
            "code": auth_code,
            "client_id": api_key,
            "client_secret": api_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise RuntimeError(f"Upstox did not return an access token: {payload}")
    return access_token


def download_nifty100():
    """Download the latest constituent list from the official NSE archive."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept": "text/csv,*/*",
        "Referer": "https://www.niftyindices.com/",
    }
    response = requests.get(NIFTY100_CSV_URL, headers=headers, timeout=30)
    response.raise_for_status()
    from io import BytesIO
    constituents = pd.read_csv(BytesIO(response.content))
    # NSE's current file uses Symbol and Company Name; tolerate common variants.
    lower_names = {str(column).strip().lower(): column for column in constituents.columns}
    symbol_column = next((lower_names[k] for k in ("symbol", "company symbol") if k in lower_names), None)
    company_column = next((lower_names[k] for k in ("company name", "company", "name") if k in lower_names), None)
    if symbol_column is None:
        raise ValueError(f"Could not find a Symbol column in NSE CSV. Columns: {list(constituents.columns)}")
    if company_column is None:
        constituents["Company"] = constituents[symbol_column]
        company_column = "Company"
    constituents = constituents[[symbol_column, company_column]].copy()
    constituents.columns = ["Symbol", "Company"]
    constituents["Symbol"] = constituents["Symbol"].astype(str).str.strip().str.upper()
    constituents["Company"] = constituents["Company"].astype(str).str.strip()
    return constituents.drop_duplicates(subset="Symbol").reset_index(drop=True)


def map_instruments(constituents):
    """Map NSE symbols to Upstox's stable instrument_key values."""
    response = requests.get(UPSTOX_INSTRUMENTS_URL, timeout=60)
    response.raise_for_status()
    instruments = json.loads(gzip.decompress(response.content).decode("utf-8"))
    wanted = set(constituents["Symbol"])
    mapping = {}
    for item in instruments:
        if (item.get("segment") == "NSE_EQ"
                and item.get("instrument_type") == "EQ"
                and item.get("trading_symbol", "").upper() in wanted):
            mapping[item["trading_symbol"].upper()] = item["instrument_key"]
    return mapping


def fetch_daily_candles(session, instrument_key, from_date, to_date):
    """Fetch daily candles from Upstox Historical Candle Data V3."""
    encoded_key = quote(instrument_key, safe="")
    url = f"{UPSTOX_HISTORICAL_URL}/{encoded_key}/days/1/{to_date}/{from_date}"
    response = session.get(url, timeout=30)
    response.raise_for_status()
    candles = response.json().get("data", {}).get("candles", [])
    if not candles:
        return pd.DataFrame(columns=["Date", "Close"])
    frame = pd.DataFrame(candles, columns=["DateTime", "Open", "High", "Low", "Close", "Volume", "OpenInterest"])
    frame["Date"] = pd.to_datetime(frame["DateTime"]).dt.date
    frame = frame.sort_values("Date").drop_duplicates("Date")
    return frame[["Date", "Close"]].copy()


def find_crossovers(candles):
    """Return every crossover in the fetched history with its SMA values."""
    if len(candles) < 31:
        return []
    data = candles.copy()
    data["SMA 6"] = data["Close"].rolling(window=6).mean()
    data["SMA 30"] = data["Close"].rolling(window=30).mean()
    difference = data["SMA 6"] - data["SMA 30"]
    previous_difference = difference.shift(1)
    bullish = (previous_difference <= 0) & (difference > 0)
    bearish = (previous_difference >= 0) & (difference < 0)
    rows = []
    for index in data.index[bullish | bearish]:
        row = data.loc[index]
        rows.append({
            "Crossover Date": row["Date"],
            "Signal Type": "Bullish Crossover" if bullish.loc[index] else "Bearish Crossover",
            "Close": round(float(row["Close"]), 2),
            "SMA 6": round(float(row["SMA 6"]), 2),
            "SMA 30": round(float(row["SMA 30"]), 2),
        })
    return rows


def run_scanner():
    api_key, api_secret, redirect_uri = load_credentials()
    access_token = get_access_token(api_key, api_secret, redirect_uri)
    constituents = download_nifty100()
    print(f"Downloaded {len(constituents)} Nifty 100 constituents.")
    instrument_map = map_instruments(constituents)
    missing = sorted(set(constituents["Symbol"]) - set(instrument_map))
    if missing:
        print(f"Note: No Upstox NSE equity instrument found for {len(missing)} symbols: {', '.join(missing)}")

    session = requests.Session()
    session.headers.update({"Accept": "application/json", "Authorization": f"Bearer {access_token}"})

    # The current day's daily candle may still be forming. End at yesterday.
    today_ist = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    to_date = today_ist - timedelta(days=1)
    from_date = to_date - timedelta(days=365)
    company_by_symbol = dict(zip(constituents["Symbol"], constituents["Company"]))
    results = []
    symbols = list(instrument_map.items())
    for number, (symbol, instrument_key) in enumerate(symbols, start=1):
        try:
            candles = fetch_daily_candles(session, instrument_key, from_date, to_date)
            crossovers = find_crossovers(candles)
            if crossovers:
                latest = max(crossovers, key=lambda item: item["Crossover Date"])
                results.append({
                    "Symbol": symbol,
                    "Company": company_by_symbol.get(symbol, symbol),
                    **latest,
                })
        except requests.RequestException as exc:
            print(f"Could not fetch {symbol}: {exc}")
        if number % 10 == 0 or number == len(symbols):
            print(f"Processed {number}/{len(symbols)} stocks...")

    columns = ["Rank", "Symbol", "Company", "Signal Type", "Crossover Date", "Close", "SMA 6", "SMA 30"]
    results_df = pd.DataFrame(results)
    if results_df.empty:
        results_df = pd.DataFrame(columns=columns[1:])
    else:
        results_df = results_df.sort_values("Crossover Date", ascending=False).reset_index(drop=True)
        results_df.insert(0, "Rank", range(1, len(results_df) + 1))
        results_df = results_df[columns]

    output_path = Path(__file__).with_name("nifty100_sma_signals.csv")
    results_df.to_csv(output_path, index=False)
    print("\nNifty 100 SMA crossover signals (most recent first):")
    print(results_df.to_string(index=False) if not results_df.empty else "No crossovers found in the last 365 days.")
    print(f"\nSaved results to: {output_path}")


if __name__ == "__main__":
    try:
        run_scanner()
    except (requests.RequestException, OSError, ValueError, RuntimeError, TimeoutError) as error:
        print(f"\nScanner stopped: {error}", file=sys.stderr)
        sys.exit(1)
