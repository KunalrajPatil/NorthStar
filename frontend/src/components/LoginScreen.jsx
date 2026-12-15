import { useState } from "react";
import {
  Activity,
  ArrowRight,
  BarChart3,
  CircleHelp,
  Command,
  Eye,
  EyeOff,
  LockKeyhole,
  ShieldCheck,
} from "lucide-react";
import { Brand } from "./Brand";
import { SetupGuideModal } from "./SetupGuideModal";

export function LoginScreen({
  form,
  setForm,
  onSubmit,
  loading,
  error,
  authRequired = false,
  workspaceUnlocked = true,
  onUnlockWorkspace,
  onLockWorkspace,
  unlocking = false,
  redirectUri = "http://localhost:8000/callback",
}) {
  const [showSecret, setShowSecret] = useState(false);
  const [showAccessKey, setShowAccessKey] = useState(false);
  const [accessKeyInput, setAccessKeyInput] = useState("");
  const [guideOpen, setGuideOpen] = useState(false);

  const locked = Boolean(authRequired && !workspaceUnlocked);

  const update = (key) => (event) =>
    setForm((current) => ({ ...current, [key]: event.target.value }));

  async function handleUnlockSubmit(event) {
    event.preventDefault();
    if (!onUnlockWorkspace) return;
    const ok = await onUnlockWorkspace(accessKeyInput);
    if (ok) {
      setAccessKeyInput("");
    }
  }

  return (
    <main className="login-layout">
      <section className="login-story">
        <div className="story-top">
          <Brand />
          <span className="local-tag">
            <span className="live-dot" /> LOCAL WORKSPACE
          </span>
        </div>

        <div className="story-copy">
          <span className="eyebrow">
            <span className="eyebrow-line" /> YOUR MARKET, IN FOCUS
          </span>
          <h1>
            Clarity for
            <br />
            every market move.
          </h1>
          <p>
            Connect your Upstox account to scan Nifty 100 daily SMA crossovers, volume momentum,
            and your account profile in one focused workspace.
          </p>
          <div className="story-stats">
            <div>
              <span className="stat-icon">
                <BarChart3 size={18} />
              </span>
              <div>
                <strong>NIFTY 100</strong>
                <small>Live NSE constituent universe</small>
              </div>
            </div>
            <div>
              <span className="stat-icon">
                <Activity size={18} />
              </span>
              <div>
                <strong>DAILY SIGNALS</strong>
                <small>SMA crossover + 20D volume</small>
              </div>
            </div>
          </div>
        </div>

        <div className="story-footer">
          <span>BUILT FOR A CLEARER VIEW</span>
          <span>UPSTOX V3 · LOCAL BACKEND</span>
        </div>

        <div className="chart-decoration" aria-hidden="true">
          <div className="chart-grid" />
          <svg viewBox="0 0 700 260" preserveAspectRatio="none">
            <defs>
              <linearGradient id="northstar-chart-fill" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" stopColor="#5ce0b8" stopOpacity=".2" />
                <stop offset="1" stopColor="#5ce0b8" stopOpacity="0" />
              </linearGradient>
            </defs>
            <path
              d="M0 210 C40 198 56 205 90 178 S142 192 175 161 S218 177 252 145 S306 158 340 124 S390 144 425 100 S474 126 506 85 S548 100 580 65 S632 78 660 38 S690 48 700 15 V260 H0Z"
              fill="url(#northstar-chart-fill)"
            />
            <path
              d="M0 210 C40 198 56 205 90 178 S142 192 175 161 S218 177 252 145 S306 158 340 124 S390 144 425 100 S474 126 506 85 S548 100 580 65 S632 78 660 38 S690 48 700 15"
              fill="none"
              stroke="#5ce0b8"
              strokeWidth="2.2"
              opacity=".85"
            />
          </svg>
          <div className="chart-label">
            <span>MARKET VIEW</span>
            <strong>NIFTY 100</strong>
          </div>
        </div>
      </section>

      <section className="login-panel">
        <div className="login-panel-top">
          <span className="secure-note">
            <ShieldCheck size={15} /> SECURE LOCAL SIGN IN
          </span>
          <button
            className="help-pill-button"
            type="button"
            onClick={() => setGuideOpen(true)}
          >
            <CircleHelp size={15} /> Setup guide
          </button>
        </div>

        <div className="login-card-wrap">
          <div className="mobile-brand">
            <Brand />
          </div>
          {locked ? (
            <>
              <span className="form-kicker">PROTECTED WORKSPACE</span>
              <h2>Unlock Northstar</h2>
              <p className="form-intro">
                This server requires a workspace access key before connecting to Upstox or accessing
                cached market strategies.
              </p>

              <form className="login-form" onSubmit={handleUnlockSubmit}>
                <label htmlFor="workspace-access-key">Workspace Access Key</label>
                <div className="input-wrap">
                  <LockKeyhole size={17} />
                  <input
                    id="workspace-access-key"
                    type={showAccessKey ? "text" : "password"}
                    autoComplete="current-password"
                    placeholder="Enter APP_ACCESS_KEY"
                    value={accessKeyInput}
                    onChange={(event) => setAccessKeyInput(event.target.value)}
                    required
                  />
                  <button
                    type="button"
                    className="visibility-toggle"
                    onClick={() => setShowAccessKey((prev) => !prev)}
                    aria-label={showAccessKey ? "Hide access key" : "Show access key"}
                  >
                    {showAccessKey ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>

                {error && (
                  <div className="error-message" role="alert">
                    {error}
                  </div>
                )}

                <button className="primary-button" type="submit" disabled={unlocking}>
                  {unlocking ? (
                    <>
                      <span className="spinner" /> Verifying access key…
                    </>
                  ) : (
                    <>
                      Unlock workspace <ArrowRight size={17} />
                    </>
                  )}
                </button>
              </form>

              <div className="privacy-note">
                <ShieldCheck size={16} />
                <span>
                  Your access key is kept only in browser sessionStorage for this tab and sent via{" "}
                  <code>X-Access-Key</code>.
                </span>
              </div>
            </>
          ) : (
            <>
              <span className="form-kicker">WELCOME BACK</span>
              <h2>Connect to Upstox</h2>
              <p className="form-intro">
                Enter your Upstox API credentials and a fresh authorization code to unlock your scanner.
              </p>

              <form className="login-form" onSubmit={onSubmit}>
                <label htmlFor="api-key">API Key</label>
                <div className="input-wrap">
                  <Command size={17} />
                  <input
                    id="api-key"
                    autoComplete="off"
                    placeholder="Enter your Upstox API key"
                    value={form.api_key}
                    onChange={update("api_key")}
                    required
                  />
                </div>

                <label htmlFor="api-secret">API Secret</label>
                <div className="input-wrap">
                  <LockKeyhole size={17} />
                  <input
                    id="api-secret"
                    type={showSecret ? "text" : "password"}
                    autoComplete="new-password"
                    placeholder="Enter your API secret"
                    value={form.api_secret}
                    onChange={update("api_secret")}
                    required
                  />
                  <button
                    type="button"
                    className="visibility-toggle"
                    onClick={() => setShowSecret((prev) => !prev)}
                    aria-label={showSecret ? "Hide API secret" : "Show API secret"}
                  >
                    {showSecret ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>

                <div className="label-line">
                  <label htmlFor="request-token">Request Token</label>
                  <span>{form.request_token ? "CAPTURED FROM REDIRECT" : "ONE-TIME CODE"}</span>
                </div>
                <div className="input-wrap">
                  <ShieldCheck size={17} />
                  <input
                    id="request-token"
                    autoComplete="off"
                    placeholder="Paste the code from Upstox redirect"
                    value={form.request_token}
                    onChange={update("request_token")}
                    required
                  />
                </div>

                {error && (
                  <div className="error-message" role="alert">
                    {error}
                  </div>
                )}

                <button className="primary-button" type="submit" disabled={loading}>
                  {loading ? (
                    <>
                      <span className="spinner" /> Connecting securely…
                    </>
                  ) : (
                    <>
                      Connect account <ArrowRight size={17} />
                    </>
                  )}
                </button>
              </form>

              <div className="privacy-note">
                <LockKeyhole size={16} />
                <span>
                  Your Upstox access token stays on the backend server and is never sent back to
                  this browser.
                </span>
              </div>

              <div className="token-hint">
                <span className="hint-bar" />
                <span>
                  Request tokens are single-use.{" "}
                  <button
                    type="button"
                    className="inline-link-btn"
                    onClick={() => setGuideOpen(true)}
                  >
                    Need help generating a code?
                  </button>
                  {authRequired && onLockWorkspace && (
                    <>
                      {" · "}
                      <button
                        type="button"
                        className="inline-link-btn"
                        onClick={onLockWorkspace}
                      >
                        Lock workspace key
                      </button>
                    </>
                  )}
                </span>
              </div>
            </>
          )}
        </div>

        <div className="panel-footer">
          <span>© 2026 NORTHSTAR SCANNER</span>
          <span>
            {authRequired ? "PROTECTED DEPLOYMENT" : "LIVE WORKSPACE"}{" "}
            <span className="live-dot" />
          </span>
        </div>
      </section>

      <SetupGuideModal
        isOpen={guideOpen}
        onClose={() => setGuideOpen(false)}
        apiKey={form.api_key}
        mode="login"
        redirectUri={redirectUri}
      />
    </main>
  );
}
