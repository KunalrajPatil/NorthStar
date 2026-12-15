import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Clock,
  Download,
  Filter,
  Pause,
  Play,
  Radio,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
  Wallet,
  X,
} from "lucide-react";
import { NumericInput } from "./NumericInput";
import { apiFetch } from "../utils/api";
import { exportObjectsToCsv } from "../utils/csv";

const TIMEFRAME_OPTIONS = [
  { value: "1m", label: "1m" },
  { value: "3m", label: "3m" },
  { value: "5m", label: "5m" },
  { value: "15m", label: "15m" },
  { value: "30m", label: "30m" },
  { value: "60m", label: "60m" },
  { value: "1D", label: "1D" },
];

const STRATEGY_PRESETS = [
  {
    id: "beml-1m",
    label: "BEML 1m Default (8 / 4 / +1 per +3)",
    patch: {
      symbols: "BEML",
      timeframe: "1m",
      lookbackDays: 10,
      keyValue: 6.0,
      atrPeriod: 2,
      targetPts: 8.0,
      initialSlPts: 4.0,
      trailStepPts: 3.0,
      trailShiftPts: 1.0,
      qty: 1,
    },
  },
  {
    id: "intraday-5m",
    label: "5m Intraday (15 / 8 / +2 per +5)",
    patch: {
      timeframe: "5m",
      lookbackDays: 20,
      keyValue: 5.0,
      atrPeriod: 5,
      targetPts: 15.0,
      initialSlPts: 8.0,
      trailStepPts: 5.0,
      trailShiftPts: 2.0,
    },
  },
  {
    id: "daily-swing",
    label: "1D Swing (40 / 20 / +5 per +10)",
    patch: {
      timeframe: "1D",
      lookbackDays: 365,
      keyValue: 3.0,
      atrPeriod: 10,
      targetPts: 40.0,
      initialSlPts: 20.0,
      trailStepPts: 10.0,
      trailShiftPts: 5.0,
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

function TslEquityChart({ equityCurve, initialCapital }) {
  const [hoverIdx, setHoverIdx] = useState(null);
  if (!equityCurve || equityCurve.length < 2) return null;

  const width = 920;
  const height = 210;
  const padLeft = 72;
  const padRight = 18;
  const padTop = 18;
  const padBottom = 28;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const values = equityCurve.map((pt) => Number(pt.total_equity));
  const minVal = Math.min(...values, initialCapital);
  const maxVal = Math.max(...values, initialCapital);
  const span = maxVal - minVal || Math.max(initialCapital * 0.002, 1);
  const yMin = minVal - span * 0.1;
  const yMax = maxVal + span * 0.1;
  const yRange = yMax - yMin || 1;

  const toX = (idx) => padLeft + (idx / Math.max(equityCurve.length - 1, 1)) * plotW;
  const toY = (val) => padTop + (1 - (val - yMin) / yRange) * plotH;

  const linePoints = equityCurve
    .map((pt, i) => `${toX(i).toFixed(1)},${toY(Number(pt.total_equity)).toFixed(1)}`)
    .join(" ");

  const baselineY = toY(initialCapital);
  const isPositive = values[values.length - 1] >= initialCapital;
  const strokeColor = isPositive ? "#5ce0b8" : "#f38ba0";
  const areaPoints = `${toX(0).toFixed(1)},${(padTop + plotH).toFixed(1)} ${linePoints} ${toX(
    equityCurve.length - 1
  ).toFixed(1)},${(padTop + plotH).toFixed(1)}`;

  const safeIdx = hoverIdx !== null ? Math.min(hoverIdx, equityCurve.length - 1) : equityCurve.length - 1;
  const active = equityCurve[safeIdx];
  const activeX = toX(safeIdx);
  const activeY = toY(Number(active.total_equity));

  function handleMouseMove(event) {
    const rect = event.currentTarget.getBoundingClientRect();
    const relX = ((event.clientX - rect.left) / rect.width) * width;
    const ratio = Math.max(0, Math.min(1, (relX - padLeft) / plotW));
    setHoverIdx(Math.round(ratio * (equityCurve.length - 1)));
  }

  return (
    <section className="signals-results-card equity-card">
      <div className="results-heading">
        <div>
          <span className="card-overline">STRATEGY EQUITY CURVE</span>
          <h2>
            {formatINR(active.total_equity)}{" "}
            <span className={`equity-delta ${active.net_pnl >= 0 ? "pos" : "neg"}`}>
              ({formatSignedINR(active.net_pnl)} / {active.return_pct >= 0 ? "+" : ""}
              {active.return_pct}%)
            </span>
          </h2>
        </div>
        <div className="results-heading-meta">
          <span className="scan-time">{active.date}</span>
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
            <linearGradient id="tslEquityGrad" x1="0" y1="0" x2="0" y2="1">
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
                  {val.toLocaleString("en-IN", { maximumFractionDigits: 1 })}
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
          <polygon points={areaPoints} fill="url(#tslEquityGrad)" />
          <polyline fill="none" stroke={strokeColor} strokeWidth="2.1" points={linePoints} />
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
          <text x={width - padRight} y={height - 6} textAnchor="end" className="equity-axis-label">
            {equityCurve[equityCurve.length - 1].date}
          </text>
        </svg>
      </div>
    </section>
  );
}

export function UtBotTslPanel({ tslState, onTslUpdate }) {
  const { mode = "backtest", params, result, paper, autoRefresh } = tslState;
  const [loading, setLoading] = useState(false);
  const [paperBusy, setPaperBusy] = useState(false);
  const [error, setError] = useState("");
  const [countdown, setCountdown] = useState(60);
  const [paperCountdown, setPaperCountdown] = useState(20);
  const [resultView, setResultView] = useState("trades");
  const [paperLedgerView, setPaperLedgerView] = useState("trades");
  const [sideFilter, setSideFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [tradeSort, setTradeSort] = useState({ key: "entry_time", direction: "desc" });
  const runningRef = useRef(false);
  const paperBusyRef = useRef(false);

  const validateStrategyParams = useCallback(
    (requireLookback) => {
      if (!params.symbols.trim()) {
        return "Enter at least one NSE stock symbol (e.g. BEML).";
      }
      const requiredNums = [
        params.keyValue,
        params.atrPeriod,
        params.targetPts,
        params.initialSlPts,
        params.trailStepPts,
        params.trailShiftPts,
        params.qty,
        params.initialCapital,
        params.feePct,
      ];
      if (requireLookback) requiredNums.push(params.lookbackDays);
      if (requiredNums.some((v) => v === "" || !Number.isFinite(Number(v)))) {
        return "Please enter valid numbers for all strategy parameters.";
      }
      if (params.keyValue < 0.1 || params.keyValue > 30) {
        return "UT Key Value must be between 0.1 and 30.";
      }
      if (params.atrPeriod < 1 || params.atrPeriod > 100) {
        return "ATR Period must be between 1 and 100.";
      }
      if (
        params.targetPts < 0.5 ||
        params.initialSlPts < 0.5 ||
        params.trailStepPts < 0.5 ||
        params.trailShiftPts < 0.1
      ) {
        return "Target, Initial SL, Trail Step must be >= 0.5 pts and SL Shift >= 0.1 pts.";
      }
      if (requireLookback) {
        const maxDays = params.timeframe === "1D" ? 730 : 90;
        if (params.lookbackDays < 1 || params.lookbackDays > maxDays) {
          return `Lookback days for ${params.timeframe} must be between 1 and ${maxDays}.`;
        }
      }
      return "";
    },
    [params]
  );

  function updateParam(key, value) {
    onTslUpdate((prev) => ({
      ...prev,
      params: { ...prev.params, [key]: value },
    }));
  }

  function applyPreset(preset) {
    setError("");
    onTslUpdate((prev) => ({
      ...prev,
      params: { ...prev.params, ...preset.patch },
    }));
  }

  const fetchPaperSnapshot = useCallback(async () => {
    try {
      const response = await apiFetch("/api/strategy/ut-bot-tsl/paper");
      if (response.ok) {
        const data = await response.json();
        onTslUpdate((prev) => ({ ...prev, paper: data }));
      }
    } catch {
      // Ignore silent status check errors on mount.
    }
  }, [onTslUpdate]);

  useEffect(() => {
    fetchPaperSnapshot();
  }, [fetchPaperSnapshot]);

  const runStrategy = useCallback(async () => {
    if (runningRef.current) return;
    const validationError = validateStrategyParams(true);
    if (validationError) {
      setError(validationError);
      return;
    }

    runningRef.current = true;
    setLoading(true);
    setError("");
    try {
      const query = new URLSearchParams({
        symbols: params.symbols.trim(),
        timeframe: params.timeframe,
        lookback_days: String(params.lookbackDays),
        key_value: String(params.keyValue),
        atr_period: String(params.atrPeriod),
        target_pts: String(params.targetPts),
        initial_sl_pts: String(params.initialSlPts),
        trail_step_pts: String(params.trailStepPts),
        trail_shift_pts: String(params.trailShiftPts),
        qty: String(params.qty),
        initial_capital: String(params.initialCapital),
        fee_pct: String(params.feePct),
      });
      const response = await apiFetch(`/api/strategy/ut-bot-tsl?${query}`);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(
          Array.isArray(data.detail) ? "Check strategy settings and try again." : data.detail || "Run failed."
        );
      }
      onTslUpdate((prev) => ({ ...prev, result: data }));
      setCountdown(60);
    } catch (err) {
      setError(err.message || "Could not reach the local backend.");
    } finally {
      runningRef.current = false;
      setLoading(false);
    }
  }, [params, onTslUpdate, validateStrategyParams]);

  const tickPaper = useCallback(
    async (replay = false) => {
      if (paperBusyRef.current) return;
      paperBusyRef.current = true;
      setPaperBusy(true);
      setError("");
      try {
        const response = await apiFetch(
          `/api/strategy/ut-bot-tsl/paper/tick?replay=${replay ? "true" : "false"}`,
          { method: "POST" }
        );
        const data = await response.json();
        if (!response.ok) {
          throw new Error(data.detail || "Paper trading sync failed.");
        }
        onTslUpdate((prev) => ({ ...prev, paper: data }));
        setPaperCountdown(20);
      } catch (err) {
        setError(err.message || "Could not sync live paper trades.");
      } finally {
        paperBusyRef.current = false;
        setPaperBusy(false);
      }
    },
    [onTslUpdate]
  );

  async function startPaperTrading() {
    const validationError = validateStrategyParams(false);
    if (validationError) {
      setError(validationError);
      return;
    }
    paperBusyRef.current = true;
    setPaperBusy(true);
    setError("");
    try {
      const response = await apiFetch("/api/strategy/ut-bot-tsl/paper/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          symbols: params.symbols.trim(),
          timeframe: params.timeframe,
          key_value: params.keyValue,
          atr_period: params.atrPeriod,
          target_pts: params.targetPts,
          initial_sl_pts: params.initialSlPts,
          trail_step_pts: params.trailStepPts,
          trail_shift_pts: params.trailShiftPts,
          qty: params.qty,
          initial_capital: params.initialCapital,
          fee_pct: params.feePct,
          market_hours_only: params.marketHoursOnly,
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(
          Array.isArray(data.detail) ? "Check strategy settings and try again." : data.detail || "Start failed."
        );
      }
      onTslUpdate((prev) => ({ ...prev, mode: "paper", paper: data }));
      setPaperCountdown(20);
    } catch (err) {
      setError(err.message || "Could not start paper trading.");
    } finally {
      paperBusyRef.current = false;
      setPaperBusy(false);
    }
  }

  async function stopPaperTrading() {
    setPaperBusy(true);
    setError("");
    try {
      const response = await apiFetch("/api/strategy/ut-bot-tsl/paper/stop", { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not pause paper trading.");
      onTslUpdate((prev) => ({ ...prev, paper: data }));
    } catch (err) {
      setError(err.message || "Could not pause paper trading.");
    } finally {
      setPaperBusy(false);
    }
  }

  async function resetPaperAccount() {
    setPaperBusy(true);
    setError("");
    try {
      const response = await apiFetch(
        `/api/strategy/ut-bot-tsl/paper/reset?initial_capital=${encodeURIComponent(
          params.initialCapital
        )}`,
        { method: "POST" }
      );
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not reset paper account.");
      onTslUpdate((prev) => ({ ...prev, paper: data }));
    } catch (err) {
      setError(err.message || "Could not reset paper account.");
    } finally {
      setPaperBusy(false);
    }
  }

  async function manualClosePaperPosition(symbol) {
    setPaperBusy(true);
    setError("");
    try {
      const response = await apiFetch(
        `/api/strategy/ut-bot-tsl/paper/close?symbol=${encodeURIComponent(symbol)}`,
        { method: "POST" }
      );
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || `Could not square off ${symbol}.`);
      onTslUpdate((prev) => ({ ...prev, paper: data }));
    } catch (err) {
      setError(err.message || "Could not close paper position.");
    } finally {
      setPaperBusy(false);
    }
  }

  // Backtest 60s auto-refresh loop
  useEffect(() => {
    if (!autoRefresh || mode !== "backtest") return undefined;
    const timer = setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          runStrategy();
          return 60;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [autoRefresh, mode, runStrategy]);

  // Live Paper Trading 20s poll loop while enabled
  useEffect(() => {
    if (!paper?.enabled) return undefined;
    const timer = setInterval(() => {
      setPaperCountdown((prev) => {
        if (prev <= 1) {
          tickPaper(false);
          return 20;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [paper?.enabled, tickPaper]);

  const trades = useMemo(() => result?.trades || [], [result]);
  const stocks = useMemo(() => result?.stocks || [], [result]);
  const currentStates = useMemo(() => result?.current_states || [], [result]);
  const summary = result?.summary || null;

  const filteredTrades = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = trades.filter((t) => {
      if (sideFilter === "long" && t.side !== "LONG") return false;
      if (sideFilter === "short" && t.side !== "SHORT") return false;
      if (sideFilter === "wins" && t.net_pnl <= 0) return false;
      if (sideFilter === "losses" && t.net_pnl > 0) return false;
      if (!q) return true;
      return (
        t.symbol.toLowerCase().includes(q) ||
        (t.exit_reason || "").toLowerCase().includes(q) ||
        (t.side || "").toLowerCase().includes(q)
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
  }, [trades, sideFilter, search, tradeSort]);

  function handleSort(columnKey) {
    setTradeSort((prev) => {
      if (prev.key === columnKey) {
        return { key: columnKey, direction: prev.direction === "asc" ? "desc" : "asc" };
      }
      const isText = ["symbol", "side", "status", "exit_reason", "entry_time", "exit_time"].includes(columnKey);
      return { key: columnKey, direction: isText ? "asc" : "desc" };
    });
  }

  const paperSummary = paper?.summary || null;
  const paperOpenPositions = paper?.open_positions || [];
  const paperQuotes = paper?.latest_quotes || [];
  const paperTrades = paper?.trades || [];
  const paperOrderLog = paper?.order_log || [];

  return (
    <div className="signals-page">
      <section className="signals-control-card">
        <div className="signals-card-heading">
          <div>
            <span className="card-overline">PINE SCRIPT V5 · LONG &amp; SHORT STEPPED TSL</span>
            <h2>UT Bot Stepped Trailing SL</h2>
            <p>
              Long &amp; short reversals on UT Bot signals with adjustable timeframe, fixed points target &amp;
              initial stop loss, and stepped trailing SL (+{params.trailShiftPts} pt per +{params.trailStepPts}{" "}
              pts gained).
            </p>
          </div>
          <span className={`provider-badge ${paper?.enabled || autoRefresh ? "live-running" : ""}`}>
            <span className="live-dot" />
            {paper?.enabled ? `PAPER LIVE · ${paper.timeframe}` : `${params.timeframe} · UPSTOX V3`}
          </span>
        </div>

        <div className="preset-row">
          <span className="preset-label">MODE</span>
          <button
            type="button"
            className={`preset-chip ${mode === "backtest" ? "active" : ""}`}
            onClick={() => onTslUpdate((prev) => ({ ...prev, mode: "backtest" }))}
          >
            Backtest &amp; Signals
          </button>
          <button
            type="button"
            className={`preset-chip ${mode === "paper" ? "active" : ""}`}
            onClick={() => onTslUpdate((prev) => ({ ...prev, mode: "paper" }))}
          >
            Live Paper Trading {paper?.enabled ? "●" : ""}
          </button>
        </div>

        <div className="preset-row">
          <span className="preset-label">PRESETS</span>
          {STRATEGY_PRESETS.map((preset) => (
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

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (mode === "paper") {
              startPaperTrading();
            } else {
              runStrategy();
            }
          }}
        >
          <div className="live-strategy-grid">
            <label className="signal-input symbol-input-wide">
              <span>Stock Symbol(s)</span>
              <div>
                <input
                  type="text"
                  value={params.symbols}
                  placeholder="e.g. BEML or BEML,HAL,BEL"
                  onChange={(e) => updateParam("symbols", e.target.value)}
                />
              </div>
            </label>

            <div className="signal-input timeframe-input-wide">
              <span>Timeframe (Adjustable)</span>
              <div className="interval-pills">
                {TIMEFRAME_OPTIONS.map((tf) => (
                  <button
                    key={tf.value}
                    type="button"
                    className={`interval-pill ${params.timeframe === tf.value ? "active" : ""}`}
                    onClick={() => {
                      updateParam("timeframe", tf.value);
                      if (tf.value !== "1D" && params.lookbackDays > 90) {
                        updateParam("lookbackDays", 20);
                      } else if (tf.value === "1D" && params.lookbackDays < 30) {
                        updateParam("lookbackDays", 365);
                      }
                    }}
                  >
                    {tf.label}
                  </button>
                ))}
              </div>
            </div>

            {mode === "backtest" ? (
              <label className="signal-input">
                <span>Lookback History</span>
                <div>
                  <NumericInput
                    integer
                    value={params.lookbackDays}
                    fallback={10}
                    onChange={(val) => updateParam("lookbackDays", val)}
                  />
                  <small>days</small>
                </div>
              </label>
            ) : (
              <div className="signal-input">
                <span>Market Session Filter</span>
                <button
                  type="button"
                  className={`heikin-toggle ${params.marketHoursOnly ? "active" : ""}`}
                  onClick={() => updateParam("marketHoursOnly", !params.marketHoursOnly)}
                >
                  {params.marketHoursOnly ? "NSE Hours Only (09:15–15:30)" : "24x7 / Any Time (Test)"}
                </button>
              </div>
            )}

            <label className="signal-input">
              <span>UT Key Value (Sensitivity)</span>
              <div>
                <NumericInput
                  value={params.keyValue}
                  fallback={6.0}
                  onChange={(val) => updateParam("keyValue", val)}
                />
                <small>a</small>
              </div>
            </label>

            <label className="signal-input">
              <span>ATR Period</span>
              <div>
                <NumericInput
                  integer
                  value={params.atrPeriod}
                  fallback={2}
                  onChange={(val) => updateParam("atrPeriod", val)}
                />
                <small>bars</small>
              </div>
            </label>

            <label className="signal-input">
              <span>Target (Points)</span>
              <div>
                <NumericInput
                  value={params.targetPts}
                  fallback={8.0}
                  onChange={(val) => updateParam("targetPts", val)}
                />
                <small>pts</small>
              </div>
            </label>

            <label className="signal-input">
              <span>Initial Stop Loss (Points)</span>
              <div>
                <NumericInput
                  value={params.initialSlPts}
                  fallback={4.0}
                  onChange={(val) => updateParam("initialSlPts", val)}
                />
                <small>pts</small>
              </div>
            </label>

            <label className="signal-input">
              <span>Trailing Step Trigger</span>
              <div>
                <NumericInput
                  value={params.trailStepPts}
                  fallback={3.0}
                  onChange={(val) => updateParam("trailStepPts", val)}
                />
                <small>pts gain</small>
              </div>
            </label>

            <label className="signal-input">
              <span>SL Shift Per Step</span>
              <div>
                <NumericInput
                  value={params.trailShiftPts}
                  fallback={1.0}
                  onChange={(val) => updateParam("trailShiftPts", val)}
                />
                <small>pts shift</small>
              </div>
            </label>

            <label className="signal-input">
              <span>Qty / Trade (Fixed)</span>
              <div>
                <NumericInput
                  integer
                  value={params.qty}
                  fallback={1}
                  onChange={(val) => updateParam("qty", val)}
                />
                <small>shares</small>
              </div>
            </label>

            <label className="signal-input">
              <span>Initial Capital</span>
              <div>
                <NumericInput
                  value={params.initialCapital}
                  fallback={100000}
                  onChange={(val) => updateParam("initialCapital", val)}
                />
                <small>INR</small>
              </div>
            </label>

            <label className="signal-input">
              <span>One-Way Fee / Slippage</span>
              <div>
                <NumericInput
                  value={params.feePct}
                  fallback={0}
                  onChange={(val) => updateParam("feePct", val)}
                />
                <small>%</small>
              </div>
            </label>
          </div>

          {mode === "backtest" ? (
            <div className="live-actions-row">
              <button type="submit" className="generate-button" disabled={loading}>
                {loading ? <span className="spinner" /> : <RefreshCw size={15} />}
                {loading ? "Running strategy…" : "Run Strategy"}
              </button>

              <button
                type="button"
                className={`generate-button ${autoRefresh ? "stop-btn" : ""}`}
                onClick={() => {
                  if (!autoRefresh) runStrategy();
                  onTslUpdate((prev) => ({ ...prev, autoRefresh: !prev.autoRefresh }));
                }}
              >
                {autoRefresh ? <Pause size={15} /> : <Play size={15} />}
                {autoRefresh ? "Stop Auto-Refresh" : "Auto-Refresh (60s)"}
              </button>

              <span className="scan-time">
                Rule: SL {params.initialSlPts} pts · Target {params.targetPts} pts · Shift SL{" "}
                {params.trailShiftPts} pt every +{params.trailStepPts} pts
              </span>

              {autoRefresh && (
                <div className="countdown-track-wrap">
                  <span>Next refresh in {countdown}s</span>
                  <div className="countdown-track">
                    <div className="countdown-fill" style={{ width: `${(countdown / 60) * 100}%` }} />
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="live-actions-row">
              <button type="submit" className="generate-button" disabled={paperBusy}>
                {paperBusy ? <span className="spinner" /> : <Radio size={15} />}
                {paper?.enabled ? "Update & Keep Paper Live" : "Start Paper Trading"}
              </button>

              {paper?.enabled && (
                <button
                  type="button"
                  className="generate-button stop-btn"
                  disabled={paperBusy}
                  onClick={stopPaperTrading}
                >
                  <Pause size={15} /> Pause Paper Bot
                </button>
              )}

              <button
                type="button"
                className="outline-button"
                disabled={paperBusy}
                onClick={() => tickPaper(false)}
              >
                <RefreshCw size={14} className={paperBusy ? "spin" : ""} /> Sync Now
              </button>

              <button
                type="button"
                className="outline-button"
                disabled={paperBusy}
                onClick={() => tickPaper(true)}
                title="Replay the latest trading day's confirmed bars into your paper wallet for testing"
              >
                <Play size={14} /> Replay Today (Test)
              </button>

              <button
                type="button"
                className="outline-button"
                disabled={paperBusy}
                onClick={resetPaperAccount}
              >
                <RotateCcw size={14} /> Reset Wallet
              </button>

              {paper?.enabled && (
                <div className="countdown-track-wrap">
                  <span>Live paper poll in {paperCountdown}s</span>
                  <div className="countdown-track">
                    <div className="countdown-fill" style={{ width: `${(paperCountdown / 20) * 100}%` }} />
                  </div>
                </div>
              )}
            </div>
          )}
        </form>

        {error && <div className="signals-error">{error}</div>}
        {mode === "paper" && paper?.last_error && <div className="signals-error">{paper.last_error}</div>}
      </section>

      {mode === "paper" && paper && (
        <>
          <section className="signals-results-card funnel-card">
            <div className="paper-status-bar">
              <span className={`crossover-pill ${paper.market_open ? "bullish" : ""}`}>
                <Clock size={12} /> {paper.market_status}
              </span>
              <span className="scan-time">
                Bot: <strong>{paper.enabled ? "ARMED & LIVE" : "PAUSED"}</strong> · TF:{" "}
                <strong>{paper.timeframe}</strong> · Symbols:{" "}
                <strong>{(paper.symbols || []).join(", ")}</strong>
              </span>
              {paper.last_tick_at && (
                <span className="scan-time" style={{ marginLeft: "auto" }}>
                  Last sync: {paper.last_tick_at}
                </span>
              )}
            </div>
          </section>

          {paperSummary && (
            <div className="signals-summary">
              <div className={`signal-stat pnl-highlight ${paperSummary.overall_net_pnl >= 0 ? "pos" : "neg"}`}>
                <span
                  className={`signal-stat-icon ${
                    paperSummary.overall_net_pnl >= 0 ? "bullish-icon" : "bearish-icon"
                  }`}
                >
                  {paperSummary.overall_net_pnl >= 0 ? <TrendingUp size={17} /> : <TrendingDown size={17} />}
                </span>
                <div>
                  <span>Paper Net P&amp;L</span>
                  <strong className={paperSummary.overall_net_pnl >= 0 ? "pnl-text-pos" : "pnl-text-neg"}>
                    {formatSignedINR(paperSummary.overall_net_pnl)} (
                    {paperSummary.overall_return_pct >= 0 ? "+" : ""}
                    {paperSummary.overall_return_pct}%)
                  </strong>
                  <small className="stat-sub">
                    {formatINR(paperSummary.initial_capital)} → {formatINR(paperSummary.final_equity)}
                  </small>
                </div>
              </div>

              <div className="signal-stat">
                <span className="signal-stat-icon">
                  <Wallet size={17} />
                </span>
                <div>
                  <span>Realized / Live MTM</span>
                  <strong>{formatSignedINR(paperSummary.realized_pnl)}</strong>
                  <small className="stat-sub">
                    Open MTM: {formatSignedINR(paperSummary.unrealized_pnl)} · Fees:{" "}
                    {formatINR(paperSummary.total_fees)}
                  </small>
                </div>
              </div>

              <div className="signal-stat">
                <span className="signal-stat-icon bullish-icon">
                  <Activity size={17} />
                </span>
                <div>
                  <span>Paper Trades &amp; Win Rate</span>
                  <strong>
                    {paperSummary.closed_trades} closed ({paperSummary.win_rate_pct}%)
                  </strong>
                  <small className="stat-sub">
                    {paperSummary.winning_trades}W / {paperSummary.losing_trades}L · PF:{" "}
                    {paperSummary.profit_factor} · {paperSummary.total_points >= 0 ? "+" : ""}
                    {paperSummary.total_points} pts
                  </small>
                </div>
              </div>

              <div className="signal-stat">
                <span className="signal-stat-icon">
                  <ShieldCheck size={17} />
                </span>
                <div>
                  <span>Active Paper Positions</span>
                  <strong>{paperSummary.open_positions_count} open</strong>
                  <small className="stat-sub">
                    Qty: {paper.config?.qty} · Tgt {paper.config?.target_pts} / SL{" "}
                    {paper.config?.initial_sl_pts}
                  </small>
                </div>
              </div>
            </div>
          )}

          {paperOpenPositions.length > 0 && (
            <section className="signals-results-card">
              <div className="results-heading">
                <div>
                  <span className="card-overline">LIVE PAPER POSITIONS</span>
                  <h2>Open Positions &amp; Active Trailing SL</h2>
                </div>
              </div>
              <div className="signals-table-wrap" style={{ marginTop: 12 }}>
                <table className="signals-table">
                  <thead>
                    <tr>
                      <th>Symbol</th>
                      <th>Side</th>
                      <th>Entry Time</th>
                      <th className="numeric-cell">Entry</th>
                      <th className="numeric-cell">LTP</th>
                      <th className="numeric-cell">Active SL</th>
                      <th className="numeric-cell">Target</th>
                      <th className="numeric-cell">TSL Steps</th>
                      <th className="numeric-cell">Unrealized P&amp;L</th>
                      <th className="numeric-cell">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paperOpenPositions.map((pos) => (
                      <tr key={pos.symbol}>
                        <td>
                          <span className="ticker-label">{pos.symbol}</span>
                        </td>
                        <td>
                          <span className={`crossover-pill ${pos.side === "LONG" ? "bullish" : "bearish"}`}>
                            {pos.side}
                          </span>
                        </td>
                        <td className="date-label">{pos.entry_time}</td>
                        <td className="numeric-cell price-label">{formatINR(pos.entry_price)}</td>
                        <td className="numeric-cell price-label">{formatINR(pos.ltp)}</td>
                        <td className="numeric-cell">{formatINR(pos.active_sl)}</td>
                        <td className="numeric-cell">{formatINR(pos.active_target)}</td>
                        <td className="numeric-cell">{pos.trailing_steps}</td>
                        <td className="numeric-cell">
                          <span className={`spread-badge ${pos.unrealized_pnl >= 0 ? "pos" : "neg"}`}>
                            {formatSignedINR(pos.unrealized_pnl)} ({pos.points >= 0 ? "+" : ""}
                            {pos.points} pts)
                          </span>
                        </td>
                        <td className="numeric-cell">
                          <button
                            type="button"
                            className="export-button"
                            style={{ height: 28, padding: "0 10px" }}
                            disabled={paperBusy}
                            onClick={() => manualClosePaperPosition(pos.symbol)}
                          >
                            Square Off
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {paperQuotes.length > 0 && (
            <section className="signals-results-card">
              <div className="results-heading">
                <div>
                  <span className="card-overline">WATCHLIST MONITOR</span>
                  <h2>Latest Candle &amp; UT Stop</h2>
                </div>
              </div>
              <div className="signals-table-wrap" style={{ marginTop: 12 }}>
                <table className="signals-table">
                  <thead>
                    <tr>
                      <th>Symbol</th>
                      <th>Last Bar</th>
                      <th className="numeric-cell">Last Close</th>
                      <th className="numeric-cell">UT Trailing Stop</th>
                      <th>Latest Bar Signal</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paperQuotes.map((q) => (
                      <tr key={q.symbol}>
                        <td>
                          <span className="ticker-label">{q.symbol}</span>
                        </td>
                        <td className="date-label">{q.last_time}</td>
                        <td className="numeric-cell price-label">{formatINR(q.last_close)}</td>
                        <td className="numeric-cell">{formatINR(q.ut_stop)}</td>
                        <td>
                          <span
                            className={
                              q.latest_signal === "BUY"
                                ? "crossover-pill bullish"
                                : q.latest_signal === "SELL"
                                ? "crossover-pill bearish"
                                : "neutral-pill"
                            }
                          >
                            {q.latest_signal}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          <section className="signals-results-card">
            <div className="results-heading">
              <div>
                <span className="card-overline">PAPER TRADING RECORD</span>
                <h2>{paperLedgerView === "trades" ? "Closed Paper Trades" : "Order & TSL Audit Log"}</h2>
              </div>
              <div className="results-heading-meta">
                <div className="segmented-filter">
                  <button
                    type="button"
                    className={`filter-pill ${paperLedgerView === "trades" ? "active" : ""}`}
                    onClick={() => setPaperLedgerView("trades")}
                  >
                    Trades <span className="filter-count">{paperTrades.length}</span>
                  </button>
                  <button
                    type="button"
                    className={`filter-pill ${paperLedgerView === "orders" ? "active" : ""}`}
                    onClick={() => setPaperLedgerView("orders")}
                  >
                    Order Log <span className="filter-count">{paperOrderLog.length}</span>
                  </button>
                </div>
                <button
                  type="button"
                  className="export-button"
                  onClick={() =>
                    exportObjectsToCsv(
                      paperLedgerView === "trades" ? paperTrades : paperOrderLog,
                      `ut_bot_paper_${paperLedgerView}.csv`
                    )
                  }
                  disabled={paperLedgerView === "trades" ? paperTrades.length === 0 : paperOrderLog.length === 0}
                >
                  <Download size={14} /> Export CSV
                </button>
              </div>
            </div>

            {paperLedgerView === "trades" ? (
              paperTrades.length === 0 ? (
                <div className="empty-state">
                  <p>
                    No closed paper trades yet. When live UT Bot BUY/SELL signals fire during the NSE market
                    session, paper orders execute automatically here.
                  </p>
                </div>
              ) : (
                <div className="signals-table-wrap" style={{ marginTop: 12 }}>
                  <table className="signals-table">
                    <thead>
                      <tr>
                        <th>Symbol</th>
                        <th>Side</th>
                        <th>Entry Time</th>
                        <th className="numeric-cell">Entry</th>
                        <th>Exit Time</th>
                        <th className="numeric-cell">Exit</th>
                        <th>Exit Reason</th>
                        <th className="numeric-cell">Points</th>
                        <th className="numeric-cell">TSL Steps</th>
                        <th className="numeric-cell">Net P&amp;L</th>
                      </tr>
                    </thead>
                    <tbody>
                      {paperTrades.map((t, idx) => (
                        <tr key={`${t.symbol}-${t.entry_time}-${idx}`}>
                          <td>
                            <span className="ticker-label">{t.symbol}</span>
                          </td>
                          <td>
                            <span className={`crossover-pill ${t.side === "LONG" ? "bullish" : "bearish"}`}>
                              {t.side}
                            </span>
                          </td>
                          <td className="date-label">{t.entry_time}</td>
                          <td className="numeric-cell price-label">{formatINR(t.entry_price)}</td>
                          <td className="date-label">{t.exit_time}</td>
                          <td className="numeric-cell price-label">{formatINR(t.exit_price)}</td>
                          <td>{t.exit_reason}</td>
                          <td className="numeric-cell">
                            <span className={`spread-badge ${t.points >= 0 ? "pos" : "neg"}`}>
                              {t.points >= 0 ? "+" : ""}
                              {t.points}
                            </span>
                          </td>
                          <td className="numeric-cell">{t.trailing_steps}</td>
                          <td className="numeric-cell">
                            <span className={`spread-badge ${t.net_pnl >= 0 ? "pos" : "neg"}`}>
                              {formatSignedINR(t.net_pnl)}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            ) : paperOrderLog.length === 0 ? (
              <div className="empty-state">
                <p>No paper order events recorded yet.</p>
              </div>
            ) : (
              <div className="signals-table-wrap" style={{ marginTop: 12 }}>
                <table className="signals-table">
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>Symbol</th>
                      <th>Event</th>
                      <th>Side</th>
                      <th className="numeric-cell">Price</th>
                      <th>Details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paperOrderLog.map((ev, idx) => (
                      <tr key={`${ev.time}-${ev.symbol}-${idx}`}>
                        <td className="date-label">{ev.time}</td>
                        <td>
                          <span className="ticker-label">{ev.symbol}</span>
                        </td>
                        <td>
                          <span className="neutral-pill">{ev.action}</span>
                        </td>
                        <td>
                          <span
                            className={
                              ev.side === "LONG"
                                ? "crossover-pill bullish"
                                : ev.side === "SHORT"
                                ? "crossover-pill bearish"
                                : "neutral-pill"
                            }
                          >
                            {ev.side}
                          </span>
                        </td>
                        <td className="numeric-cell price-label">
                          {ev.price != null ? formatINR(ev.price) : "—"}
                        </td>
                        <td>{ev.details}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {paper.missing_symbols?.length > 0 && (
              <div className="results-footnote">
                <span>Unmatched NSE equity tickers skipped: {paper.missing_symbols.join(", ")}</span>
              </div>
            )}
          </section>
        </>
      )}

      {mode === "backtest" && summary && (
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
                <span>Overall Net P&amp;L ({summary.qty} qty)</span>
                <strong className={summary.overall_net_pnl >= 0 ? "pnl-text-pos" : "pnl-text-neg"}>
                  {formatSignedINR(summary.overall_net_pnl)} ({summary.overall_return_pct >= 0 ? "+" : ""}
                  {summary.overall_return_pct}%)
                </strong>
                <small className="stat-sub">
                  Total Points: {summary.total_points >= 0 ? "+" : ""}
                  {summary.total_points} pts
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
                  {summary.long_trades}L / {summary.short_trades}S · {summary.winning_trades}W /{" "}
                  {summary.losing_trades}L · PF: {summary.profit_factor}
                </small>
              </div>
            </div>

            <div className="signal-stat">
              <span className="signal-stat-icon bearish-icon">
                <ShieldCheck size={17} />
              </span>
              <div>
                <span>Max Drawdown &amp; Signals</span>
                <strong>
                  -{summary.max_drawdown_pct}% ({formatINR(summary.max_drawdown_amount)})
                </strong>
                <small className="stat-sub">
                  {summary.buy_signals} BUY · {summary.sell_signals} SELL · {summary.bars_evaluated} bars
                </small>
              </div>
            </div>
          </div>

          {currentStates.length > 0 && (
            <section className="signals-results-card">
              <div className="results-heading">
                <div>
                  <span className="card-overline">CURRENT BAR STATE · {result.timeframe}</span>
                  <h2>Active Positions &amp; Stepped SL Levels</h2>
                </div>
                <span className="scan-time">Updated {result.generated_at}</span>
              </div>

              <div className="signals-table-wrap" style={{ marginTop: 12 }}>
                <table className="signals-table">
                  <thead>
                    <tr>
                      <th>Symbol</th>
                      <th>Last Time</th>
                      <th className="numeric-cell">Close</th>
                      <th className="numeric-cell">UT Stop</th>
                      <th>Bar Signal</th>
                      <th>Position</th>
                      <th className="numeric-cell">Entry</th>
                      <th className="numeric-cell">Active SL</th>
                      <th className="numeric-cell">Target</th>
                      <th className="numeric-cell">TSL Steps</th>
                    </tr>
                  </thead>
                  <tbody>
                    {currentStates.map((cs) => (
                      <tr key={cs.symbol}>
                        <td>
                          <span className="ticker-label">{cs.symbol}</span>
                        </td>
                        <td className="date-label">{cs.last_time}</td>
                        <td className="numeric-cell price-label">{formatINR(cs.last_close)}</td>
                        <td className="numeric-cell">{formatINR(cs.ut_stop)}</td>
                        <td>
                          <span
                            className={
                              cs.latest_signal === "BUY"
                                ? "crossover-pill bullish"
                                : cs.latest_signal === "SELL"
                                ? "crossover-pill bearish"
                                : "neutral-pill"
                            }
                          >
                            {cs.latest_signal}
                          </span>
                        </td>
                        <td>
                          <span
                            className={
                              cs.position === "LONG"
                                ? "crossover-pill bullish"
                                : cs.position === "SHORT"
                                ? "crossover-pill bearish"
                                : "neutral-pill"
                            }
                          >
                            {cs.position}
                          </span>
                        </td>
                        <td className="numeric-cell">{cs.entry_price != null ? formatINR(cs.entry_price) : "—"}</td>
                        <td className="numeric-cell">{cs.active_sl != null ? formatINR(cs.active_sl) : "—"}</td>
                        <td className="numeric-cell">
                          {cs.active_target != null ? formatINR(cs.active_target) : "—"}
                        </td>
                        <td className="numeric-cell">{cs.trailing_steps}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          <TslEquityChart equityCurve={result.equity_curve} initialCapital={summary.initial_capital} />

          <section className="signals-results-card">
            <div className="results-heading">
              <div>
                <span className="card-overline">EXECUTION LEDGER</span>
                <h2>{resultView === "trades" ? "Long & Short Trades" : "Per-Stock Summary"}</h2>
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
                  placeholder="Filter by symbol or exit reason…"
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
                    { id: "long", label: "Long", cls: "bullish" },
                    { id: "short", label: "Short", cls: "bearish" },
                    { id: "wins", label: "Wins", cls: "bullish" },
                    { id: "losses", label: "Losses", cls: "bearish" },
                  ].map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`filter-pill ${item.cls} ${sideFilter === item.id ? "active" : ""}`}
                      onClick={() => setSideFilter(item.id)}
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
                  onClick={() =>
                    exportObjectsToCsv(
                      resultView === "trades" ? filteredTrades : stocks,
                      `ut_bot_tsl_${resultView}_${result?.timeframe || params.timeframe}.csv`
                    )
                  }
                  disabled={resultView === "trades" ? filteredTrades.length === 0 : stocks.length === 0}
                >
                  <Download size={14} /> Export CSV
                </button>
              </div>
            </div>

            {resultView === "trades" ? (
              filteredTrades.length === 0 ? (
                <div className="empty-state">
                  <p>
                    No trades triggered in this lookback window. Try adjusting UT Key Value, ATR Period, or
                    Lookback Days.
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
                          <SortButton label="Side" columnKey="side" sortConfig={tradeSort} onSort={handleSort} />
                        </th>
                        <th>
                          <SortButton
                            label="Entry Time"
                            columnKey="entry_time"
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
                            label="Exit Time"
                            columnKey="exit_time"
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
                            label="Points"
                            columnKey="points"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                            alignRight
                          />
                        </th>
                        <th className="numeric-cell">
                          <SortButton
                            label="TSL Steps"
                            columnKey="trailing_steps"
                            sortConfig={tradeSort}
                            onSort={handleSort}
                            alignRight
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
                      </tr>
                    </thead>
                    <tbody>
                      {filteredTrades.map((t, idx) => (
                        <tr key={`${t.symbol}-${t.entry_time}-${idx}`}>
                          <td>
                            <span className="ticker-label">{t.symbol}</span>
                          </td>
                          <td>
                            <span className={`crossover-pill ${t.side === "LONG" ? "bullish" : "bearish"}`}>
                              {t.side}
                            </span>
                          </td>
                          <td className="date-label">{t.entry_time}</td>
                          <td className="numeric-cell price-label">{formatINR(t.entry_price)}</td>
                          <td className="date-label">{t.exit_time}</td>
                          <td className="numeric-cell price-label">{formatINR(t.exit_price)}</td>
                          <td>{t.exit_reason}</td>
                          <td className="numeric-cell">
                            <span className={`spread-badge ${t.points >= 0 ? "pos" : "neg"}`}>
                              {t.points >= 0 ? "+" : ""}
                              {t.points}
                            </span>
                          </td>
                          <td className="numeric-cell">{t.trailing_steps}</td>
                          <td className="numeric-cell">
                            <span className={`spread-badge ${t.net_pnl >= 0 ? "pos" : "neg"}`}>
                              {formatSignedINR(t.net_pnl)}
                            </span>
                          </td>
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
                      <th>Symbol</th>
                      <th className="numeric-cell">Bars</th>
                      <th className="numeric-cell">Trades (L/S)</th>
                      <th className="numeric-cell">Win Rate</th>
                      <th className="numeric-cell">Total Pts</th>
                      <th className="numeric-cell">Net P&amp;L</th>
                      <th className="numeric-cell">Max DD</th>
                    </tr>
                  </thead>
                  <tbody>
                    {stocks.map((s) => (
                      <tr key={s.symbol}>
                        <td>
                          <span className="ticker-label">{s.symbol}</span>
                        </td>
                        <td className="numeric-cell">{s.bars_evaluated}</td>
                        <td className="numeric-cell">
                          {s.total_trades} ({s.long_trades}/{s.short_trades})
                        </td>
                        <td className="numeric-cell">{s.win_rate_pct}%</td>
                        <td className="numeric-cell">
                          <span className={`spread-badge ${s.total_points >= 0 ? "pos" : "neg"}`}>
                            {s.total_points >= 0 ? "+" : ""}
                            {s.total_points}
                          </span>
                        </td>
                        <td className="numeric-cell">
                          <span className={`spread-badge ${s.overall_net_pnl >= 0 ? "pos" : "neg"}`}>
                            {formatSignedINR(s.overall_net_pnl)}
                          </span>
                        </td>
                        <td className="numeric-cell">-{s.max_drawdown_pct}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {result.missing_symbols?.length > 0 && (
              <div className="results-footnote">
                <span>Unmatched NSE equity tickers skipped: {result.missing_symbols.join(", ")}</span>
              </div>
            )}
            {paper.missing_symbols?.length > 0 && (
              <div className="results-footnote">
                <span>Unmatched NSE equity tickers skipped: {paper.missing_symbols.join(", ")}</span>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
