import { useEffect, useMemo, useRef, useState } from "react";
import {
  Calendar,
  Check,
  Copy,
  Download,
  FileSpreadsheet,
  Search,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { NumericInput } from "./NumericInput";
import { apiFetch } from "../utils/api";
import { csvEscape, exportObjectsToCsv } from "../utils/csv";

const TIMEFRAME_OPTIONS = ["1m", "3m", "5m", "15m", "30m", "60m", "1D"];
const PAGE_STEP = 200;

function formatPrice(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return Number(val).toFixed(2);
}

export function ShareDataPanel({ shareDataState, onShareDataUpdate }) {
  const { params, result } = shareDataState;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [sortOrder, setSortOrder] = useState("desc");
  const [visibleCount, setVisibleCount] = useState(PAGE_STEP);

  const [suggestions, setSuggestions] = useState([]);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const skipNextSearchRef = useRef(false);
  const suggestWrapRef = useRef(null);

  const isIntraday = params.timeframe !== "1D";
  const maxDays = isIntraday ? 90 : 3650;

  const updateParam = (key, value) => {
    onShareDataUpdate((prev) => ({
      ...prev,
      params: { ...prev.params, [key]: value },
    }));
  };

  function handleTimeframeChange(tf) {
    onShareDataUpdate((prev) => {
      const nextIsIntraday = tf !== "1D";
      const curDays = Number(prev.params.lookbackDays);
      const nextDays =
        nextIsIntraday && Number.isFinite(curDays) && curDays > 90
          ? 90
          : prev.params.lookbackDays;
      return {
        ...prev,
        params: { ...prev.params, timeframe: tf, lookbackDays: nextDays },
      };
    });
  }

  useEffect(() => {
    function handleOutsideClick(event) {
      if (suggestWrapRef.current && !suggestWrapRef.current.contains(event.target)) {
        setSuggestOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  useEffect(() => {
    const queryText = params.symbol.trim();
    if (skipNextSearchRef.current) {
      skipNextSearchRef.current = false;
      return undefined;
    }
    if (queryText.length < 2) {
      return undefined;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const query = new URLSearchParams({ q: queryText, limit: "10" });
        const response = await apiFetch(`/api/instruments/search?${query}`, {
          signal: controller.signal,
        });
        if (!response.ok) return;
        const data = await response.json();
        setSuggestions(Array.isArray(data.results) ? data.results : []);
      } catch (err) {
        if (err?.name !== "AbortError") {
          setSuggestions([]);
        }
      }
    }, 220);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [params.symbol]);

  function selectSuggestion(item) {
    skipNextSearchRef.current = true;
    setSuggestions([]);
    setSuggestOpen(false);
    updateParam("symbol", item.symbol);
  }

  async function handleGenerate(event) {
    if (event) event.preventDefault();
    const cleanSymbol = params.symbol.trim().toUpperCase();
    if (!cleanSymbol) {
      setError("Enter a stock ticker symbol (for example RELIANCE, TCS, or BEML).");
      return;
    }
    const days = Number(params.lookbackDays);
    if (!Number.isInteger(days) || days < 1 || days > maxDays) {
      setError(
        `Lookback days must be a whole number between 1 and ${maxDays} for ${params.timeframe}.`
      );
      return;
    }

    setSuggestOpen(false);
    setLoading(true);
    setError("");
    try {
      const query = new URLSearchParams({
        symbol: cleanSymbol,
        timeframe: params.timeframe,
        lookback_days: String(days),
      });
      const response = await apiFetch(`/api/candles?${query}`);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(
          Array.isArray(data.detail)
            ? "Check stock symbol, timeframe, and lookback days."
            : data.detail || "Could not load OHLC candles for this stock."
        );
      }
      setVisibleCount(PAGE_STEP);
      skipNextSearchRef.current = true;
      onShareDataUpdate((prev) => ({
        ...prev,
        params: { ...prev.params, symbol: data.symbol },
        result: data,
      }));
    } catch (err) {
      setError(err.message || "Could not reach the backend.");
    } finally {
      setLoading(false);
    }
  }

  const allCandles = useMemo(() => result?.candles || [], [result]);

  const stats = useMemo(() => {
    if (!allCandles.length) return null;
    let periodHigh = -Infinity;
    let periodLow = Infinity;
    for (const row of allCandles) {
      if (row.high > periodHigh) periodHigh = row.high;
      if (row.low < periodLow) periodLow = row.low;
    }
    const latest = allCandles[allCandles.length - 1];
    return {
      periodHigh,
      periodLow,
      latestClose: latest.close,
    };
  }, [allCandles]);

  const displayedCandles = useMemo(() => {
    const ordered = sortOrder === "desc" ? [...allCandles].reverse() : allCandles;
    return ordered.slice(0, visibleCount);
  }, [allCandles, sortOrder, visibleCount]);

  function buildCsvText() {
    if (!allCandles.length) return "";
    const header = "time,open,high,low,close";
    const lines = allCandles.map((row) =>
      [row.time, row.open, row.high, row.low, row.close].map(csvEscape).join(",")
    );
    return [header, ...lines].join("\n");
  }

  async function handleCopyCsv() {
    if (!allCandles.length) return;
    try {
      await navigator.clipboard.writeText(buildCsvText());
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("Clipboard permission denied. Use Download CSV instead.");
    }
  }

  function handleDownloadCsv() {
    if (!allCandles.length || !result) return;
    exportObjectsToCsv(
      allCandles.map((row) => ({
        time: row.time,
        open: row.open,
        high: row.high,
        low: row.low,
        close: row.close,
      })),
      `${result.symbol}_${result.timeframe}_ohlc.csv`
    );
  }

  function handleDownloadJson() {
    if (!allCandles.length || !result) return;
    const blob = new Blob([JSON.stringify(allCandles, null, 2)], {
      type: "application/json;charset=utf-8;",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${result.symbol}_${result.timeframe}_ohlc.json`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const showSuggestions =
    suggestOpen && params.symbol.trim().length >= 2 && suggestions.length > 0;

  return (
    <div className="signals-page">
      <section className="signals-control-card">
        <div className="signals-card-heading">
          <div>
            <span className="card-overline">OHLC DATA GENERATOR · UPSTOX V3</span>
            <h2>Company share price data</h2>
            <p>
              Fetch historical and live candle data (Time, Open, High, Low, Close) for any NSE
              equity stock and timeframe.
            </p>
          </div>
          <span className="provider-badge">OHLC ONLY</span>
        </div>

        <form className="ohlc-form-grid" onSubmit={handleGenerate}>
          <div className="signal-input ohlc-symbol-field" ref={suggestWrapRef}>
            <span>Stock Name / Ticker</span>
            <div>
              <Search size={14} className="ohlc-search-icon" />
              <input
                type="text"
                autoComplete="off"
                placeholder="e.g. RELIANCE, TCS, BEML"
                value={params.symbol}
                onFocus={() => setSuggestOpen(true)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") setSuggestOpen(false);
                }}
                onChange={(event) => {
                  const next = event.target.value;
                  if (next.trim().length < 2) {
                    setSuggestions([]);
                  }
                  setSuggestOpen(true);
                  updateParam("symbol", next);
                }}
              />
            </div>

            {showSuggestions && (
              <div className="symbol-suggest-list" role="listbox" aria-label="Matching stocks">
                {suggestions.map((item) => (
                  <button
                    key={item.symbol}
                    type="button"
                    role="option"
                    aria-selected={item.symbol === params.symbol.trim().toUpperCase()}
                    className="symbol-suggest-item"
                    onMouseDown={(event) => {
                      event.preventDefault();
                      selectSuggestion(item);
                    }}
                  >
                    <strong>{item.symbol}</strong>
                    <span>{item.name}</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="signal-input ohlc-timeframe-field">
            <span>Timeframe</span>
            <div className="interval-pills">
              {TIMEFRAME_OPTIONS.map((tf) => (
                <button
                  key={tf}
                  type="button"
                  className={`interval-pill ${params.timeframe === tf ? "active" : ""}`}
                  onClick={() => handleTimeframeChange(tf)}
                >
                  {tf}
                </button>
              ))}
            </div>
          </div>

          <label className="signal-input">
            <span>Lookback ({isIntraday ? "1–90d" : "1–3650d"})</span>
            <div>
              <NumericInput
                integer
                value={params.lookbackDays}
                fallback={isIntraday ? 5 : 90}
                onChange={(val) => updateParam("lookbackDays", val)}
              />
              <small>days</small>
            </div>
          </label>

          <button type="submit" className="generate-button ohlc-submit-btn" disabled={loading}>
            <FileSpreadsheet size={16} className={loading ? "spin" : ""} />
            {loading ? "Fetching…" : "Generate Data"}
          </button>
        </form>

        {error && (
          <div className="signals-error" role="alert">
            {error}
          </div>
        )}
      </section>

      {result && stats && (
        <div className="signals-summary">
          <div className="signal-stat">
            <span className="signal-stat-icon">
              <FileSpreadsheet size={17} />
            </span>
            <div>
              <span>{result.symbol}</span>
              <strong>{result.count.toLocaleString("en-IN")}</strong>
              <small className="stat-sub">
                {result.timeframe} candles · {result.company}
              </small>
            </div>
          </div>

          <div className="signal-stat">
            <span className="signal-stat-icon">
              <Calendar size={17} />
            </span>
            <div>
              <span>Latest Close</span>
              <strong>₹{formatPrice(stats.latestClose)}</strong>
              <small className="stat-sub">{result.last_time}</small>
            </div>
          </div>

          <div className="signal-stat">
            <span className="signal-stat-icon bullish-icon">
              <TrendingUp size={17} />
            </span>
            <div>
              <span>Period High</span>
              <strong>₹{formatPrice(stats.periodHigh)}</strong>
              <small className="stat-sub">From {result.first_time}</small>
            </div>
          </div>

          <div className="signal-stat">
            <span className="signal-stat-icon bearish-icon">
              <TrendingDown size={17} />
            </span>
            <div>
              <span>Period Low</span>
              <strong>₹{formatPrice(stats.periodLow)}</strong>
              <small className="stat-sub">Last {result.lookback_days} day(s)</small>
            </div>
          </div>
        </div>
      )}

      <section className="signals-results-card">
        <div className="results-heading">
          <div>
            <span className="card-overline">TIME · OPEN · HIGH · LOW · CLOSE</span>
            <h2>
              {result
                ? `${result.symbol} (${result.timeframe}) — ${result.count.toLocaleString("en-IN")} candles`
                : "Generated share data"}
            </h2>
          </div>
          {result && (
            <span className="scan-time">
              FETCHED {new Date(result.generated_at).toLocaleTimeString()}
            </span>
          )}
        </div>

        {result && allCandles.length > 0 && (
          <div className="results-toolbar">
            <div className="segmented-filter" role="group" aria-label="Candle display order">
              <button
                type="button"
                className={`filter-pill ${sortOrder === "desc" ? "active" : ""}`}
                onClick={() => setSortOrder("desc")}
              >
                Newest first
              </button>
              <button
                type="button"
                className={`filter-pill ${sortOrder === "asc" ? "active" : ""}`}
                onClick={() => setSortOrder("asc")}
              >
                Oldest first
              </button>
            </div>

            <div className="ohlc-export-actions">
              <button type="button" className="outline-button" onClick={handleCopyCsv}>
                {copied ? <Check size={14} /> : <Copy size={14} />}
                {copied ? "Copied CSV" : "Copy CSV"}
              </button>
              <button type="button" className="outline-button" onClick={handleDownloadCsv}>
                <Download size={14} />
                Download CSV
              </button>
              <button type="button" className="outline-button" onClick={handleDownloadJson}>
                <Download size={14} />
                Download JSON
              </button>
            </div>
          </div>
        )}

        {loading && !result ? (
          <div className="signals-empty">
            <span className="large-loader" />
            <strong>Fetching share candles</strong>
            <p>
              Loading {params.timeframe} OHLC data for {params.symbol.trim().toUpperCase()} from
              Upstox V3…
            </p>
          </div>
        ) : !result ? (
          <div className="signals-empty">
            <span className="empty-icon">
              <FileSpreadsheet size={22} />
            </span>
            <strong>Ready to generate OHLC data</strong>
            <p>
              Enter a stock name or NSE ticker, pick a timeframe, and click{" "}
              <strong>Generate Data</strong> to view and export Time, Open, High, Low, and Close.
            </p>
            <span className="empty-tip">
              Tip: Exports always include all rows sorted chronologically (oldest to newest).
            </span>
          </div>
        ) : allCandles.length === 0 ? (
          <div className="signals-empty compact-empty">
            <strong>No candles found in this range</strong>
            <p>
              Try increasing Lookback days (for example if the selected range falls on a weekend or
              market holiday).
            </p>
          </div>
        ) : (
          <>
            <div className="signals-table-wrap">
              <table className="signals-table ohlc-table">
                <thead>
                  <tr>
                    <th>Time</th>
                    <th className="numeric-cell">Open</th>
                    <th className="numeric-cell">High</th>
                    <th className="numeric-cell">Low</th>
                    <th className="numeric-cell">Close</th>
                  </tr>
                </thead>
                <tbody>
                  {displayedCandles.map((row) => (
                    <tr key={row.time}>
                      <td className="date-label">{row.time}</td>
                      <td className="numeric-cell">{formatPrice(row.open)}</td>
                      <td className="numeric-cell ohlc-high">{formatPrice(row.high)}</td>
                      <td className="numeric-cell ohlc-low">{formatPrice(row.low)}</td>
                      <td className="numeric-cell price-label">{formatPrice(row.close)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {allCandles.length > visibleCount && (
              <div className="ohlc-more-row">
                <span className="stat-sub">
                  Showing {visibleCount.toLocaleString("en-IN")} of{" "}
                  {allCandles.length.toLocaleString("en-IN")} candles (exports include all rows)
                </span>
                <div className="ohlc-export-actions">
                  <button
                    type="button"
                    className="outline-button"
                    onClick={() => setVisibleCount((prev) => prev + PAGE_STEP)}
                  >
                    Show {PAGE_STEP} more
                  </button>
                  <button
                    type="button"
                    className="outline-button"
                    onClick={() => setVisibleCount(allCandles.length)}
                  >
                    Show all
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
