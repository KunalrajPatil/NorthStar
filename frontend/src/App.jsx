import { useCallback, useEffect, useState } from "react";
import { Brand } from "./components/Brand";
import { Dashboard } from "./components/Dashboard";
import { LoginScreen } from "./components/LoginScreen";
import { apiFetch, getAccessKey, setAccessKey } from "./utils/api";

function readInitialOAuthCode() {
  if (typeof window === "undefined") return "";
  try {
    const params = new URLSearchParams(window.location.search);
    return (params.get("code") || "").trim();
  } catch {
    return "";
  }
}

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

const INITIAL_SHARE_DATA_STATE = {
  params: {
    symbol: "RELIANCE",
    timeframe: "5m",
    lookbackDays: 5,
  },
  result: null,
};

function App() {
  const [profile, setProfile] = useState(null);
  const [initializing, setInitializing] = useState(true);
  const [authRequired, setAuthRequired] = useState(false);
  const [workspaceUnlocked, setWorkspaceUnlocked] = useState(true);
  const [redirectUri, setRedirectUri] = useState("http://localhost:8000/callback");
  const [activeTab, setActiveTab] = useState("overview");
  const [form, setForm] = useState(() => ({
    api_key: "",
    api_secret: "",
    request_token: readInitialOAuthCode(),
  }));
  const [loading, setLoading] = useState(false);
  const [unlocking, setUnlocking] = useState(false);
  const [profileLoading, setProfileLoading] = useState(false);
  const [error, setError] = useState("");
  const [scanState, setScanState] = useState(INITIAL_SCAN_STATE);
  const [liveState, setLiveState] = useState(INITIAL_LIVE_STATE);
  const [backtestState, setBacktestState] = useState(INITIAL_BACKTEST_STATE);
  const [tslState, setTslState] = useState(INITIAL_TSL_STATE);
  const [shareDataState, setShareDataState] = useState(INITIAL_SHARE_DATA_STATE);

  const loadProfile = useCallback(async (silent = false) => {
    if (!silent) setProfileLoading(true);
    try {
      const response = await apiFetch("/api/profile");
      if (!response.ok) {
        let detail = "";
        try {
          const payload = await response.json();
          detail = String(payload?.detail || "");
        } catch {
          detail = "";
        }
        if (response.status === 401) {
          setProfile(null);
          if (detail.toLowerCase().includes("workspace access key")) {
            setAuthRequired(true);
            setAccessKey("");
            setWorkspaceUnlocked(false);
          }
        }
        if (!silent && response.status !== 401) {
          throw new Error(detail || "Could not load your Upstox profile.");
        }
        return;
      }
      setProfile(await response.json());
      setError("");
    } catch (err) {
      if (!silent) setError(err.message || "Could not connect to the backend.");
    } finally {
      setProfileLoading(false);
      setInitializing(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    if (typeof window !== "undefined" && window.location.search) {
      const params = new URLSearchParams(window.location.search);
      if (params.has("code") || params.has("error")) {
        const cleanPath = window.location.pathname === "/callback" ? "/" : window.location.pathname;
        window.history.replaceState({}, document.title, cleanPath || "/");
      }
    }

    async function bootstrap() {
      try {
        const healthResp = await apiFetch("/api/health");
        if (!active) return;
        let requiresAuth = false;
        if (healthResp.ok) {
          const healthData = await healthResp.json();
          if (!active) return;
          requiresAuth = Boolean(healthData.auth_required);
          setAuthRequired(requiresAuth);
          if (healthData.redirect_uri) {
            setRedirectUri(healthData.redirect_uri);
          }
        }

        if (requiresAuth) {
          const savedKey = getAccessKey();
          if (!savedKey) {
            setWorkspaceUnlocked(false);
            setProfile(null);
            setInitializing(false);
            return;
          }
          const verifyResp = await apiFetch("/api/auth/verify");
          if (!active) return;
          if (!verifyResp.ok) {
            setAccessKey("");
            setWorkspaceUnlocked(false);
            setProfile(null);
            setInitializing(false);
            return;
          }
          setWorkspaceUnlocked(true);
        } else {
          setWorkspaceUnlocked(true);
        }

        await loadProfile(true);
      } catch {
        if (!active) return;
        setProfileLoading(false);
        setInitializing(false);
      }
    }

    bootstrap();
    return () => {
      active = false;
    };
  }, [loadProfile]);

  async function handleUnlockAccessKey(rawKey) {
    const trimmed = String(rawKey || "").trim();
    if (!trimmed) {
      setError("Enter the workspace access key (APP_ACCESS_KEY).");
      return false;
    }
    setUnlocking(true);
    setError("");
    setAccessKey(trimmed);
    try {
      const verifyResp = await apiFetch("/api/auth/verify");
      if (!verifyResp.ok) {
        setAccessKey("");
        setWorkspaceUnlocked(false);
        setError("Invalid workspace access key. Check APP_ACCESS_KEY and try again.");
        return false;
      }
      setWorkspaceUnlocked(true);
      await loadProfile(true);
      return true;
    } catch (err) {
      setError(err.message || "Could not verify workspace access key with the backend.");
      return false;
    } finally {
      setUnlocking(false);
    }
  }

  function handleLockWorkspace() {
    setAccessKey("");
    setWorkspaceUnlocked(false);
    setError("");
  }

  async function handleLogin(event) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const response = await apiFetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(form),
      });
      const data = await response.json();
      if (!response.ok) {
        if (response.status === 401 && String(data.detail || "").toLowerCase().includes("workspace access key")) {
          setAuthRequired(true);
          setAccessKey("");
          setWorkspaceUnlocked(false);
        }
        throw new Error(data.detail || "Login failed. Check your details and try again.");
      }
      setProfile(data);
      setForm({ api_key: "", api_secret: "", request_token: "" });
      setActiveTab("overview");
    } catch (err) {
      setError(err.message || "Could not connect to the backend.");
    } finally {
      setLoading(false);
    }
  }

  async function handleLogout() {
    try {
      await apiFetch("/api/logout", { method: "POST" });
    } finally {
      setProfile(null);
      setScanState(INITIAL_SCAN_STATE);
      setLiveState(INITIAL_LIVE_STATE);
      setBacktestState(INITIAL_BACKTEST_STATE);
      setTslState(INITIAL_TSL_STATE);
      setShareDataState(INITIAL_SHARE_DATA_STATE);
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
          authRequired={authRequired}
          workspaceUnlocked={workspaceUnlocked}
          onUnlockWorkspace={handleUnlockAccessKey}
          onLockWorkspace={handleLockWorkspace}
          unlocking={unlocking}
          redirectUri={redirectUri}
        />
      ) : (
        <Dashboard
          profile={profile}
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          onLogout={handleLogout}
          onRefresh={() => loadProfile(false)}
          loading={profileLoading}
          redirectUri={redirectUri}
          scanState={scanState}
          onScanUpdate={setScanState}
          liveState={liveState}
          onLiveUpdate={setLiveState}
          backtestState={backtestState}
          onBacktestUpdate={setBacktestState}
          tslState={tslState}
          onTslUpdate={setTslState}
          shareDataState={shareDataState}
          onShareDataUpdate={setShareDataState}
        />
      )}
    </div>
  );
}

export default App;
