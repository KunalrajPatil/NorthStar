import { useEffect, useState } from "react";
import { Check, Copy, ExternalLink, X } from "lucide-react";

export function SetupGuideModal({
  isOpen,
  onClose,
  apiKey = "",
  mode = "login",
  redirectUri = "http://localhost:8000/callback",
}) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    function onKeyDown(event) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const cleanKey = apiKey.trim();
  const effectiveRedirectUri = (redirectUri || "http://localhost:8000/callback").trim();
  const authUrl = `https://api.upstox.com/v2/login/authorization/dialog?response_type=code&client_id=${encodeURIComponent(
    cleanKey || "YOUR_API_KEY"
  )}&redirect_uri=${encodeURIComponent(effectiveRedirectUri)}`;

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(authUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="setup-guide-title"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="modal-card">
        <div className="modal-header">
          <div>
            <span className="card-overline">
              {mode === "login" ? "UPSTOX AUTHORIZATION" : "WORKSPACE & STRATEGY GUIDE"}
            </span>
            <h3 id="setup-guide-title">
              {mode === "login" ? "How to get your request token" : "How Northstar works"}
            </h3>
          </div>
          <button className="icon-button" type="button" onClick={onClose} aria-label="Close guide">
            <X size={18} />
          </button>
        </div>

        <div className="modal-body">
          <div className="guide-step">
            <span className="guide-num">1</span>
            <div>
              <strong>Set your Upstox redirect URI</strong>
              <p>
                In your Upstox Developer app settings, set the redirect URI to{" "}
                <code>{effectiveRedirectUri}</code>.
              </p>
            </div>
          </div>

          <div className="guide-step">
            <span className="guide-num">2</span>
            <div>
              <strong>Authorize &amp; copy the one-time code</strong>
              <p>
                Open the authorization link below, sign in, and copy the <code>code=</code> value
                from the redirected browser address bar.
              </p>
              <div className="auth-url-box">{authUrl}</div>
              <div className="guide-actions">
                <button className="outline-button" type="button" onClick={handleCopy}>
                  {copied ? <Check size={14} /> : <Copy size={14} />}
                  {copied ? "Copied URL" : "Copy auth URL"}
                </button>
                {cleanKey && (
                  <a
                    className="outline-button"
                    href={authUrl}
                    target="_blank"
                    rel="noreferrer"
                    style={{ textDecoration: "none" }}
                  >
                    <ExternalLink size={14} />
                    Open Upstox login
                  </a>
                )}
              </div>
            </div>
          </div>

          <div className="guide-step">
            <span className="guide-num">3</span>
            <div>
              <strong>Daily SMA crossover logic &amp; token lifetime</strong>
              <p>
                <strong>Bullish</strong> triggers when Short SMA crosses above Long SMA;{" "}
                <strong>Bearish</strong> triggers when it crosses below. Access tokens stay on
                your backend server and expire at 3:30 AM the following day.
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
