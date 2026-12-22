// Authenticated API client for the local TTDBOT-AI backend (127.0.0.1 only).

const TOKEN_STORAGE_KEY = "ttdbot_ai_pairing_token";

export class ApiError extends Error {
  constructor(status, message, data = {}) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

class ApiClient {
  constructor() {
    this.token = "";
    this.connected = false;
    this.onConnectionChange = null;
    this._extractHashToken();
  }

  _extractHashToken() {
    // Desktop launcher passes token via URL fragment (#pair=...) so it never hits HTTP logs.
    const hash = window.location.hash || "";
    if (hash.startsWith("#pair=")) {
      const token = decodeURIComponent(hash.slice(6)).trim();
      if (token) {
        this.setToken(token);
      }
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      return;
    }
    try {
      const saved = sessionStorage.getItem(TOKEN_STORAGE_KEY) || localStorage.getItem(TOKEN_STORAGE_KEY) || "";
      this.token = saved;
    } catch {
      this.token = "";
    }
  }

  setToken(token) {
    this.token = (token || "").trim();
    try {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, this.token);
      // Do not persist in localStorage if empty
      if (this.token) {
        localStorage.setItem(TOKEN_STORAGE_KEY, this.token);
      } else {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
      }
    } catch {
      // Storage unavailable; keep token in memory only.
    }
  }

  clearToken() {
    this.token = "";
    try {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    } catch {
      // ignore
    }
  }

  _setConnected(flag) {
    if (this.connected !== flag) {
      this.connected = flag;
      if (this.onConnectionChange) this.onConnectionChange(flag);
    }
  }

  async checkHealth() {
    try {
      const res = await fetch("/api/health", { cache: "no-store" });
      if (!res.ok) throw new Error("Health check failed");
      return await res.json();
    } catch {
      this._setConnected(false);
      return null;
    }
  }

  async pair(token) {
    const res = await fetch("/api/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: token.trim() }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new ApiError(res.status, data.detail || "Invalid pairing token.", data);
    }
    this.setToken(token);
    this._setConnected(true);
    return data;
  }

  async request(path, options = {}) {
    const headers = Object.assign(
      { "Content-Type": "application/json" },
      options.headers || {}
    );
    if (this.token) {
      headers["X-TTDBOT-Token"] = this.token;
    }
    let res;
    try {
      res = await fetch(path, {
        ...options,
        headers,
        cache: "no-store",
      });
    } catch {
      this._setConnected(false);
      throw new ApiError(0, "Cannot reach the local TTDBOT-AI desktop service. Is it running?");
    }

    const data = await res.json().catch(() => ({}));
    if (res.status === 401) {
      this._setConnected(false);
      throw new ApiError(401, data.detail || "Pairing token required or invalid.", data);
    }
    this._setConnected(true);
    if (!res.ok) {
      throw new ApiError(res.status, data.detail || `Request failed (${res.status}).`, data);
    }
    return data;
  }

  get(path) { return this.request(path, { method: "GET" }); }
  post(path, body = {}) { return this.request(path, { method: "POST", body: JSON.stringify(body) }); }
  put(path, body = {}) { return this.request(path, { method: "PUT", body: JSON.stringify(body) }); }
  del(path) { return this.request(path, { method: "DELETE" }); }
}

export const api = new ApiClient();
