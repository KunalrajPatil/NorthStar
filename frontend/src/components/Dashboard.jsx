import { useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  Check,
  ChevronDown,
  CircleHelp,
  Command,
  Crosshair,
  FileSpreadsheet,
  History,
  LayoutDashboard,
  LockKeyhole,
  LogOut,
  Radio,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
  UserRound,
  WalletCards,
} from "lucide-react";
import { BacktestPanel } from "./BacktestPanel";
import { Brand } from "./Brand";
import { LiveStrategyPanel } from "./LiveStrategyPanel";
import { SetupGuideModal } from "./SetupGuideModal";
import { ShareDataPanel } from "./ShareDataPanel";
import { SignalsPanel } from "./SignalsPanel";
import { UtBotTslPanel } from "./UtBotTslPanel";

const TABS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "user", label: "User", icon: UserRound },
  { id: "signals", label: "Signals", icon: BarChart3 },
  { id: "live", label: "Live UT Bot", icon: Radio },
  { id: "ut-tsl", label: "UT Bot TSL", icon: Crosshair },
  { id: "backtest", label: "Backtest", icon: History },
  { id: "share-data", label: "Share Data", icon: FileSpreadsheet },
];

export function Dashboard({
  profile,
  activeTab,
  setActiveTab,
  onLogout,
  onRefresh,
  loading,
  redirectUri = "http://localhost:8000/callback",
  scanState,
  onScanUpdate,
  liveState,
  onLiveUpdate,
  backtestState,
  onBacktestUpdate,
  tslState,
  onTslUpdate,
  shareDataState,
  onShareDataUpdate,
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);
  const menuRef = useRef(null);

  const initials = (profile.user_name || "U")
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();

  useEffect(() => {
    if (!menuOpen) return;
    function handleOutside(event) {
      if (menuRef.current && !menuRef.current.contains(event.target)) {
        setMenuOpen(false);
      }
    }
    function handleKey(event) {
      if (event.key === "Escape") setMenuOpen(false);
    }
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("keydown", handleKey);
    };
  }, [menuOpen]);

  const currentTabLabel = TABS.find((tab) => tab.id === activeTab)?.label || "Overview";
  const signalCount = scanState.summary ? scanState.signals.length : null;
  const backtestTradeCount = backtestState?.result?.summary ? backtestState.result.summary.total_trades : null;

  return (
    <div className="dashboard-layout">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <Brand />
        </div>

        <div className="workspace-label">WORKSPACE</div>
        <div className="workspace-card">
          <div className="workspace-icon">
            <BarChart3 size={17} />
          </div>
          <div>
            <strong>Nifty Scanner</strong>
            <span>Personal workspace</span>
          </div>
        </div>

        <div className="nav-label">MENU</div>
        <nav className="side-nav" aria-label="Dashboard navigation">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              className={`nav-item ${activeTab === id ? "active" : ""}`}
              onClick={() => setActiveTab(id)}
            >
              <Icon size={17} />
              <span>{label}</span>
              {id === "signals" && signalCount !== null && (
                <span className="nav-badge tabular">{signalCount}</span>
              )}
              {id === "live" && liveState.autoRefresh && (
                <span className="nav-badge">LIVE</span>
              )}
              {id === "backtest" && backtestTradeCount !== null && (
                <span className="nav-badge tabular">{backtestTradeCount}</span>
              )}
              {id === "ut-tsl" && tslState?.paper?.enabled ? (
                <span className="nav-badge">PAPER</span>
              ) : (
                id === "ut-tsl" && tslState?.autoRefresh && <span className="nav-badge">LIVE</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <button
            type="button"
            className="sidebar-help"
            onClick={() => setGuideOpen(true)}
          >
            <span>
              <CircleHelp size={17} />
            </span>
            <div>
              <strong>Need a hand?</strong>
              <small>View setup guide</small>
            </div>
            <ArrowRight size={15} />
          </button>

          <div className="sidebar-profile">
            <div className="avatar">{initials}</div>
            <div className="sidebar-user">
              <strong>{profile.user_name}</strong>
              <span>Upstox account</span>
            </div>
            <button
              type="button"
              className="icon-button"
              onClick={onLogout}
              title="Log out"
              aria-label="Log out"
            >
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>

      <main className="dashboard-main">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> <strong>{currentTabLabel}</strong>
          </div>

          <div className="topbar-actions">
            <span className="connection-pill">
              <span className="live-dot" /> UPSTOX CONNECTED
            </span>
            <div className="topbar-divider" />

            <div className="account-menu-wrap" ref={menuRef}>
              <button
                type="button"
                className="topbar-account"
                aria-expanded={menuOpen}
                aria-haspopup="menu"
                onClick={() => setMenuOpen((prev) => !prev)}
              >
                <div className="avatar small-avatar">{initials}</div>
                <span>{profile.user_name}</span>
                <ChevronDown size={15} />
              </button>

              {menuOpen && (
                <div className="account-dropdown" role="menu">
                  <div className="account-dropdown-head">
                    <strong>{profile.user_name}</strong>
                    <span>ID: {profile.user_id}</span>
                  </div>
                  <button
                    type="button"
                    role="menuitem"
                    className="dropdown-item"
                    onClick={() => {
                      setActiveTab("user");
                      setMenuOpen(false);
                    }}
                  >
                    <UserRound size={15} /> Account profile
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="dropdown-item"
                    onClick={() => {
                      onRefresh();
                      setMenuOpen(false);
                    }}
                  >
                    <RefreshCw size={15} /> Refresh profile
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="dropdown-item"
                    onClick={() => {
                      setGuideOpen(true);
                      setMenuOpen(false);
                    }}
                  >
                    <CircleHelp size={15} /> Setup guide
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="dropdown-item danger"
                    onClick={() => {
                      setMenuOpen(false);
                      onLogout();
                    }}
                  >
                    <LogOut size={15} /> Log out
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <div className="content-area">
          <div className="page-heading">
            <div>
              <div className="form-kicker">
                {activeTab === "signals"
                  ? "NIFTY 100 · DAILY SCAN"
                  : activeTab === "live"
                  ? "INTRADAY · 60S AUTO-REFRESH"
                  : activeTab === "ut-tsl"
                  ? "PINE V5 · STEPPED TRAILING SL"
                  : activeTab === "backtest"
                  ? "NIFTY 100 · MULTI-YEAR BACKTEST"
                  : activeTab === "share-data"
                  ? "UPSTOX V3 · OHLC EXPORT"
                  : "ACCOUNT OVERVIEW"}
              </div>
              <h1>
                {activeTab === "user"
                  ? "Your profile"
                  : activeTab === "overview"
                  ? "Welcome to Northstar"
                  : activeTab === "live"
                  ? "UT Bot + 200 HMA"
                  : activeTab === "ut-tsl"
                  ? "UT Bot Stepped TSL"
                  : activeTab === "backtest"
                  ? "Strategy Backtest"
                  : activeTab === "share-data"
                  ? "Share Data"
                  : "Market signals"}
              </h1>
              <p>
                {activeTab === "user"
                  ? "Your Upstox account details and enabled segments, all in one place."
                  : activeTab === "overview"
                  ? "Your Upstox workspace is connected and ready to scan Nifty 100 daily trends."
                  : activeTab === "live"
                  ? "Live minute-by-minute BUY and SELL alerts from your TradingView Pine strategy."
                  : activeTab === "ut-tsl"
                  ? "Long & short UT Bot reversals with adjustable timeframe, target, initial SL, and stepped trailing SL."
                  : activeTab === "backtest"
                  ? "Simulate the Sleeping Stock Breakout + Retest Pine strategy across Nifty 100 and track overall P&L."
                  : activeTab === "share-data"
                  ? "Generate clean Time, Open, High, Low, and Close candles for any NSE stock and timeframe."
                  : "Scan Nifty 100 constituents for recent daily SMA crossovers and volume confirmation."}
              </p>
            </div>
            {activeTab === "user" && (
              <button
                type="button"
                className="outline-button"
                onClick={onRefresh}
                disabled={loading}
              >
                <RefreshCw size={15} className={loading ? "spin" : ""} />
                {loading ? "Refreshing…" : "Refresh profile"}
              </button>
            )}
          </div>

          <div className="tabs-row" role="tablist" aria-label="Dashboard sections">
            {TABS.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={activeTab === id}
                onClick={() => setActiveTab(id)}
                className={`tab-button ${activeTab === id ? "selected" : ""}`}
              >
                <Icon size={16} />
                {label}
              </button>
            ))}
          </div>

          {activeTab === "user" ? (
            <UserPanel profile={profile} initials={initials} />
          ) : activeTab === "signals" ? (
            <SignalsPanel scanState={scanState} onScanUpdate={onScanUpdate} />
          ) : activeTab === "live" ? (
            <LiveStrategyPanel liveState={liveState} onLiveUpdate={onLiveUpdate} />
          ) : activeTab === "ut-tsl" ? (
            <UtBotTslPanel tslState={tslState} onTslUpdate={onTslUpdate} />
          ) : activeTab === "backtest" ? (
            <BacktestPanel backtestState={backtestState} onBacktestUpdate={onBacktestUpdate} />
          ) : activeTab === "share-data" ? (
            <ShareDataPanel
              shareDataState={shareDataState}
              onShareDataUpdate={onShareDataUpdate}
            />
          ) : (
            <OverviewPanel
              profile={profile}
              scanState={scanState}
              onOpenUser={() => setActiveTab("user")}
              onOpenSignals={() => setActiveTab("signals")}
            />
          )}
        </div>

        <footer className="dashboard-footer">
          <span>
            Northstar Scanner <span className="footer-dot">·</span> Local workspace
          </span>
          <span>Upstox data connection is active</span>
        </footer>
      </main>

      <SetupGuideModal
        isOpen={guideOpen}
        onClose={() => setGuideOpen(false)}
        mode="workspace"
        redirectUri={redirectUri}
      />
    </div>
  );
}

function UserPanel({ profile, initials }) {
  const products = profile.products || [];
  const exchanges = profile.exchanges || [];

  return (
    <div className="profile-grid">
      <section className="profile-card main-profile-card">
        <div className="card-topline">
          <div>
            <span className="card-overline">PERSONAL INFORMATION</span>
            <h2>Account details</h2>
          </div>
          <span className="verified-badge">
            <Check size={13} /> VERIFIED
          </span>
        </div>

        <div className="profile-identity">
          <div className="large-avatar">{initials}</div>
          <div>
            <h3>{profile.user_name}</h3>
            <span className="identity-sub">
              <span className="live-dot" /> Connected via Upstox
            </span>
          </div>
        </div>

        <div className="details-list">
          <InfoRow icon={UserRound} label="User name" value={profile.user_name} />
          <InfoRow icon={Command} label="User ID" value={profile.user_id} mono />
        </div>
      </section>

      <section className="profile-card access-card">
        <div className="card-topline">
          <div>
            <span className="card-overline">ACCOUNT ACCESS</span>
            <h2>Products &amp; exchanges</h2>
          </div>
          <span className="card-mini-icon">
            <WalletCards size={17} />
          </span>
        </div>

        <div className="access-section">
          <div className="access-title">
            <span>Products</span>
            <span className="item-count">{products.length} ENABLED</span>
          </div>
          <div className="chip-list">
            {products.length ? (
              products.map((product) => (
                <span className="data-chip" key={product}>
                  {product}
                </span>
              ))
            ) : (
              <span className="muted-value">No products returned</span>
            )}
          </div>

          <div className="access-divider" />

          <div className="access-title">
            <span>Exchanges</span>
            <span className="item-count">{exchanges.length} ENABLED</span>
          </div>
          <div className="chip-list">
            {exchanges.length ? (
              exchanges.map((exchange) => (
                <span className="data-chip exchange-chip" key={exchange}>
                  <span className="exchange-dot" />
                  {exchange}
                </span>
              ))
            ) : (
              <span className="muted-value">No exchanges returned</span>
            )}
          </div>
        </div>
      </section>

      <section className="profile-card security-card">
        <div className="security-icon">
          <ShieldCheck size={19} />
        </div>
        <div>
          <h3>Your connection is private</h3>
          <p>
            Your Upstox access token stays in your local backend storage. It is never included in
            responses to this browser.
          </p>
        </div>
        <span className="secure-pill">
          <LockKeyhole size={12} /> LOCAL ONLY
        </span>
      </section>
    </div>
  );
}

function OverviewPanel({ profile, scanState, onOpenUser, onOpenSignals }) {
  const firstName = (profile.user_name || "Trader").split(" ")[0];
  const { summary, signals } = scanState;
  const bullishCount = signals.filter((item) => item.crossover_type === "Bullish").length;
  const bearishCount = signals.length - bullishCount;

  return (
    <div className="overview-grid">
      <section className="welcome-card">
        <div className="welcome-copy">
          <span className="card-overline">YOUR MARKET WORKSPACE</span>
          <h2>Good to have you here, {firstName}.</h2>
          <p>
            Your Upstox account is securely connected. Jump straight into the Nifty 100 SMA
            crossover scanner or inspect your account permissions.
          </p>
          <div className="welcome-actions">
            <button type="button" className="primary-inline-btn" onClick={onOpenSignals}>
              <Activity size={16} /> Open Signals Scanner
            </button>
            <button type="button" className="text-button" onClick={onOpenUser}>
              View account profile <ArrowRight size={15} />
            </button>
          </div>
        </div>

        <div className="welcome-illustration" aria-hidden="true">
          <div className="illustration-orbit orbit-one" />
          <div className="illustration-orbit orbit-two" />
          <div className="illustration-core">
            <Activity size={25} />
          </div>
          <span className="float-chip chip-top">
            <ArrowUpRight size={13} /> CONNECTED
          </span>
          <span className="float-chip chip-bottom">
            <span className="live-dot" /> NIFTY 100
          </span>
        </div>
      </section>

      <div className="overview-mini-grid">
        <div className="mini-stat">
          <span className="mini-stat-icon">
            <UserRound size={16} />
          </span>
          <span className="card-overline">UPSTOX USER</span>
          <strong>{profile.user_name}</strong>
          <small>{profile.user_id}</small>
        </div>

        <div className="mini-stat">
          <span className="mini-stat-icon mint">
            <WalletCards size={16} />
          </span>
          <span className="card-overline">ACCOUNT ACCESS</span>
          <strong>{profile.products.length} products</strong>
          <small>{profile.exchanges.length} supported exchanges</small>
        </div>

        <div className="mini-stat">
          <span className="mini-stat-icon mint">
            <BarChart3 size={16} />
          </span>
          <span className="card-overline">LAST SESSION SCAN</span>
          <strong>{summary ? `${signals.length} crossovers` : "Not scanned yet"}</strong>
          <small>
            {summary
              ? `${bullishCount} bullish · ${bearishCount} bearish`
              : "Run a Nifty 100 scan anytime"}
          </small>
        </div>
      </div>

      <button type="button" className="next-step-card" onClick={onOpenSignals}>
        <div className="next-step-icon">
          <Activity size={18} />
        </div>
        <div>
          <span className="card-overline">SCANNER WORKFLOW</span>
          <h3>Nifty 100 SMA crossover signals</h3>
          <p>
            Configure short &amp; long SMA windows, rank fresh crossovers by date, inspect 20-day
            volume strength, and export results to CSV.
          </p>
        </div>
        <span className="coming-pill">
          <TrendingUp size={13} /> {summary ? "VIEW SIGNALS" : "START SCAN"}
        </span>
      </button>
    </div>
  );
}

function InfoRow({ icon: Icon, label, value, mono }) {
  return (
    <div className="detail-row">
      <span className="detail-icon">
        <Icon size={16} />
      </span>
      <div className="detail-copy">
        <span>{label}</span>
        <strong className={mono ? "mono-value" : ""}>{value}</strong>
      </div>
      <span className="detail-state">
        <Check size={13} />
      </span>
    </div>
  );
}
