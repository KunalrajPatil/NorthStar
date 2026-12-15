# Deploying Northstar Scanner for Free ($0 Stack)

Northstar Scanner supports every feature cleanly in cloud deployments without losing paper-trading state or backtest candle caches when free containers restart or redeploy:

- **Database**: Free PostgreSQL on **Neon** or **Supabase** via `DATABASE_URL` (falls back to local SQLite `backend/.data/northstar.db` automatically on your PC).
  - Stores your **Upstox daily session token** (`upstox_session` in `kv_store`).
  - Stores **UT Bot Stepped TSL Live Paper Trading** state, open positions, closed trades, and equity metrics (`paper_trading_ut_tsl` in `kv_store`).
  - Caches **multi-year Upstox daily OHLCV candles** (`daily_candles_cache`) across restarts so repeat backtests stay fast.
- **Security Gate**: Setting `APP_ACCESS_KEY` protects all `/api/*` endpoints so strangers visiting your public URL cannot view your account, trigger scans, or touch paper trades.
- **Keep-Alive Cron**: `/api/cron/paper-tick` lets a free scheduler tick live paper trading every minute during NSE market hours even on free hosts that sleep after idle periods.

---

## Step 1: Create a Free PostgreSQL Database (2 minutes)

1. Sign in to **Neon** (`neon.tech`) or **Supabase** (`supabase.com`) — both have permanent free tiers with no credit card required.
2. Create a project (choose Mumbai / Singapore / closest region for lowest Upstox latency).
3. Copy your PostgreSQL connection string (`postgresql://...` with `?sslmode=require` on Neon).
   - Keep this value as `DATABASE_URL`. Tables (`kv_store` and `daily_candles_cache`) are created automatically on startup.

---

## Step 2: Choose Your Free Hosting Architecture

### Option A — Split Stack: Vercel (Frontend) + Render Free Web Service (Backend) [Recommended]

#### A1. Deploy the Backend on Render (Free)
1. Push this repository to GitHub (make sure `backend/.data/`, `.env`, and `credentials.txt` stay untracked as configured in `.gitignore`).
2. In Render Dashboard -> **New + -> Web Service** (or **New + -> Blueprint** using [`render.yaml`](./render.yaml)):
   - **Root Directory**: `backend`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path**: `/api/health`
3. Add Environment Variables:
   - `DATABASE_URL` = your Neon / Supabase connection string
   - `APP_ACCESS_KEY` = any strong password/passphrase you choose
   - `CRON_SECRET` = another random secret string
   - Set `UPSTOX_REDIRECT_URI` and `FRONTEND_ORIGINS` once Step A2 gives you the frontend URL.
4. Copy your Render backend URL, e.g. `https://northstar-api.onrender.com`.

#### A2. Deploy the Frontend on Vercel (Free)
1. In Vercel -> **Add New -> Project** -> import your GitHub repo.
2. Set **Root Directory** to `frontend` (`frontend/vercel.json` is detected automatically so `/callback` routes cleanly).
3. Add Environment Variable:
   - `VITE_API_URL` = `https://northstar-api.onrender.com` (no trailing slash)
4. Deploy and copy your Vercel URL, e.g. `https://northstar-scanner.vercel.app`.

#### A3. Connect Backend CORS & Upstox Redirect URI
1. Back in Render backend Environment Variables:
   - `FRONTEND_ORIGINS` = `https://northstar-scanner.vercel.app`
   - `UPSTOX_REDIRECT_URI` = `https://northstar-scanner.vercel.app/callback`
2. In your **Upstox Developer Console** -> Edit App -> set Redirect URI to:
   - `https://northstar-scanner.vercel.app/callback`
   (With this frontend `/callback` URL, Upstox redirects straight back to your dashboard and automatically populates the Request Token box!)

---

### Option B — Single-Container Docker (Koyeb Free / Render Docker / Hugging Face Spaces)

The root [`Dockerfile`](./Dockerfile) builds the React bundle and configures FastAPI (`SERVE_STATIC_FRONTEND=1`) to serve both `/api/*` and the web UI from one URL (no CORS needed):

1. Deploy from your GitHub repo using Docker (`Dockerfile` at repo root).
2. Leave `VITE_API_URL` unset (or empty) so the frontend uses same-origin requests.
3. Set Environment Variables:
   - `DATABASE_URL` = your Neon / Supabase Postgres URL
   - `APP_ACCESS_KEY` = your workspace passphrase
   - `CRON_SECRET` = your cron secret
   - `UPSTOX_REDIRECT_URI` = `https://your-app-domain/callback`
4. Set the same `https://your-app-domain/callback` URL in Upstox Developer Console.
   - Note: With Option B, `/callback` hits the backend route directly, displays the one-time `code`, and gives a one-click link back to the dashboard; or if your redirect points to `/` instead of `/callback`, the frontend captures `?code=` automatically on page load.

---

## Step 3: Keep Live Paper Trading Awake During Market Hours (Free)

Free web services like Render sleep after ~15 minutes with no incoming HTTP traffic. To keep **UT Bot Stepped TSL Paper Trading** executing reliably from 09:15–15:30 IST:

1. Create a free job on **cron-job.org** (or UptimeRobot / GitHub Actions).
2. Configure a **1-minute** schedule (Mon–Fri, 09:15–15:30 IST / 03:45–10:00 UTC) calling:
   - **Method**: `POST` (or `GET`)
   - **URL**: `https://your-backend-url/api/cron/paper-tick`
   - **Header**: `X-Cron-Secret: <your CRON_SECRET>` (or `X-Access-Key: <your APP_ACCESS_KEY>`)
3. If paper trading is paused (`enabled: false`), `/api/cron/paper-tick` immediately returns `{"status": "idle", "paper_enabled": false}` with zero Upstox API calls.
4. When active, it runs one synchronized `run_paper_tick()` pass and updates your positions & P&L in PostgreSQL.

---

## Step 4: Verify Your Deployment

1. Open `https://your-backend-url/api/health` in a browser and confirm:
   - `"status": "ok"`
   - `"database": "postgres"` (confirms `DATABASE_URL` connected cleanly)
   - `"auth_required": true` (confirms `APP_ACCESS_KEY` is protecting your routes)
   - `"redirect_uri"` matches your Upstox Developer app setting
2. Open your frontend URL -> enter `APP_ACCESS_KEY` -> log in with Upstox once a trading day.
