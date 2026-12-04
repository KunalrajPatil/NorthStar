# Nifty Scanner Login Dashboard

A local React + Vite dashboard with a FastAPI backend. It exchanges an Upstox one-time authorization code on the backend, stores the resulting access token in an ignored local file, and loads the user profile without sending the access token to the browser.

The **Signals** tab downloads the current Nifty 100 constituent CSV, maps symbols to Upstox NSE instrument keys, fetches daily candles, calculates configurable SMAs, and lists each stock's latest bullish or bearish crossover. It also shows crossover-day volume compared with its 20-day average. Historical requests use Upstox's V3 daily candle endpoint. The currently connected Upstox account is used for market data.

## Requirements

- Python 3.10+
- Node.js 20.19+ (Node.js 22 LTS is a good choice for this Vite version)
- An Upstox API key and API secret
- A fresh Upstox authorization code (request token)

The Upstox app's redirect URI must be exactly `http://localhost:8000/callback`. The login form submits this redirect URI to Upstox through the backend. Authorization codes are single-use; generate a fresh one each time you log in.

## Start the FastAPI backend

In PowerShell, from the project root:

```powershell
cd backend
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API is available at `http://127.0.0.1:8000`. Interactive API documentation is at `http://127.0.0.1:8000/docs`.

## Start the React frontend

Open a second PowerShell window from the project root:

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL shown in the terminal (normally `http://127.0.0.1:5173`). The backend must be running.

## Log in

1. Open this URL in your browser, replacing `YOUR_API_KEY` with your Upstox API key:

   ```text
   https://api.upstox.com/v2/login/authorization/dialog?response_type=code&client_id=YOUR_API_KEY&redirect_uri=http%3A%2F%2Flocalhost%3A8000%2Fcallback
   ```

2. Sign in and approve access. After Upstox redirects to `localhost:8000/callback`, copy the `code` value from the browser address bar. The local API may show a not-found page at that address; the code is still present in the URL.
3. Enter the API Key, API Secret, and fresh Request Token on the dashboard login page.
4. The backend exchanges the code, stores the access token at `backend/.data/upstox_session.json`, and returns only the profile fields shown in the User tab.

The saved token survives frontend and FastAPI hot reloads because it is stored outside the source files. Upstox access tokens expire at 3:30 AM the following day; after expiry, log in with a fresh request token. Use the sidebar logout button to remove the local saved token.

## Customize

- Edit visual styles and theme variables in `frontend/src/styles.css`.
- Edit page layout and dashboard tabs in `frontend/src/App.jsx`.
- Edit API routes and local token storage in `backend/app/main.py`.
- `UPSTOX_REDIRECT_URI` can override the backend default, but it must match the redirect URI registered in the Upstox app.

The app is intended for local development. Do not expose the development server publicly without adding production authentication, HTTPS, CSRF protections, and managed secret storage.
