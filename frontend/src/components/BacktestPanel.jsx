import { useMemo, useState } from "react";
import {
  Activity,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronUp,
  Download,
  Filter,
  History,
  Play,
  Search,
  SlidersHorizontal,
  TrendingDown,
  TrendingUp,
  Wallet,
  X,
} from "lucide-react";

const API_ROOT = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

const STRATEGY_MODES = [
  {
    id: "ut_bot",
    label: "UT Bot Alerts",
    desc: "Execute BUY on UT Bot buy signal and exit on UT Bot sell signal.",
  },
  {
    id: "sleeping_ut_bot",
    label: "Sleeping Stock + UT Bot",
    desc: "Require Sleeping Stock + Golden Cross + >50 DMA filter, execute trades on UT Bot signals.",
  },
  {
    id: "sleeping_stock",
    label: "Sleeping Breakout + Retest",
    desc: "Original Pine v6 multi-year resistance breakout + pullback retest + ATR/50-DMA exits.",
  },
];

const BACKTEST_PRESETS = [
  {
    id: "ut-pine-v4",
    label: "UT Bot Default (a=1, c=10)",
    patch: {
      strategyMode: "ut_bot",
      years: 2,
      utKeyValue: 1.0,
      utAtrPeriod: 10,
      utUseHeikin: false,
      feePct: 0.0,
    },
  },
  {
    id: "ut-swing-ha",
    label: "UT Bot Swing (a=2, c=14, HA)",
    patch: {
      strategyMode: "ut_bot",
      years: 2,
      utKeyValue: 2.0,
      utAtrPeriod: 14,
      utUseHeikin: true,
      feePct: 0.1,
    },
  },
  {
    id: "sleeping-ut",
    label: "Sleeping Stock + UT Bot",
    patch: {
      strategyMode: "sleeping_ut_bot",
      years: 2,
      utKeyValue: 1.0,
      utAtrPeriod: 10,
      utUseHeikin: false,
      max5YReturn: 300,
      feePct: 0.1,
    },
  },
  {
    id: "pine-default",
    label: "Sleeping Breakout Defaults",
    patch: {
      strategyMode: "sleeping_stock",
      years: 2,
      rsiLength: 14,
      rsiMin: 65,
      rsiMax: 70,
      fastLength: 50,
      slowLength: 200,
      goldenCrossBars: 60,
      resistanceYears: 3,
      retestWindow: 20,
      retestTolerance: 2.0,
      atrMultiplier: 2.0,
      max5YReturn: 100,
      feePct: 0.0,
    },
  },
];

