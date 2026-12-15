const ACCESS_KEY_STORAGE = "northstar_access_key";

export const API_ROOT = (() => {
  const configured = (import.meta.env.VITE_API_URL || "").trim();
  if (configured) return configured.replace(/\/+$/, "");
  if (
    typeof window !== "undefined" &&
    window.location.hostname !== "localhost" &&
    window.location.hostname !== "127.0.0.1"
  ) {
    // Same-origin deployment (e.g. Docker container serving both FastAPI & built SPA).
    return "";
  }
  return "http://127.0.0.1:8000";
})();

export function getAccessKey() {
  try {
    return window.sessionStorage.getItem(ACCESS_KEY_STORAGE) || "";
  } catch {
    return "";
  }
}

export function setAccessKey(value) {
  try {
    const clean = (value || "").trim();
    if (clean) {
      window.sessionStorage.setItem(ACCESS_KEY_STORAGE, clean);
    } else {
      window.sessionStorage.removeItem(ACCESS_KEY_STORAGE);
    }
  } catch {
    // Ignore storage quota / private mode restrictions.
  }
}

export function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const accessKey = getAccessKey();
  if (accessKey) {
    headers.set("X-Access-Key", accessKey);
  }
  return fetch(`${API_ROOT}${path}`, {
    ...options,
    headers,
  });
}
