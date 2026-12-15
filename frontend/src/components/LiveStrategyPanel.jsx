import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Bell,
  BellOff,
  Pause,
  Play,
  Radio,
  RefreshCw,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
  Volume2,
  VolumeX,
} from "lucide-react";
import { NumericInput } from "./NumericInput";
import { apiFetch } from "../utils/api";

const INTERVAL_OPTIONS = [
  { value: 1, label: "1m" },
  { value: 3, label: "3m" },
  { value: 5, label: "5m" },
  { value: 15, label: "15m" },
  { value: 30, label: "30m" },
];

function playAlertTone(signalType) {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    const now = ctx.currentTime;
    if (signalType === "BUY") {
      osc.frequency.setValueAtTime(587.33, now);
      osc.frequency.setValueAtTime(880, now + 0.11);
    } else {
      osc.frequency.setValueAtTime(659.25, now);
      osc.frequency.setValueAtTime(440, now + 0.11);
    }
    gain.gain.setValueAtTime(0.08, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.28);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.29);
  } catch {
    // Ignore audio context restrictions if browser blocks autoplay.
  }
}

function formatTime(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function LiveStrategyPanel({ liveState, onLiveUpdate }) {
  const { params, results, summary, alertLog, autoRefresh } = liveState;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [countdown, setCountdown] = useState(60);
  const [filterMode, setFilterMode] = useState("all");
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [notifyEnabled, setNotifyEnabled] = useState(false);

  const seenKeysRef = useRef(new Set());
  const inFlightRef = useRef(false);

  const updateParam = (key, value) => {
    onLiveUpdate((prev) => ({
      ...prev,
      params: { ...prev.params, [key]: value },
    }));
  };

  const runScan = useCallback(async () => {
    if (inFlightRef.current) return;
    const { utKeyValue, utAtrPeriod, hmaLength, lookbackBars, maxStocks } = params;
    if (![utKeyValue, utAtrPeriod, hmaLength, lookbackBars, maxStocks].every((v) => v !== "" && Number.isFinite(Number(v)))) {
      setError("Please enter valid numbers for all UT Bot parameters.");
      return;
    }
    if (utKeyValue < 0.5 || utKeyValue > 20 || utAtrPeriod < 2 || utAtrPeriod > 100 || hmaLength < 10 || hmaLength > 300 || lookbackBars < 1 || lookbackBars > 100 || maxStocks < 1 || maxStocks > 50) {
      setError("Check ranges: Key Value 0.5–20, ATR Period 2–100, HMA 10–300, Lookback 1–100, Max Stocks 1–50.");
      return;
    }
    inFlightRef.current = true;
    setLoading(true);
    setError("");
    try {
      const query = new URLSearchParams({
        symbols: params.symbols.trim(),
        interval: String(params.interval),
        ut_keyvalue: String(params.utKeyValue),
        ut_atrperiod: String(params.utAtrPeriod),
        ut_heikin: String(params.utHeikin),
        hma_length: String(params.hmaLength),
        fast_ema: String(params.fastEma),
        slow_ema: String(params.slowEma),
        lookback_bars: String(params.lookbackBars),
        max_stocks: String(params.maxStocks),
      });
      const response = await apiFetch(`/api/strategy/ut-bot?${query}`);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(
          Array.isArray(data.detail)
            ? "Check strategy settings and try again."
            : data.detail || "Could not fetch live strategy signals."
        );
      }

      const incoming = data.results || [];
      const newlyTriggered = [];
      for (const item of incoming) {
        if (item.signal === "BUY" || item.signal === "SELL") {
          const eventKey = `${item.ticker}|${item.signal}|${item.signal_time}`;
          if (!seenKeysRef.current.has(eventKey)) {
            seenKeysRef.current.add(eventKey);
            newlyTriggered.push({
              id: eventKey,
              ticker: item.ticker,
              signal: item.signal,
              close: item.close,
              trailing_stop: item.trailing_stop,
              hma_trend: item.hma_trend,
              confluence: item.confluence,
              signal_time: item.signal_time,
              bars_ago: item.bars_ago,
              detected_at: new Date().toISOString(),
            });
          }
        }
      }

      if (newlyTriggered.length > 0) {
        if (soundEnabled) {
          playAlertTone(newlyTriggered[0].signal);
        }
        if (
          notifyEnabled &&
          typeof Notification !== "undefined" &&
          Notification.permission === "granted"
        ) {
          const first = newlyTriggered[0];
          new Notification(`UT Bot ${first.signal}: ${first.ticker}`, {
            body: `Close ₹${first.close} · Trailing Stop ₹${first.trailing_stop} · 200 HMA: ${first.hma_trend}`,
          });
        }
      }

      onLiveUpdate((prev) => ({
        ...prev,
        results: incoming,
        summary: data,
        alertLog: newlyTriggered.length
          ? [...newlyTriggered, ...prev.alertLog].slice(0, 40)
          : prev.alertLog,
      }));
      setCountdown(60);
    } catch (err) {
      setError(err.message || "Could not reach the local scanner backend.");
    } finally {
      inFlightRef.current = false;
      setLoading(false);
    }
  }, [notifyEnabled, onLiveUpdate, params, soundEnabled]);

  // 60-second auto-refresh countdown loop
  useEffect(() => {
    if (!autoRefresh) return;
    const timer = window.setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          runScan();
          return 60;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, runScan]);

  function toggleAutoRefresh() {
    const next = !autoRefresh;
    setCountdown(60);
    onLiveUpdate((prev) => ({ ...prev, autoRefresh: next }));
    if (next) {
      runScan();
    }
  }

  async function toggleNotifications() {
    if (!notifyEnabled && typeof Notification !== "undefined") {
      if (Notification.permission === "default") {
        const perm = await Notification.requestPermission();
        if (perm !== "granted") return;
      } else if (Notification.permission === "denied") {
        setError("Browser notifications are blocked for this site. Enable them in browser settings.");
        return;
      }
    }
    setNotifyEnabled((prev) => !prev);
  }

  const filteredResults = useMemo(() => {
    return results.filter((row) => {
      if (filterMode === "buy") return row.signal === "BUY";
      if (filterMode === "sell") return row.signal === "SELL";
      if (filterMode === "active") return row.signal === "BUY" || row.signal === "SELL";
      if (filterMode === "confluence") return row.confluence;
      return true;
    });
  }, [results, filterMode]);

  const confluenceCount = useMemo(
    () => results.filter((row) => row.confluence).length,
    [results]
  );

  return (
    <div className="signals-page">
      <section className="signals-control-card">
        <div className="signals-card-heading">
          <div>
            <span className="card-overline">MAGIC SWINGEDGE PRO · UT BOT · 200 HMA</span>
            <h2>Live 1-minute signal monitor</h2>
            <p>
              Polls Upstox V3 intraday candles every 60 seconds using UT Bot (5, 21), 200 HMA
              slope, and EMA 10/20.
            </p>
          </div>
          <div className="live-control-pills">
            <button
              type="button"
              className={`icon-toggle-btn ${soundEnabled ? "active" : ""}`}
              onClick={() => setSoundEnabled((prev) => !prev)}
              title={soundEnabled ? "Mute alert sound" : "Enable alert sound"}
            >
              {soundEnabled ? <Volume2 size={15} /> : <VolumeX size={15} />}
              Sound
            </button>
            <button
              type="button"
              className={`icon-toggle-btn ${notifyEnabled ? "active" : ""}`}
              onClick={toggleNotifications}
              title="Toggle browser desktop notifications"
            >
              {notifyEnabled ? <Bell size={15} /> : <BellOff size={15} />}
              Alerts
            </button>
            <span className={`provider-badge ${autoRefresh ? "live-running" : ""}`}>
              <span className="live-dot" />
              {autoRefresh ? `LIVE · ${countdown}s` : "PAUSED"}
            </span>
          </div>
        </div>

        <div className="live-strategy-grid">
          <label className="signal-input symbol-input-wide">
            <span>Custom Watchlist (comma-separated NSE tickers, optional)</span>
            <div>
              <input
                type="text"
                placeholder="Leave blank for Top Nifty 100 stocks, or e.g. RELIANCE,TCS,HDFCBANK,INFY"
                value={params.symbols}
                onChange={(event) => updateParam("symbols", event.target.value)}
              />
            </div>
          </label>

          <div className="signal-input">
            <span>Timeframe</span>
            <div className="interval-pills">
              {INTERVAL_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  className={`interval-pill ${params.interval === opt.value ? "active" : ""}`}
                  onClick={() => updateParam("interval", opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <label className="signal-input">
            <span>UT Key Value</span>
            <div>
              <NumericInput
                value={params.utKeyValue}
                fallback={5.0}
                onChange={(val) => updateParam("utKeyValue", val)}
              />
            </div>
          </label>

          <label className="signal-input">
            <span>UT ATR Period</span>
            <div>
              <NumericInput
                integer
                value={params.utAtrPeriod}
                fallback={21}
                onChange={(val) => updateParam("utAtrPeriod", val)}
              />
            </div>
          </label>

          <label className="signal-input">
            <span>200 HMA Length</span>
            <div>
              <NumericInput
                integer
                value={params.hmaLength}
                fallback={200}
                onChange={(val) => updateParam("hmaLength", val)}
              />
            </div>
          </label>

          <label className="signal-input">
            <span>Signal Lookback</span>
            <div>
              <NumericInput
                integer
                value={params.lookbackBars}
                fallback={20}
                onChange={(val) => updateParam("lookbackBars", val)}
              />
              <small>bars</small>
            </div>
          </label>

          <label className="signal-input">
            <span>Max Nifty 100</span>
            <div>
              <NumericInput
                integer
                value={params.maxStocks}
                fallback={20}
                disabled={Boolean(params.symbols.trim())}
                onChange={(val) => updateParam("maxStocks", val)}
              />
              <small>stocks</small>
            </div>
          </label>

          <div className="signal-input">
            <span>Candle Mode</span>
            <button
              type="button"
              className={`heikin-toggle ${params.utHeikin ? "active" : ""}`}
              onClick={() => updateParam("utHeikin", !params.utHeikin)}
            >
              {params.utHeikin ? "Heikin Ashi ON" : "Standard OHLC"}
            </button>
          </div>
        </div>

        <div className="live-actions-row">
          <button
            type="button"
            className={`generate-button ${autoRefresh ? "stop-btn" : ""}`}
            onClick={toggleAutoRefresh}
          >
            {autoRefresh ? (
              <>
                <Pause size={15} /> Stop 60s Monitor
              </>
            ) : (
              <>
                <Play size={15} /> Start 60s Auto-Refresh
              </>
            )}
          </button>

          <button
            type="button"
            className="outline-button"
            onClick={runScan}
            disabled={loading}
          >
            <RefreshCw size={15} className={loading ? "spin" : ""} />
            {loading ? "Scanning…" : "Scan now"}
          </button>

          {autoRefresh && (
            <div className="countdown-track-wrap" aria-live="polite">
              <span>Next refresh in {countdown}s</span>
              <div className="countdown-track">
                <div
                  className="countdown-fill"
                  style={{ width: `${((60 - countdown) / 60) * 100}%` }}
                />
              </div>
            </div>
          )}
        </div>

        {error && (
          <div className="signals-error" role="alert">
            {error}
          </div>
        )}
      </section>

      {summary && (
        <div className="signals-summary">
          <div className="signal-stat">
            <span className="signal-stat-icon bullish-icon">
              <TrendingUp size={17} />
            </span>
            <div>
              <span>UT Bot BUY</span>
              <strong>{summary.buy_count}</strong>
            </div>
          </div>
          <div className="signal-stat">
            <span className="signal-stat-icon bearish-icon">
              <TrendingDown size={17} />
            </span>
            <div>
              <span>UT Bot SELL</span>
              <strong>{summary.sell_count}</strong>
            </div>
          </div>
          <div className="signal-stat">
            <span className="signal-stat-icon">
              <ShieldCheck size={17} />
            </span>
            <div>
              <span>HMA Confluence</span>
              <strong>{confluenceCount}</strong>
            </div>
          </div>
          <div className="signal-stat">
            <span className="signal-stat-icon">
              <Radio size={17} />
            </span>
            <div>
              <span>Stocks Watched</span>
              <strong>{summary.scanned_count}</strong>
            </div>
          </div>
        </div>
      )}

      {alertLog.length > 0 && (
        <section className="signals-results-card alert-feed-card">
          <div className="results-heading">
            <div>
              <span className="card-overline">LIVE ALERT LOG</span>
              <h2>Triggered BUY / SELL events ({alertLog.length})</h2>
            </div>
            <button
              type="button"
              className="outline-button"
              onClick={() => onLiveUpdate((prev) => ({ ...prev, alertLog: [] }))}
            >
              Clear log
            </button>
          </div>
          <div className="alert-feed-list">
            {alertLog.map((alert) => (
              <div key={alert.id} className="alert-feed-item">
                <span className={`crossover-pill ${alert.signal === "BUY" ? "bullish" : "bearish"}`}>
                  {alert.signal === "BUY" ? <TrendingUp size={13} /> : <TrendingDown size={13} />}
                  {alert.signal}
                </span>
                <strong className="ticker-label">{alert.ticker}</strong>
                <span className="tabular">₹{Number(alert.close).toFixed(2)}</span>
                <span className="alert-meta">
                  Stop ₹{Number(alert.trailing_stop).toFixed(2)} · 200 HMA{" "}
                  <strong className={alert.hma_trend === "Bullish" ? "hma-blue" : "hma-orange"}>
                    {alert.hma_trend}
                  </strong>
                  {alert.confluence && " · CONFLUENCE"}
                </span>
                <span className="scan-time" style={{ marginLeft: "auto" }}>
                  Candle {formatTime(alert.signal_time)}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="signals-results-card">
        <div className="results-heading">
          <div>
            <span className="card-overline">INTRADAY STRATEGY BOARD</span>
            <h2>
              {summary
                ? `${filteredResults.length} watched symbols (${summary.interval_minutes}m)`
                : "UT Bot + 200 HMA Monitor"}
            </h2>
          </div>
          {summary?.generated_at && (
            <span className="scan-time">
              UPDATED {new Date(summary.generated_at).toLocaleTimeString()}
            </span>
          )}
        </div>

        <div className="results-toolbar">
          <div className="segmented-filter" role="group" aria-label="Filter strategy signals">
            {[
              { id: "all", label: "All" },
              { id: "active", label: "BUY / SELL" },
              { id: "buy", label: "BUY" },
              { id: "sell", label: "SELL" },
              { id: "confluence", label: "HMA Confluence" },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                className={`filter-pill ${tab.id === "buy" ? "bullish" : tab.id === "sell" ? "bearish" : ""} ${
                  filterMode === tab.id ? "active" : ""
                }`}
                onClick={() => setFilterMode(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {loading && !summary ? (
          <div className="signals-empty">
            <span className="large-loader" />
            <strong>Fetching intraday candles</strong>
            <p>Loading historical + live {params.interval}m candles from Upstox V3…</p>
          </div>
        ) : !summary ? (
          <div className="signals-empty">
            <span className="empty-icon">
              <Activity size={22} />
            </span>
            <strong>Ready to monitor every minute</strong>
            <p>
              Click <strong>Start 60s Auto-Refresh</strong> to watch for UT Bot BUY/SELL triggers
              with 200 HMA confirmation automatically every minute.
            </p>
            <span className="empty-tip">
              Tip: Use a focused watchlist (e.g. 5–25 tickers) for fast 1-minute scans well within
              Upstox API rate limits.
            </span>
          </div>
        ) : filteredResults.length === 0 ? (
          <div className="signals-empty compact-empty">
            <strong>No matching signals right now</strong>
            <p>Switch filter to All or wait for the next 60-second refresh.</p>
          </div>
        ) : (
          <div className="signals-table-wrap">
            <table className="signals-table">
              <thead>
                <tr>
                  <th>Ticker</th>
                  <th>UT Signal</th>
                  <th>Triggered</th>
                  <th className="numeric-cell">Close</th>
                  <th className="numeric-cell">UT Stop</th>
                  <th className="numeric-cell">200 HMA</th>
                  <th>HMA Slope</th>
                  <th className="numeric-cell">EMA 10 / 20</th>
                </tr>
              </thead>
              <tbody>
                {filteredResults.map((row) => (
                  <tr key={row.ticker}>
                    <td>
                      <strong className="ticker-label">{row.ticker}</strong>
                    </td>
                    <td>
                      {row.signal === "BUY" ? (
                        <span className="crossover-pill bullish">
                          <TrendingUp size={13} /> BUY
                        </span>
                      ) : row.signal === "SELL" ? (
                        <span className="crossover-pill bearish">
                          <TrendingDown size={13} /> SELL
                        </span>
                      ) : (
                        <span className="neutral-pill">{row.ut_position} Hold</span>
                      )}
                    </td>
                    <td>
                      {row.bars_ago != null ? (
                        <span className="date-label tabular">
                          {row.bars_ago === 0 ? "Latest bar" : `${row.bars_ago}b ago`} ·{" "}
                          {formatTime(row.signal_time)}
                        </span>
                      ) : (
                        <span className="muted-value">No trigger in window</span>
                      )}
                    </td>
                    <td className="numeric-cell price-label">₹{Number(row.close).toFixed(2)}</td>
                    <td className="numeric-cell">₹{Number(row.trailing_stop).toFixed(2)}</td>
                    <td className="numeric-cell">
                      {row.hma_200 == null ? "—" : `₹${Number(row.hma_200).toFixed(2)}`}
                    </td>
                    <td>
                      <span
                        className={`hma-badge ${
                          row.hma_trend === "Bullish"
                            ? "bull"
                            : row.hma_trend === "Bearish"
                            ? "bear"
                            : ""
                        }`}
                      >
                        {row.hma_trend}
                        {row.hma_flip ? ` · ${row.hma_flip}` : ""}
                      </span>
                    </td>
                    <td className="numeric-cell">
                      {Number(row.fast_ema).toFixed(1)} / {Number(row.slow_ema).toFixed(1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {summary?.missing_symbols?.length > 0 && (
          <div className="results-footnote">
            <span>Unmatched tickers: {summary.missing_symbols.join(", ")}</span>
          </div>
        )}
      </section>
    </div>
  );
}