function formatINR(value) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  const num = Number(value);
  const sign = num < 0 ? "-" : "";
  return `${sign}₹${Math.abs(num).toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatSignedINR(value) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  const num = Number(value);
  const sign = num > 0 ? "+" : num < 0 ? "-" : "";
  return `${sign}₹${Math.abs(num).toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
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

function EquityCurveChart({ equityCurve, initialCapital }) {
  const [hoverIdx, setHoverIdx] = useState(null);

  if (!equityCurve || equityCurve.length < 2) {
    return null;
  }

  const width = 920;
  const height = 220;
  const padLeft = 72;
  const padRight = 18;
  const padTop = 18;
  const padBottom = 28;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const values = equityCurve.map((pt) => Number(pt.total_equity));
  const minVal = Math.min(...values, initialCapital);
  const maxVal = Math.max(...values, initialCapital);
  const span = maxVal - minVal || Math.max(initialCapital * 0.02, 1);
  const yMin = minVal - span * 0.08;
  const yMax = maxVal + span * 0.08;
  const yRange = yMax - yMin || 1;

  const toX = (idx) => padLeft + (idx / Math.max(equityCurve.length - 1, 1)) * plotW;
  const toY = (val) => padTop + (1 - (val - yMin) / yRange) * plotH;

  const linePoints = equityCurve
    .map((pt, i) => `${toX(i).toFixed(1)},${toY(Number(pt.total_equity)).toFixed(1)}`)
    .join(" ");

  const baselineY = toY(initialCapital);
  const lastVal = values[values.length - 1];
  const isPositive = lastVal >= initialCapital;
  const strokeColor = isPositive ? "#5ce0b8" : "#f38ba0";
  const areaPoints = `${toX(0).toFixed(1)},${(padTop + plotH).toFixed(1)} ${linePoints} ${toX(
    equityCurve.length - 1
  ).toFixed(1)},${(padTop + plotH).toFixed(1)}`;

  const activePoint = hoverIdx !== null ? equityCurve[hoverIdx] : equityCurve[equityCurve.length - 1];
  const activeX = hoverIdx !== null ? toX(hoverIdx) : toX(equityCurve.length - 1);
  const activeY = toY(Number(activePoint.total_equity));

  function handleMouseMove(event) {
    const rect = event.currentTarget.getBoundingClientRect();
    const relX = ((event.clientX - rect.left) / rect.width) * width;
    const ratio = (relX - padLeft) / plotW;
    const clamped = Math.max(0, Math.min(1, ratio));
    setHoverIdx(Math.round(clamped * (equityCurve.length - 1)));
  }

  return (
    <section className="signals-results-card equity-card">
      <div className="results-heading">
        <div>
          <span className="card-overline">PORTFOLIO EQUITY CURVE</span>
          <h2>
            {formatINR(activePoint.total_equity)}{" "}
            <span className={`equity-delta ${activePoint.net_pnl >= 0 ? "pos" : "neg"}`}>
              ({formatSignedINR(activePoint.net_pnl)} / {activePoint.return_pct >= 0 ? "+" : ""}
              {activePoint.return_pct}%)
            </span>
          </h2>
        </div>
        <div className="results-heading-meta">
          <span className="scan-time">
            {activePoint.date} · {activePoint.open_positions} open
          </span>
        </div>
      </div>

      <div className="equity-svg-wrap">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="equity-svg"
          onMouseMove={handleMouseMove}
          onMouseLeave={() => setHoverIdx(null)}
        >
          <defs>
            <linearGradient id="equityAreaGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={strokeColor} stopOpacity="0.28" />
              <stop offset="100%" stopColor={strokeColor} stopOpacity="0.01" />
            </linearGradient>
          </defs>

          {[0, 0.5, 1].map((frac) => {
            const val = yMin + (1 - frac) * yRange;
            const y = padTop + frac * plotH;
            return (
              <g key={frac}>
                <line x1={padLeft} y1={y} x2={width - padRight} y2={y} stroke="rgba(255,255,255,0.06)" />
                <text x={padLeft - 8} y={y + 4} textAnchor="end" className="equity-axis-label">
                  {Math.round(val).toLocaleString("en-IN")}
                </text>
              </g>
            );
          })}

          <line
            x1={padLeft}
            y1={baselineY}
            x2={width - padRight}
            y2={baselineY}
            stroke="rgba(255,255,255,0.22)"
            strokeDasharray="4 4"
          />

          <polygon points={areaPoints} fill="url(#equityAreaGrad)" />
          <polyline fill="none" stroke={strokeColor} strokeWidth="2.2" points={linePoints} />

          <line
            x1={activeX}
            y1={padTop}
            x2={activeX}
            y2={padTop + plotH}
            stroke="rgba(255,255,255,0.18)"
            strokeDasharray="3 3"
          />
          <circle cx={activeX} cy={activeY} r="4.5" fill={strokeColor} stroke="#0e1523" strokeWidth="2" />

          <text x={padLeft} y={height - 6} textAnchor="start" className="equity-axis-label">
            {equityCurve[0].date}
          </text>
          <text
            x={padLeft + plotW / 2}
            y={height - 6}
            textAnchor="middle"
            className="equity-axis-label"
          >
            {equityCurve[Math.floor(equityCurve.length / 2)].date}
          </text>
          <text x={width - padRight} y={height - 6} textAnchor="end" className="equity-axis-label">
            {equityCurve[equityCurve.length - 1].date}
          </text>
        </svg>
      </div>
    </section>
  );
}

export function BacktestPanel({ backtestState, onBacktestUpdate }) {
  const { params, result } = backtestState;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [resultView, setResultView] = useState("trades");
  const [search, setSearch] = useState("");
  const [tradeFilter, setTradeFilter] = useState("all");
  const [tradeSort, setTradeSort] = useState({ key: "entry_date", direction: "desc" });
  const [stockSort, setStockSort] = useState({ key: "portfolio_net_pnl", direction: "desc" });

  function updateParam(key, value) {
    onBacktestUpdate((prev) => ({
      ...prev,
      params: { ...prev.params, [key]: value },
    }));
  }

  function applyPreset(preset) {
    setError("");
    onBacktestUpdate((prev) => ({
      ...prev,
      params: { ...prev.params, ...preset.patch },
    }));
  }

  async function runBacktest(event) {
    event.preventDefault();
    if (params.fastLength >= params.slowLength) {
      setError("50 DMA (Fast) length must be smaller than 200 DMA (Slow) length.");
      return;
    }
    if (params.rsiMin > params.rsiMax) {
      setError("Minimum RSI must not exceed Maximum RSI.");
      return;
    }
    if (params.min2YReturn > params.max2YReturn || params.min5YReturn > params.max5YReturn) {
      setError("Minimum 2Y/5Y return bounds must not exceed Maximum return bounds.");
      return;
    }

    setLoading(true);
    setError("");
    try {
      const query = new URLSearchParams({
        strategy_mode: params.strategyMode,
        years: String(params.years),
        symbols: params.symbols.trim(),
        max_stocks: String(params.maxStocks),
        initial_capital: String(params.initialCapital),
        position_pct: String(params.positionPct),
        fee_pct: String(params.feePct),
        rsi_length: String(params.rsiLength),
        rsi_min: String(params.rsiMin),
        rsi_max: String(params.rsiMax),
        fast_length: String(params.fastLength),
        slow_length: String(params.slowLength),
        golden_cross_bars: String(params.goldenCrossBars),
        resistance_years: String(params.resistanceYears),
        retest_window: String(params.retestWindow),
        retest_tolerance: String(params.retestTolerance),
        atr_multiplier: String(params.atrMultiplier),
        min_2y_return: String(params.min2YReturn),
        max_2y_return: String(params.max2YReturn),
        min_5y_return: String(params.min5YReturn),
        max_5y_return: String(params.max5YReturn),
        volume_multiple: String(params.volumeMultiple),
        ut_key_value: String(params.utKeyValue),
        ut_atr_period: String(params.utAtrPeriod),
        ut_use_heikin: String(params.utUseHeikin),
        refresh_cache: String(params.refreshCache),
      });

      const response = await fetch(`${API_ROOT}/api/backtest/sleeping-stock?${query}`);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(
          Array.isArray(data.detail)
            ? "Check the backtest parameters and try again."
            : data.detail || "Backtest failed."
        );
      }

      onBacktestUpdate((prev) => ({
        ...prev,
        params: { ...prev.params, refreshCache: false },
        result: data,
      }));
    } catch (err) {
      setError(err.message || "Could not connect to the local backend.");
    } finally {
      setLoading(false);
    }
  }

  const trades = useMemo(() => result?.trades || [], [result]);
  const stocks = useMemo(() => result?.stocks || [], [result]);
  const summary = result?.summary || null;
  const funnel = result?.funnel || null;

  const filteredTrades = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = trades.filter((t) => {
      if (tradeFilter === "wins" && t.net_pnl <= 0) return false;
      if (tradeFilter === "losses" && t.net_pnl > 0) return false;
      if (tradeFilter === "open" && t.status === "CLOSED") return false;
      if (!q) return true;
      return (
        t.symbol.toLowerCase().includes(q) ||
        (t.company || "").toLowerCase().includes(q) ||
        (t.exit_reason || "").toLowerCase().includes(q)
      );
    });

    const { key, direction } = tradeSort;
    const mul = direction === "asc" ? 1 : -1;
    return [...list].sort((a, b) => {
      const av = a[key];
      const bv = b[key];
      if (typeof av === "number" && typeof bv === "number") return (av - bv) * mul;
      return String(av ?? "").localeCompare(String(bv ?? "")) * mul;
    });
  }, [trades, search, tradeFilter, tradeSort]);

  const filteredStocks = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = stocks.filter((s) => {
      if (!q) return true;
      return s.symbol.toLowerCase().includes(q) || (s.company || "").toLowerCase().includes(q);
    });
    const { key, direction } = stockSort;
    const mul = direction === "asc" ? 1 : -1;
    return [...list].sort((a, b) => {
      const av = a[key];
      const bv = b[key];
      if (typeof av === "number" && typeof bv === "number") return (av - bv) * mul;
      return String(av ?? "").localeCompare(String(bv ?? "")) * mul;
    });
  }, [stocks, search, stockSort]);

  function handleSort(columnKey) {
    const setter = resultView === "trades" ? setTradeSort : setStockSort;
    setter((prev) => {
      if (prev.key === columnKey) {
        return { key: columnKey, direction: prev.direction === "asc" ? "desc" : "asc" };
      }
      const isText = ["symbol", "company", "status", "exit_reason", "entry_date", "exit_date"].includes(columnKey);
      return { key: columnKey, direction: isText ? "asc" : "desc" };
    });
  }

  function exportCsv() {
    if (!result) return;
    const rows = resultView === "trades" ? filteredTrades : filteredStocks;
    if (!rows.length) return;
    const headers = Object.keys(rows[0]);
    const csvLines = [
      headers.join(","),
      ...rows.map((row) => headers.map((h) => csvEscape(row[h])).join(",")),
    ];
    const blob = new Blob([csvLines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `sleeping_backtest_${resultView}_${summary?.start_date || "run"}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const usesUtBot = params.strategyMode === "ut_bot" || params.strategyMode === "sleeping_ut_bot";
  const usesSleepingFilters = params.strategyMode !== "ut_bot";
  const activeModeMeta = STRATEGY_MODES.find((m) => m.id === params.strategyMode) || STRATEGY_MODES[0];

  return (
    <div className="signals-page">
      <section className="signals-control-card">
        <div className="signals-card-heading">
          <div>
            <span className="card-overline">PINE SCRIPT STRATEGY · PORTFOLIO SIMULATOR</span>
            <h2>{activeModeMeta.label}</h2>
            <p>{activeModeMeta.desc}</p>
          </div>
          <span className="provider-badge">
            <span className="live-dot" /> UPSTOX V3 DAILY
          </span>
        </div>

        <div className="preset-row">
          <span className="preset-label">STRATEGY</span>
          {STRATEGY_MODES.map((mode) => (
            <button
              key={mode.id}
              type="button"
              className={`preset-chip ${params.strategyMode === mode.id ? "active" : ""}`}
              onClick={() => updateParam("strategyMode", mode.id)}
            >
              {mode.label}
            </button>
          ))}
        </div>

        <div className="preset-row">
          <span className="preset-label">PRESETS</span>
          {BACKTEST_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className="preset-chip"
              onClick={() => applyPreset(preset)}
            >
              {preset.label}
            </button>
          ))}
        </div>

        <form onSubmit={runBacktest}>
          <div className="live-strategy-grid">
            <label className="signal-input symbol-input-wide">
              <span>Stocks (blank = Nifty 100)</span>
              <div>
                <input
                  type="text"
                  value={params.symbols}
                  placeholder="Leave empty for Nifty 100, or e.g. RELIANCE,TCS,INFY"
                  onChange={(e) => updateParam("symbols", e.target.value)}
                />
              </div>
            </label>

            <label className="signal-input">
              <span>Backtest Period</span>
              <div>
                <input
                  type="number"
                  step="0.5"
                  min={0.5}
                  max={5}
                  value={params.years}
                  onChange={(e) => updateParam("years", Number(e.target.value) || 2)}
                />
                <small>yrs</small>
              </div>
            </label>

            <label className="signal-input">
              <span>Max Stocks</span>
              <div>
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={params.maxStocks}
                  disabled={Boolean(params.symbols.trim())}
                  onChange={(e) => updateParam("maxStocks", Number(e.target.value) || 100)}
                />
                <small>NSE</small>
              </div>
            </label>

            <label className="signal-input">
              <span>Initial Capital</span>
              <div>
                <input
                  type="number"
                  min={1000}
                  step={10000}
                  value={params.initialCapital}
                  onChange={(e) => updateParam("initialCapital", Number(e.target.value) || 100000)}
                />
                <small>INR</small>
              </div>
            </label>

            <label className="signal-input">
              <span>Allocation / Trade</span>
              <div>
                <input
                  type="number"
                  min={1}
                  max={100}
                  step={1}
                  value={params.positionPct}
                  onChange={(e) => updateParam("positionPct", Number(e.target.value) || 10)}
                />
                <small>% eq</small>
              </div>
            </label>

            <label className="signal-input">
              <span>One-Way Fee / Slippage</span>
              <div>
                <input
                  type="number"
                  min={0}
                  max={5}
                  step={0.05}
                  value={params.feePct}
                  onChange={(e) => updateParam("feePct", Number(e.target.value) || 0)}
                />
                <small>%</small>
              </div>
            </label>

            {params.strategyMode === "sleeping_stock" && (
              <label className="signal-input">
                <span>RSI Band</span>
                <div className="dual-input-row">
                  <input
                    type="number"
                    min={1}
                    max={99}
                    value={params.rsiMin}
                    onChange={(e) => updateParam("rsiMin", Number(e.target.value))}
                    aria-label="Minimum RSI"
                  />
                  <small>to</small>
                  <input
                    type="number"
                    min={1}
                    max={99}
                    value={params.rsiMax}
                    onChange={(e) => updateParam("rsiMax", Number(e.target.value))}
                    aria-label="Maximum RSI"
                  />
                </div>
              </label>
            )}
          </div>

          {usesUtBot && (
            <div className="live-strategy-grid backtest-advanced-grid">
              <label className="signal-input">
                <span>UT Key Value (a · Sensitivity)</span>
                <div>
                  <input
                    type="number"
                    min={0.1}
                    max={20}
                    step={0.1}
                    value={params.utKeyValue}
                    onChange={(e) => updateParam("utKeyValue", Number(e.target.value) || 1)}
                  />
                  <small>sens</small>
                </div>
              </label>

              <label className="signal-input">
                <span>UT ATR Period (c)</span>
                <div>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={params.utAtrPeriod}
                    onChange={(e) => updateParam("utAtrPeriod", Number(e.target.value) || 10)}
                  />
                  <small>bars</small>
                </div>
              </label>

              <label className="signal-input">
                <span>Signals from Heikin Ashi (h)</span>
                <button
                  type="button"
                  className={`heikin-toggle ${params.utUseHeikin ? "active" : ""}`}
                  onClick={() => updateParam("utUseHeikin", !params.utUseHeikin)}
                >
                  {params.utUseHeikin ? "Heikin Ashi: ON" : "Heikin Ashi: OFF (Close)"}
                </button>
              </label>
            </div>
          )}

          {usesSleepingFilters && showAdvanced && (
            <div className="live-strategy-grid backtest-advanced-grid">
              <label className="signal-input">
                <span>RSI Length</span>
                <div>
                  <input
                    type="number"
                    min={2}
                    max={100}
                    value={params.rsiLength}
                    onChange={(e) => updateParam("rsiLength", Number(e.target.value) || 14)}
                  />
                  <small>bars</small>
                </div>
              </label>

              <label className="signal-input">
                <span>50 DMA (Fast)</span>
                <div>
                  <input
                    type="number"
                    min={5}
                    max={200}
                    value={params.fastLength}
                    onChange={(e) => updateParam("fastLength", Number(e.target.value) || 50)}
                  />
                  <small>DMA</small>
                </div>
              </label>

              <label className="signal-input">
                <span>200 DMA (Slow)</span>
                <div>
                  <input
                    type="number"
                    min={10}
                    max={400}
                    value={params.slowLength}
                    onChange={(e) => updateParam("slowLength", Number(e.target.value) || 200)}
                  />
                  <small>DMA</small>
                </div>
              </label>

              <label className="signal-input">
                <span>Golden Cross Window</span>
                <div>
                  <input
                    type="number"
                    min={1}
                    max={300}
                    value={params.goldenCrossBars}
                    onChange={(e) => updateParam("goldenCrossBars", Number(e.target.value) || 60)}
                  />
                  <small>bars</small>
                </div>
              </label>

              <label className="signal-input">
                <span>Resistance Lookback</span>
                <div>
                  <input
                    type="number"
                    min={2}
                    max={5}
                    value={params.resistanceYears}
                    onChange={(e) => updateParam("resistanceYears", Number(e.target.value) || 3)}
                  />
                  <small>yrs</small>
                </div>
              </label>

              <label className="signal-input">
                <span>Retest Window</span>
                <div>
                  <input
                    type="number"
                    min={1}
                    max={120}
                    value={params.retestWindow}
                    onChange={(e) => updateParam("retestWindow", Number(e.target.value) || 20)}
                  />
                  <small>days</small>
                </div>
              </label>

              <label className="signal-input">
                <span>Retest Tolerance</span>
                <div>
                  <input
                    type="number"
                    min={0.1}
                    max={20}
                    step={0.1}
                    value={params.retestTolerance}
                    onChange={(e) => updateParam("retestTolerance", Number(e.target.value) || 2.0)}
                  />
                  <small>%</small>
                </div>
              </label>

              <label className="signal-input">
                <span>ATR Stop Multiplier</span>
                <div>
                  <input
                    type="number"
                    min={0.5}
                    max={10}
                    step={0.1}
                    value={params.atrMultiplier}
                    onChange={(e) => updateParam("atrMultiplier", Number(e.target.value) || 2.0)}
                  />
                  <small>x</small>
                </div>
              </label>

              <label className="signal-input">
                <span>Breakout Volume</span>
                <div>
                  <input
                    type="number"
                    min={1}
                    max={10}
                    step={0.1}
                    value={params.volumeMultiple}
                    onChange={(e) => updateParam("volumeMultiple", Number(e.target.value) || 1.5)}
                  />
                  <small>x 20D</small>
                </div>
              </label>

              <label className="signal-input">
                <span>2Y Return Range (%)</span>
                <div className="dual-input-row">
                  <input
                    type="number"
                    value={params.min2YReturn}
                    onChange={(e) => updateParam("min2YReturn", Number(e.target.value))}
                  />
                  <small>to</small>
                  <input
                    type="number"
                    value={params.max2YReturn}
                    onChange={(e) => updateParam("max2YReturn", Number(e.target.value))}
                  />
                </div>
              </label>

              <label className="signal-input">
                <span>5Y Return Range (%)</span>
                <div className="dual-input-row">
                  <input
                    type="number"
                    value={params.min5YReturn}
                    onChange={(e) => updateParam("min5YReturn", Number(e.target.value))}
                  />
                  <small>to</small>
                  <input
                    type="number"
                    value={params.max5YReturn}
                    onChange={(e) => updateParam("max5YReturn", Number(e.target.value))}
                  />
                </div>
              </label>
            </div>
          )}

          <div className="live-actions-row">
            <button type="submit" className="generate-button" disabled={loading}>
              {loading ? <span className="spinner" /> : <Play size={15} />}
              {loading ? "Running backtest…" : "Run Backtest"}
            </button>

            {usesSleepingFilters && (
              <button
                type="button"
                className="outline-button"
                onClick={() => setShowAdvanced((prev) => !prev)}
              >
                <SlidersHorizontal size={14} />
                {showAdvanced ? "Hide Sleeping Filters" : "Sleeping Filters"}
                {showAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              </button>
            )}

            <button
              type="button"
              className={`icon-toggle-btn ${params.refreshCache ? "active" : ""}`}
              onClick={() => updateParam("refreshCache", !params.refreshCache)}
              title="Re-download daily candles from Upstox instead of reading local cache"
            >
              <History size={14} />
              {params.refreshCache ? "Refreshing cache" : "Use candle cache"}
            </button>

            {summary && (
              <span className="scan-time" style={{ marginLeft: "auto" }}>
                Window: {summary.start_date} to {summary.end_date} ·{" "}
                {result.used_cache ? "Cached candles" : "Fresh from Upstox"}
              </span>
            )}
          </div>
        </form>

        {error && <div className="signals-error">{error}</div>}
      </section>

      {summary && (
        <>
          <div className="signals-summary">
            <div className={`signal-stat pnl-highlight ${summary.overall_net_pnl >= 0 ? "pos" : "neg"}`}>
              <span
                className={`signal-stat-icon ${
                  summary.overall_net_pnl >= 0 ? "bullish-icon" : "bearish-icon"
                }`}
              >
                {summary.overall_net_pnl >= 0 ? <TrendingUp size={17} /> : <TrendingDown size={17} />}
              </span>
              <div>
                <span>Overall Net P&amp;L</span>
                <strong className={summary.overall_net_pnl >= 0 ? "pnl-text-pos" : "pnl-text-neg"}>
                  {formatSignedINR(summary.overall_net_pnl)} ({summary.overall_return_pct >= 0 ? "+" : ""}
                  {summary.overall_return_pct}%)
                </strong>
                <small className="stat-sub">
                  {formatINR(summary.initial_capital)} → {formatINR(summary.final_equity)}
                </small>
              </div>
            </div>

            <div className="signal-stat">
              <span className="signal-stat-icon">
                <Wallet size={17} />
              </span>
              <div>
                <span>Realized / Unrealized</span>
                <strong>{formatSignedINR(summary.realized_pnl)}</strong>
                <small className="stat-sub">
                  Open MTM: {formatSignedINR(summary.unrealized_pnl)} · Fees: {formatINR(summary.total_fees)}
                </small>
              </div>
            </div>

            <div className="signal-stat">
              <span className="signal-stat-icon bullish-icon">
                <Activity size={17} />
              </span>
              <div>
                <span>Trades &amp; Win Rate</span>
                <strong>
                  {summary.total_trades} trades ({summary.win_rate_pct}%)
                </strong>
                <small className="stat-sub">
                  {summary.winning_trades}W / {summary.losing_trades}L · PF: {summary.profit_factor} · Avg{" "}
                  {summary.avg_holding_days}d
                </small>
              </div>
            </div>

            <div className="signal-stat">
              <span className="signal-stat-icon bearish-icon">
                <TrendingDown size={17} />
              </span>
              <div>
                <span>CAGR &amp; Max Drawdown</span>
                <strong>
                  {summary.cagr_pct}% CAGR · -{summary.max_drawdown_pct}% DD
                </strong>
                <small className="stat-sub">
                  Max DD: {formatINR(summary.max_drawdown_amount)} · {summary.stocks_evaluated} stocks
                </small>
              </div>
            </div>
          </div>

          <EquityCurveChart
            equityCurve={result.equity_curve}
            initialCapital={summary.initial_capital}
          />

          {funnel && (
            <section className="signals-results-card funnel-card">
              {summary.strategy_mode === "ut_bot" ? (
                <div className="funnel-strip">
                  <div className="funnel-item">
                    <span>Stock-Days</span>
                    <strong>{funnel.bars_evaluated.toLocaleString("en-IN")}</strong>
                  </div>
                  <div className="funnel-item">
                    <span>UT Key Value (a)</span>
                    <strong>{summary.ut_key_value}</strong>
                  </div>
                  <div className="funnel-item">
                    <span>UT ATR Period (c)</span>
                    <strong>{summary.ut_atr_period}</strong>
                  </div>
                  <div className="funnel-item">
                    <span>Heikin Ashi</span>
                    <strong>{summary.ut_use_heikin ? "ON" : "OFF"}</strong>
                  </div>
                  <div className="funnel-item">
                    <span>UT Bot Buy Signals</span>
                    <strong>{(funnel.ut_buy_signals ?? 0).toLocaleString("en-IN")}</strong>
                  </div>
                  <div className="funnel-item">
                    <span>UT Bot Sell Signals</span>
                    <strong>{(funnel.ut_sell_signals ?? 0).toLocaleString("en-IN")}</strong>
                  </div>
                  <div className="funnel-item accent">
                    <span>Trades Executed</span>
                    <strong>{summary.total_trades}</strong>
                  </div>
                </div>
              ) : (
                <div className="funnel-strip">
                  <div className="funnel-item">
                    <span>Stock-Days</span>
                    <strong>{funnel.bars_evaluated.toLocaleString("en-IN")}</strong>
                  </div>
                  <div className="funnel-item">
                    <span>Sleeping (2Y/5Y)</span>
                    <strong>{funnel.sleeping_bars.toLocaleString("en-IN")}</strong>
                  </div>
                  <div className="funnel-item">
                    <span>
                      GC ({summary.fast_length}/{summary.slow_length}) ≤{summary.golden_cross_bars}d
                    </span>
                    <strong>{funnel.trend_ok_bars.toLocaleString("en-IN")}</strong>
                  </div>
                  <div className="funnel-item">
                    <span>
                      {summary.strategy_mode === "sleeping_ut_bot"
                        ? `UT Buy Signals (a=${summary.ut_key_value})`
                        : `RSI(${summary.rsi_length}) [${summary.rsi_min}–${summary.rsi_max}]`}
                    </span>
                    <strong>
                      {summary.strategy_mode === "sleeping_ut_bot"
                        ? (funnel.ut_buy_signals ?? 0).toLocaleString("en-IN")
                        : funnel.momentum_ok_bars.toLocaleString("en-IN")}
                    </strong>
                  </div>
                  <div className="funnel-item">
                    <span>
                      {summary.strategy_mode === "sleeping_ut_bot" ? "UT Sell Signals" : "Breakouts"}
                    </span>
                    <strong>
                      {summary.strategy_mode === "sleeping_ut_bot"
                        ? (funnel.ut_sell_signals ?? 0).toLocaleString("en-IN")
                        : funnel.breakout_signals}
                    </strong>
                  </div>
                  <div className="funnel-item">
                    <span>
                      {summary.strategy_mode === "sleeping_ut_bot" ? "Skipped (No Cash)" : "Retest Touches"}
                    </span>
                    <strong>
                      {summary.strategy_mode === "sleeping_ut_bot"
                        ? summary.skipped_no_cash
                        : funnel.retest_touches}
                    </strong>
                  </div>
                  <div className="funnel-item accent">
                    <span>
                      {summary.strategy_mode === "sleeping_ut_bot" ? "Trades Executed" : "Retest Entries"}
                    </span>
                    <strong>
                      {summary.strategy_mode === "sleeping_ut_bot"
                        ? summary.total_trades
                        : funnel.retest_entries}
                    </strong>
                  </div>
                </div>
              )}
            </section>
          )}

          <section className="signals-results-card">
            <div className="results-heading">
              <div>
                <span className="card-overline">BACKTEST LEDGER</span>
                <h2>{resultView === "trades" ? "Executed Trades" : "Per-Stock Performance"}</h2>
              </div>
              <div className="results-heading-meta">
                <div className="segmented-filter">
                  <button
                    type="button"
                    className={`filter-pill ${resultView === "trades" ? "active" : ""}`}
                    onClick={() => setResultView("trades")}
                  >
                    Trades <span className="filter-count">{trades.length}</span>
                  </button>
                  <button
                    type="button"
                    className={`filter-pill ${resultView === "stocks" ? "active" : ""}`}
                    onClick={() => setResultView("stocks")}
                  >
                    Stocks <span className="filter-count">{stocks.length}</span>
                  </button>
                </div>
              </div>
            </div>

            <div className="results-toolbar">
              <div className="results-search">
                <Search size={14} />
                <input
                  type="text"
                  placeholder="Filter by ticker or company…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                {search && (
                  <button
                    type="button"
                    className="clear-search-btn"
                    onClick={() => setSearch("")}
                    aria-label="Clear search"
                  >
                    <X size={13} />
                  </button>
                )}
              </div>

              {resultView === "trades" && (
                <div className="segmented-filter">
                  {[
                    { id: "all", label: "All", cls: "" },
                    { id: "wins", label: "Wins", cls: "bullish" },
                    { id: "losses", label: "Losses", cls: "bearish" },
                    { id: "open", label: "Open", cls: "" },
                  ].map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`filter-pill ${item.cls} ${tradeFilter === item.id ? "active" : ""}`}
                      onClick={() => setTradeFilter(item.id)}
                    >
                      <Filter size={11} />
                      {item.label}
                    </button>
                  ))}
                </div>
              )}

              <div className="toolbar-spacer">
                <button
                  type="button"
                  className="export-button"
                  onClick={exportCsv}
                  disabled={
                    resultView === "trades" ? filteredTrades.length === 0 : filteredStocks.length === 0
                  }
                >
                  <Download size={14} /> Export CSV
                </button>
              </div>
            </div>

            {resultView === "trades" ? (
              filteredTrades.length === 0 ? (
                <div className="empty-state">
                  <p>
                    {trades.length === 0
                      ? "No trades triggered under these filters. Check the Signal Funnel above or try the 'Relaxed Retest RSI' preset."
                      : "No trades match the current search/filter."}
                  </p>
                </div>
              ) : (
                <div className="signals-table-wrap">
                  <table className="signals-table">
                    <thead>
                      <tr>
                        <th>
                          <SortButton label="Symbol" columnKey="symbol" sortConfig={tradeSort} onSort={handleSort} />
                        </th>
                        <th>
                          <SortButton label="Status" columnKey="status" sortConfig={tradeSort} onSort={handleSort} />
                        </th>
                        <th>
                          <SortButton
                            label="Entry Date"
                            columnKey="entry_date"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                          />
                        </th>
                        <th className="numeric-cell">
                          <SortButton
                            label="Entry"
                            columnKey="entry_price"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                            alignRight
                          />
                        </th>
                        <th>
                          <SortButton
                            label="Exit Date"
                            columnKey="exit_date"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                          />
                        </th>
                        <th className="numeric-cell">
                          <SortButton
                            label="Exit"
                            columnKey="exit_price"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                            alignRight
                          />
                        </th>
                        <th>
                          <SortButton
                            label="Exit Reason"
                            columnKey="exit_reason"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                          />
                        </th>
                        <th className="numeric-cell">
                          <SortButton
                            label="Net P&L"
                            columnKey="net_pnl"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                            alignRight
                          />
                        </th>
                        <th className="numeric-cell">
                          <SortButton
                            label="Return"
                            columnKey="return_pct"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                            alignRight
                          />
                        </th>
                        <th className="numeric-cell">
                          <SortButton
                            label="Days"
                            columnKey="holding_days"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                            alignRight
                          />
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredTrades.map((t, idx) => (
                        <tr key={`${t.symbol}-${t.entry_date}-${idx}`}>
                          <td>
                            <span className="ticker-label">{t.symbol}</span>
                          </td>
                          <td>
                            <span
                              className={`crossover-pill ${
                                t.status === "CLOSED"
                                  ? t.net_pnl >= 0
                                    ? "bullish"
                                    : "bearish"
                                  : ""
                              }`}
                            >
                              {t.status}
                            </span>
                          </td>
                          <td className="date-label">{t.entry_date}</td>
                          <td className="numeric-cell price-label">{formatINR(t.entry_price)}</td>
                          <td className="date-label">{t.exit_date}</td>
                          <td className="numeric-cell price-label">{formatINR(t.exit_price)}</td>
                          <td>{t.exit_reason}</td>
                          <td className="numeric-cell">
                            <span className={`spread-badge ${t.net_pnl >= 0 ? "pos" : "neg"}`}>
                              {formatSignedINR(t.net_pnl)}
                            </span>
                          </td>
                          <td className="numeric-cell">
                            <span className={`spread-badge ${t.return_pct >= 0 ? "pos" : "neg"}`}>
                              {t.return_pct >= 0 ? "+" : ""}
                              {t.return_pct}%
                            </span>
                          </td>
                          <td className="numeric-cell">{t.holding_days}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            ) : (
              <div className="signals-table-wrap">
                <table className="signals-table">
                  <thead>
                    <tr>
                      <th>
                        <SortButton label="Symbol" columnKey="symbol" sortConfig={stockSort} onSort={handleSort} />
                      </th>
                      <th>
                        <SortButton label="Company" columnKey="company" sortConfig={stockSort} onSort={handleSort} />
                      </th>
                      <th className="numeric-cell">
                        <SortButton
                          label="Breakouts"
                          columnKey="breakout_signals"
                          sortConfig={stockSort}
                          onSort={handleSort}
                          alignRight
                        />
                      </th>
                      <th className="numeric-cell">
                        <SortButton
                          label="Port. Trades"
                          columnKey="portfolio_trades"
                          sortConfig={stockSort}
                          onSort={handleSort}
                          alignRight
                        />
                      </th>
                      <th className="numeric-cell">
                        <SortButton
                          label="Portfolio P&L"
                          columnKey="portfolio_net_pnl"
                          sortConfig={stockSort}
                          onSort={handleSort}
                          alignRight
                        />
                      </th>
                      <th className="numeric-cell">
                        <SortButton
                          label="Standalone P&L"
                          columnKey="net_pnl"
                          sortConfig={stockSort}
                          onSort={handleSort}
                          alignRight
                        />
                      </th>
                      <th className="numeric-cell">
                        <SortButton
                          label="Win Rate"
                          columnKey="win_rate_pct"
                          sortConfig={stockSort}
                          onSort={handleSort}
                          alignRight
                        />
                      </th>
                      <th className="numeric-cell">
                        <SortButton
                          label="Max DD"
                          columnKey="max_drawdown_pct"
                          sortConfig={stockSort}
                          onSort={handleSort}
                          alignRight
                        />
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredStocks.map((s) => (
                      <tr key={s.symbol}>
                        <td>
                          <span className="ticker-label">{s.symbol}</span>
                        </td>
                        <td>
                          <span className="company-label">{s.company}</span>
                        </td>
                        <td className="numeric-cell">{s.breakout_signals}</td>
                        <td className="numeric-cell">{s.portfolio_trades}</td>
                        <td className="numeric-cell">
                          <span
                            className={`spread-badge ${
                              s.portfolio_net_pnl > 0 ? "pos" : s.portfolio_net_pnl < 0 ? "neg" : ""
                            }`}
                          >
                            {formatSignedINR(s.portfolio_net_pnl)}
                          </span>
                        </td>
                        <td className="numeric-cell">
                          <span className={`spread-badge ${s.net_pnl > 0 ? "pos" : s.net_pnl < 0 ? "neg" : ""}`}>
                            {formatSignedINR(s.net_pnl)}
                          </span>
                        </td>
                        <td className="numeric-cell">{s.win_rate_pct}%</td>
                        <td className="numeric-cell">-{s.max_drawdown_pct}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {(result.insufficient_history_symbols?.length > 0 || result.missing_symbols?.length > 0) && (
              <div className="results-footnote">
                {result.missing_symbols?.length > 0 && (
                  <span>Unmatched NSE equity tickers skipped: {result.missing_symbols.join(", ")}</span>
                )}
                {result.insufficient_history_symbols?.length > 0 && (
                  <span>
                    Stocks with &lt;5Y Upstox history (skipped by 5Y sleeping filter):{" "}
                    {result.insufficient_history_symbols.join(", ")}
                  </span>
                )}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
