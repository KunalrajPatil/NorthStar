import { useEffect, useState } from "react";
import { Brand } from "./components/Brand";
import { Dashboard } from "./components/Dashboard";
import { LoginScreen } from "./components/LoginScreen";

const API_ROOT = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

const INITIAL_SCAN_STATE = {
  params: {
    shortSma: 6,
    longSma: 30,
    lookbackDays: 180,
    maxStocks: 100,
  },
  appliedParams: {
    shortSma: 6,
    longSma: 30,
    lookbackDays: 180,
    maxStocks: 100,
  },
  signals: [],
  summary: null,
};

const INITIAL_LIVE_STATE = {
  params: {
    symbols: "RELIANCE,TCS,HDFCBANK,INFY,ICICIBANK,SBIN,LT,AXISBANK",
    interval: 5,
    utKeyValue: 5.0,
    utAtrPeriod: 21,
    utHeikin: false,
    hmaLength: 200,
    fastEma: 10,
    slowEma: 20,
    lookbackBars: 20,
    maxStocks: 20,
  },
  results: [],
  summary: null,
  alertLog: [],
  autoRefresh: false,
};

const INITIAL_BACKTEST_STATE = {
  params: {
    strategyMode: "ut_bot",
    years: 2,
    symbols: "",
    maxStocks: 100,
    initialCapital: 100000,
    positionPct: 10,
    feePct: 0.0,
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
    min2YReturn: -40,
    max2YReturn: 50,
    min5YReturn: -50,
    max5YReturn: 100,
    volumeMultiple: 1.5,
    utKeyValue: 1.0,
    utAtrPeriod: 10,
    utUseHeikin: false,
    refreshCache: false,
  },
  result: null,
};

const INITIAL_TSL_STATE = {
  mode: "backtest",
  params: {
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
    initialCapital: 100000,
    feePct: 0.0,
    marketHoursOnly: true,
  },
  result: null,
  paper: null,
  autoRefresh: false,
};

function App() {
  const [profile, setProfile] = useState(null);
  const [initializing, setInitializing] = useState(true);
  const [activeTab, setActiveTab] = useState("overview");
  const [form, setForm] = useState({ api_key: "", api_secret: "", request_token: "" });
  const [loading, setLoading] = useState(false);
  const [profileLoading, setProfileLoading] = useState(false);
  const [error, setError] = useState("");
  const [scanState, setScanState] = useState(INITIAL_SCAN_STATE);
  const [liveState, setLiveState] = useState(INITIAL_LIVE_STATE);
  const [backtestState, setBacktestState] = useState(INITIAL_BACKTEST_STATE);
  const [tslState, setTslState] = useState(INITIAL_TSL_STATE);

  useEffect(() => {
    loadProfile(true);
  }, []);

  async function loadProfile(silent = false) {
    if (!silent) setProfileLoading(true);
    try {
      const response = await fetch(`${API_ROOT}/api/profile`);
      if (!response.ok) {
        if (response.status === 401) setProfile(null);
        if (!silent && response.status !== 401) {
          throw new Error("Could not load your Upstox profile.");
        }
        return;
      }
      setProfile(await response.json());
      setError("");
    } catch (err) {
      if (!silent) setError(err.message || "Could not connect to the local backend.");
    } finally {
      setProfileLoading(false);
      setInitializing(false);
    }
  }

  async function handleLogin(event) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`${API_ROOT}/api/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(form),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "Login failed. Check your details and try again.");
      }
      setProfile(data);
      setForm({ api_key: "", api_secret: "", request_token: "" });
      setActiveTab("overview");
    } catch (err) {
      setError(err.message || "Could not connect to the local backend.");
    } finally {
      setLoading(false);
    }
  }

  async function handleLogout() {
    try {
      await fetch(`${API_ROOT}/api/logout`, { method: "POST" });
    } finally {
      setProfile(null);
      setScanState(INITIAL_SCAN_STATE);
      setLiveState(INITIAL_LIVE_STATE);
      setBacktestState(INITIAL_BACKTEST_STATE);
      setTslState(INITIAL_TSL_STATE);
      setActiveTab("overview");
    }
  }

  return (
    <div className="app-shell">
      {initializing ? (
        <div className="boot-screen">
          <div className="boot-card">
            <Brand />
            <span className="large-loader" style={{ marginBottom: 0 }} />
            <span>Checking Upstox session…</span>
          </div>
        </div>
      ) : !profile ? (
        <LoginScreen
          form={form}
          setForm={setForm}
          onSubmit={handleLogin}
          loading={loading}
          error={error}
        />
      ) : (
        <Dashboard
          profile={profile}
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          onLogout={handleLogout}
          onRefresh={() => loadProfile(false)}
          loading={profileLoading}
          scanState={scanState}
          onScanUpdate={setScanState}
          liveState={liveState}
          onLiveUpdate={setLiveState}
          backtestState={backtestState}
          onBacktestUpdate={setBacktestState}
          tslState={tslState}
          onTslUpdate={setTslState}
        />
      )}
    </div>
  );
}

export default App;
