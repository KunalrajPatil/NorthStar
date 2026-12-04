import { useMemo, useState } from "react";
import {
  Activity,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BarChart3,
  Download,
  Filter,
  Search,
  TrendingDown,
  TrendingUp,
  X,
} from "lucide-react";

const API_ROOT = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

const SMA_PRESETS = [
  { label: "6 / 30 Default", short: 6, long: 30 },
  { label: "9 / 21 Fast", short: 9, long: 21 },
  { label: "20 / 50 Swing", short: 20, long: 50 },
  { label: "50 / 200 Trend", short: 50, long: 200 },
];

function formatCompactVolume(volume) {
  if (volume == null || Number.isNaN(Number(volume))) return "—";
  const num = Number(volume);
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(2)}M`;
  if (num >= 1_000) return `${(num / 1_000).toFixed(1)}K`;
  return num.toLocaleString("en-IN");
}

function calcSpreadPct(signal) {
  if (!signal.sma_long) return 0;
  return ((signal.sma_short - signal.sma_long) / signal.sma_long) * 100;
}

function csvEscape(value) {
  const str = String(value ?? "");
  return /[",\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
}

function SortButton({ label, columnKey, sortConfig, onSort, alignRight = false }) {
  const isActive = sortConfig.key === columnKey;
  const Icon = !isActive
    ? ArrowUpDown
    : sortConfig.direction === "asc"
    ? ArrowUp
    : ArrowDown;

  return (
    <button
      type="button"
      className={`sort-header-btn ${isActive ? "active" : ""}`}
      onClick={() => onSort(columnKey)}
      style={alignRight ? { justifyContent: "flex-end" } : undefined}
    >
      <span>{label}</span>
      <Icon size={12} />
    </button>
  );
}

export function SignalsPanel({ scanState, onScanUpdate }) {
  const { params, appliedParams, signals, summary } = scanState;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [direction, setDirection] = useState("All");
  const [sortConfig, setSortConfig] = useState({ key: "rank", direction: "asc" });
  const [selectedKey, setSelectedKey] = useState(null);

  const invalidSmaPair = params.shortSma >= params.longSma;

  function updateParam(key, value) {
    onScanUpdate((prev) => ({
      ...prev,
      params: { ...prev.params, [key]: value },
    }));
  }

  function applyPreset(short, long) {
    setError("");
    onScanUpdate((prev) => ({
      ...prev,
      params: { ...prev.params, shortSma: short, longSma: long },
    }));
  }

  async function generateSignals(event) {
    event.preventDefault();
    const { shortSma, longSma, lookbackDays, maxStocks } = params;
    if (shortSma >= longSma) {
      setError("Short SMA must be smaller than Long SMA.");
      return;
    }
    if (
      shortSma < 2 ||
      shortSma > 100 ||
      longSma < 3 ||
      longSma > 200 ||
      lookbackDays < 1 ||
      lookbackDays > 3050 ||
      maxStocks < 1 ||
      maxStocks > 100
    ) {
      setError(
        "Check allowed ranges: Short SMA 2–100, Long SMA 3–200, Lookback 1–3050 days, and Max Stocks 1–100."
      );
      return;
    }

    setLoading(true);
    setError("");
    try {
      const query = new URLSearchParams({
        short_sma: String(shortSma),
        long_sma: String(longSma),
        lookback_days: String(lookbackDays),
        max_stocks: String(maxStocks),
      });
      const response = await fetch(`${API_ROOT}/api/signals?${query}`);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(
          Array.isArray(data.detail)
            ? "Check the scan settings and try again."
            : data.detail || "Could not generate signals."
        );
      }
      onScanUpdate((prev) => ({
        ...prev,
        appliedParams: { ...prev.params },
        signals: data.signals || [],
        summary: data,
      }));
      setSelectedKey(null);
      setSortConfig({ key: "rank", direction: "asc" });
    } catch (err) {
      setError(err.message || "Could not connect to the local scanner backend.");
    } finally {
      setLoading(false);
    }
  }

  function handleSort(columnKey) {
    setSortConfig((prev) => {
      if (prev.key === columnKey) {
        return { key: columnKey, direction: prev.direction === "asc" ? "desc" : "asc" };
      }
      const defaultDesc = ["close", "sma_short", "sma_long", "volume_vs_20d_avg_pct", "crossover_date"].includes(
        columnKey
      );
      return { key: columnKey, direction: defaultDesc ? "desc" : "asc" };
    });
  }

  const bullishCount = useMemo(
    () => signals.filter((signal) => signal.crossover_type === "Bullish").length,
    [signals]
  );
  const bearishCount = signals.length - bullishCount;

  const visibleSignals = useMemo(() => {
    const query = search.trim().toLowerCase();
    const filtered = signals.filter((signal) => {
      const matchesSearch =
        !query ||
        signal.ticker.toLowerCase().includes(query) ||
        signal.company.toLowerCase().includes(query);
      const matchesDirection = direction === "All" || signal.crossover_type === direction;
      return matchesSearch && matchesDirection;
    });

    return [...filtered].sort((a, b) => {
      const dir = sortConfig.direction === "asc" ? 1 : -1;
      const key = sortConfig.key;
      if (key === "spread") {
        return (calcSpreadPct(a) - calcSpreadPct(b)) * dir;
      }
      const valA = a[key];
      const valB = b[key];
      if (valA == null && valB == null) return 0;
      if (valA == null) return 1;
      if (valB == null) return -1;
      if (typeof valA === "number" && typeof valB === "number") {
        return (valA - valB) * dir;
      }
      return String(valA).localeCompare(String(valB)) * dir;
    });
  }, [signals, search, direction, sortConfig]);

  const selectedSignal = useMemo(() => {
    if (!selectedKey) return null;
    return (
      visibleSignals.find(
        (signal) => `${signal.ticker}-${signal.crossover_date}` === selectedKey
      ) || null
    );
  }, [visibleSignals, selectedKey]);

  function exportCsv() {
    if (!visibleSignals.length) return;
    const headers = [
      "Rank",
      "Ticker",
      "Company",
      "Crossover Type",
      "Crossover Date",
      "Close",
      `SMA ${appliedParams.shortSma}`,
      `SMA ${appliedParams.longSma}`,
      "Spread %",
      "Volume",
      "Volume vs 20D Avg %",
    ];
    const rows = visibleSignals.map((signal) => [
      signal.rank,
      signal.ticker,
      signal.company,
      signal.crossover_type,
      signal.crossover_date,
      signal.close,
      signal.sma_short,
      signal.sma_long,
      calcSpreadPct(signal).toFixed(2),
      signal.volume,
      signal.volume_vs_20d_avg_pct ?? "",
    ]);
    const csvContent = [headers, ...rows]
      .map((line) => line.map(csvEscape).join(","))
      .join("\n");

    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `nifty100_sma_${appliedParams.shortSma}_${appliedParams.longSma}_signals.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="signals-page">
      <section className="signals-control-card">
        <div className="signals-card-heading">
          <div>
            <span className="card-overline">CROSSOVER SCANNER</span>
            <h2>Set your scan</h2>
            <p>Daily closing prices · Current Nifty 100 constituents · Upstox V3 candles</p>
          </div>
          <span className="provider-badge">
            <span className="live-dot" /> UPSTOX
          </span>
        </div>

        <div className="preset-row" aria-label="SMA presets">
          <span className="preset-label">PRESETS</span>
          {SMA_PRESETS.map((preset) => {
            const active =
              params.shortSma === preset.short && params.longSma === preset.long;
            return (
              <button
                key={preset.label}
                type="button"
                className={`preset-chip ${active ? "active" : ""}`}
                onClick={() => applyPreset(preset.short, preset.long)}
              >
                {preset.label}
              </button>
            );
          })}
        </div>

        <form className="signals-controls" onSubmit={generateSignals}>
          <label className={`signal-input ${invalidSmaPair ? "invalid" : ""}`}>
            <span>Short SMA</span>
            <div>
              <input
                type="number"
                min="2"
                max="100"
                value={params.shortSma}
                onChange={(event) => updateParam("shortSma", Number(event.target.value))}
                required
              />
              <small>days</small>
            </div>
          </label>

          <label className={`signal-input ${invalidSmaPair ? "invalid" : ""}`}>
            <span>Long SMA</span>
            <div>
              <input
                type="number"
                min="3"
                max="200"
                value={params.longSma}
                onChange={(event) => updateParam("longSma", Number(event.target.value))}
                required
              />
              <small>days</small>
            </div>
          </label>

          <label className="signal-input">
            <span>Lookback Days</span>
            <div>
              <input
                type="number"
                min="1"
                max="3050"
                value={params.lookbackDays}
                onChange={(event) => updateParam("lookbackDays", Number(event.target.value))}
                required
              />
              <small>days</small>
            </div>
          </label>

          <label className="signal-input">
            <span>Max Stocks</span>
            <div>
              <input
                type="number"
                min="1"
                max="100"
                value={params.maxStocks}
                onChange={(event) => updateParam("maxStocks", Number(event.target.value))}
                required
              />
              <small>of 100</small>
            </div>
          </label>

          <button
            className="generate-button"
            type="submit"
            disabled={loading || invalidSmaPair}
          >
            {loading ? (
              <>
                <span className="spinner" /> Scanning…
              </>
            ) : (
              <>
                <Activity size={16} /> Generate signals
              </>
            )}
          </button>
        </form>

        {(invalidSmaPair || error) && (
          <div className="signals-error" role="alert">
            {invalidSmaPair ? "Short SMA must be smaller than Long SMA." : error}
          </div>
        )}
      </section>

      {summary && (
        <div className="signals-summary">
          <div className="signal-stat">
            <span className="signal-stat-icon">
              <BarChart3 size={17} />
            </span>
            <div>
              <span>Signals found</span>
              <strong>{signals.length}</strong>
            </div>
          </div>
          <div className="signal-stat">
            <span className="signal-stat-icon bullish-icon">
              <TrendingUp size={17} />
            </span>
            <div>
              <span>Bullish crossovers</span>
              <strong>{bullishCount}</strong>
            </div>
          </div>
          <div className="signal-stat">
            <span className="signal-stat-icon bearish-icon">
              <TrendingDown size={17} />
            </span>
            <div>
              <span>Bearish crossovers</span>
              <strong>{bearishCount}</strong>
            </div>
          </div>
          <div className="signal-stat">
            <span className="signal-stat-icon">
              <Filter size={17} />
            </span>
            <div>
              <span>Stocks scanned</span>
              <strong>{summary.scanned_count}</strong>
            </div>
          </div>
        </div>
      )}

      <section className="signals-results-card">
        <div className="results-heading">
          <div>
            <span className="card-overline">SCAN RESULTS</span>
            <h2>
              {summary ? `${visibleSignals.length} matching signals` : "Crossover signals"}
            </h2>
          </div>
          <div className="results-heading-meta">
            {summary?.generated_at && (
              <span className="scan-time">
                UPDATED {new Date(summary.generated_at).toLocaleString()}
              </span>
            )}
          </div>
        </div>

        <div className="results-toolbar">
          <div className="results-search">
            <Search size={15} />
            <input
              aria-label="Search ticker or company"
              placeholder="Search ticker or company…"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
            {search && (
              <button
                type="button"
                className="clear-search-btn"
                onClick={() => setSearch("")}
                aria-label="Clear search"
              >
                <X size={14} />
              </button>
            )}
          </div>

          <div className="segmented-filter" role="group" aria-label="Filter crossover direction">
            {[
              { id: "All", label: "All", count: signals.length },
              { id: "Bullish", label: "Bullish", count: bullishCount },
              { id: "Bearish", label: "Bearish", count: bearishCount },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                className={`filter-pill ${item.id.toLowerCase()} ${
                  direction === item.id ? "active" : ""
                }`}
                onClick={() => setDirection(item.id)}
              >
                {item.label}
                {summary && <span className="filter-count tabular">{item.count}</span>}
              </button>
            ))}
          </div>

          <div className="toolbar-spacer">
            <button
              type="button"
              className="export-button"
              onClick={exportCsv}
              disabled={!visibleSignals.length}
            >
              <Download size={14} /> Export CSV
            </button>
          </div>
        </div>

        {loading ? (
          <div className="signals-empty">
            <span className="large-loader" />
            <strong>Scanning Nifty 100</strong>
            <p>
              Fetching daily candles and checking SMA {params.shortSma} / {params.longSma}{" "}
              crossovers. This may take a little while.
            </p>
          </div>
        ) : !summary ? (
          <div className="signals-empty">
            <span className="empty-icon">
              <Activity size={22} />
            </span>
            <strong>Ready when you are</strong>
            <p>
              Pick an SMA preset or custom period above, then generate your Nifty 100 crossover
              signals.
            </p>
            <span className="empty-tip">
              Tip: Click any signal row after scanning to inspect its full SMA &amp; volume
              breakdown.
            </span>
          </div>
        ) : visibleSignals.length === 0 ? (
          <div className="signals-empty compact-empty">
            <span className="empty-icon">
              <Search size={20} />
            </span>
            <strong>No matching crossovers</strong>
            <p>Try a longer lookback window or clear your search and direction filters.</p>
          </div>
        ) : (
          <div className="signals-table-wrap">
            <table className="signals-table">
              <thead>
                <tr>
                  <th>
                    <SortButton
                      label="Rank"
                      columnKey="rank"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                    />
                  </th>
                  <th>
                    <SortButton
                      label="Ticker"
                      columnKey="ticker"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                    />
                  </th>
                  <th>Company</th>
                  <th>
                    <SortButton
                      label="Crossover"
                      columnKey="crossover_type"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                    />
                  </th>
                  <th>
                    <SortButton
                      label="Date"
                      columnKey="crossover_date"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                    />
                  </th>
                  <th className="numeric-cell">
                    <SortButton
                      label="Close"
                      columnKey="close"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                      alignRight
                    />
                  </th>
                  <th className="numeric-cell">
                    <SortButton
                      label={`SMA ${appliedParams.shortSma}`}
                      columnKey="sma_short"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                      alignRight
                    />
                  </th>
                  <th className="numeric-cell">
                    <SortButton
                      label={`SMA ${appliedParams.longSma}`}
                      columnKey="sma_long"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                      alignRight
                    />
                  </th>
                  <th className="numeric-cell">
                    <SortButton
                      label="Spread"
                      columnKey="spread"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                      alignRight
                    />
                  </th>
                  <th className="numeric-cell">
                    <SortButton
                      label="Vol vs 20D avg"
                      columnKey="volume_vs_20d_avg_pct"
                      sortConfig={sortConfig}
                      onSort={handleSort}
                      alignRight
                    />
                  </th>
                </tr>
              </thead>
              <tbody>
                {visibleSignals.map((signal) => {
                  const rowKey = `${signal.ticker}-${signal.crossover_date}`;
                  const spread = calcSpreadPct(signal);
                  const volPct = signal.volume_vs_20d_avg_pct;
                  const isStrongVol = volPct != null && volPct >= 150;
                  const barWidth = volPct == null ? 0 : Math.min(100, Math.round(volPct / 2.5));

                  return (
                    <tr
                      key={rowKey}
                      className={selectedKey === rowKey ? "selected-row" : ""}
                      onClick={() =>
                        setSelectedKey((prev) => (prev === rowKey ? null : rowKey))
                      }
                    >
                      <td>
                        <span className="rank-number tabular">
                          {String(signal.rank).padStart(2, "0")}
                        </span>
                      </td>
                      <td>
                        <strong className="ticker-label">{signal.ticker}</strong>
                      </td>
                      <td>
                        <span className="company-label" title={signal.company}>
                          {signal.company}
                        </span>
                      </td>
                      <td>
                        <span
                          className={`crossover-pill ${signal.crossover_type.toLowerCase()}`}
                        >
                          {signal.crossover_type === "Bullish" ? (
                            <TrendingUp size={13} />
                          ) : (
                            <TrendingDown size={13} />
                          )}
                          {signal.crossover_type}
                        </span>
                      </td>
                      <td>
                        <span className="date-label tabular">
                          {new Date(`${signal.crossover_date}T00:00:00`).toLocaleDateString(
                            undefined,
                            { day: "2-digit", month: "short", year: "numeric" }
                          )}
                        </span>
                      </td>
                      <td className="numeric-cell price-label">
                        ₹
                        {Number(signal.close).toLocaleString("en-IN", {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                        })}
                      </td>
                      <td className="numeric-cell">{Number(signal.sma_short).toFixed(2)}</td>
                      <td className="numeric-cell">{Number(signal.sma_long).toFixed(2)}</td>
                      <td className="numeric-cell">
                        <span className={`spread-badge ${spread >= 0 ? "pos" : "neg"}`}>
                          {spread >= 0 ? "+" : ""}
                          {spread.toFixed(2)}%
                        </span>
                      </td>
                      <td
                        className="numeric-cell"
                        title={`Volume: ${Number(signal.volume).toLocaleString("en-IN")}`}
                      >
                        <div className="volume-cell">
                          {volPct != null && (
                            <div className="volume-bar-track" aria-hidden="true">
                              <div
                                className={`volume-bar-fill ${isStrongVol ? "strong" : ""}`}
                                style={{ width: `${barWidth}%` }}
                              />
                            </div>
                          )}
                          <span className={`volume-ratio ${isStrongVol ? "strong" : ""}`}>
                            {volPct == null ? "—" : `${volPct}%`}
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {selectedSignal && (
          <div className="signal-detail-drawer" aria-live="polite">
            <div className="drawer-header">
              <div className="drawer-title">
                <strong>{selectedSignal.ticker}</strong>
                <span>{selectedSignal.company}</span>
                <span
                  className={`crossover-pill ${selectedSignal.crossover_type.toLowerCase()}`}
                >
                  {selectedSignal.crossover_type} crossover · {selectedSignal.crossover_date}
                </span>
              </div>
              <button
                type="button"
                className="icon-button"
                onClick={() => setSelectedKey(null)}
                aria-label="Close signal details"
              >
                <X size={16} />
              </button>
            </div>

            <div className="drawer-metrics">
              <div className="drawer-metric">
                <span>Closing price</span>
                <strong>
                  ₹
                  {Number(selectedSignal.close).toLocaleString("en-IN", {
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                  })}
                </strong>
              </div>
              <div className="drawer-metric">
                <span>SMA {appliedParams.shortSma} / {appliedParams.longSma}</span>
                <strong>
                  {Number(selectedSignal.sma_short).toFixed(2)} /{" "}
                  {Number(selectedSignal.sma_long).toFixed(2)}
                </strong>
              </div>
              <div className="drawer-metric">
                <span>SMA spread</span>
                <strong>
                  {calcSpreadPct(selectedSignal) >= 0 ? "+" : ""}
                  {calcSpreadPct(selectedSignal).toFixed(2)}%
                </strong>
              </div>
              <div className="drawer-metric">
                <span>Crossover volume</span>
                <strong>{formatCompactVolume(selectedSignal.volume)}</strong>
              </div>
              <div className="drawer-metric">
                <span>Vs 20-day avg</span>
                <strong>
                  {selectedSignal.volume_vs_20d_avg_pct == null
                    ? "—"
                    : `${selectedSignal.volume_vs_20d_avg_pct}%`}
                </strong>
              </div>
            </div>
          </div>
        )}

        {summary && (
          <div className="results-footnote">
            <span>
              <span className="footer-dot">·</span> {summary.unmapped_count} symbols unavailable in
              Upstox instruments
            </span>
            <span>Signals are technical indicators, not guaranteed outcomes.</span>
          </div>
        )}
      </section>
    </div>
  );
}
