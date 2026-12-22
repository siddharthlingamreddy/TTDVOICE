// TTDBOT-AI main application controller.
// Exactly 4 primary tabs: Pilgrims, Voice Assistant, Dates & Slots, Settings.

import { api } from "./api.js";
import { renderDatesView } from "./dates.js";
import { copyAllDetails, copyPilgrimField, navigatePilgrim, renderPilgrimsView, selectPilgrimByIndex } from "./pilgrims.js";
import { renderSettingsView } from "./settings.js";
import { normalizeShortcutEvent, toast } from "./utils.js";
import { initVoiceController, renderVoiceView, runVoiceCommandText, stopListening, toggleListening } from "./voice.js";

const TAB_TITLES = {
  pilgrims: "Pilgrims",
  voice: "Voice Assistant",
  dates: "Dates & Slots",
  settings: "Settings",
};

const state = {
  activeTab: "pilgrims",
  meta: null,
  settings: {
    theme: "dark",
    voice_language: "en-IN",
    voice_confirmations: true,
    voice_activation: "toggle",
    compact_mode: false,
    always_on_top: false,
    shortcuts: {
      prev_pilgrim: "Alt+ArrowLeft",
      next_pilgrim: "Alt+ArrowRight",
      copy_name: "Alt+1",
      copy_age: "Alt+2",
      copy_gender: "Alt+3",
      copy_id_type: "Alt+4",
      copy_all: "Alt+C",
      toggle_voice: "Alt+V",
      stop_voice: "Escape",
    },
  },
  groups: [],
  pilgrims: [],
  selectedPilgrimId: null,
  filterGroupId: null, // null = all, 0 = ungrouped, >0 = specific group
  searchQuery: "",
  sortBy: "order",
  sortDir: "asc",
  preferences: {},
  freefall: null,
  voiceLog: [],
  voiceStatus: "Idle",
  voiceListening: false,
  pendingClarification: null,
};

const hooks = {
  switchTab,
  refreshAll,
  refreshPilgrims,
  refreshGroups,
  refreshMeta,
  applyTheme,
  applyCompactMode,
  updateStatusBadges,
  updatePositionIndicator,
  onPreferencesUpdated: () => {
    if (state.activeTab === "pilgrims") renderPilgrimsView(state, hooks);
  },
  onVoiceStateChange: (listening, statusText) => {
    state.voiceListening = listening;
    state.voiceStatus = statusText;
    const quickBtn = document.getElementById("btn-quick-voice");
    const quickLbl = document.getElementById("quick-voice-label");
    quickBtn.classList.toggle("listening", listening);
    quickLbl.textContent = listening ? "Listening…" : "Voice";
    if (state.activeTab === "voice") renderVoiceView(state, hooks);
  },
  runCommand: (text, isRepeatBypass = false) => runVoiceCommandText(text, state, hooks, isRepeatBypass),
  openPairModal,
  getSelectedPilgrim,
};

export function getSelectedPilgrim() {
  if (!state.pilgrims.length) return null;
  let found = state.pilgrims.find((p) => p.id === state.selectedPilgrimId);
  if (!found) {
    found = state.pilgrims[0];
    state.selectedPilgrimId = found.id;
  }
  return found;
}

function updatePositionIndicator() {
  const chip = document.getElementById("position-indicator");
  const total = state.pilgrims.length;
  if (!total) {
    chip.textContent = "0 of 0";
    return;
  }
  const idx = state.pilgrims.findIndex((p) => p.id === state.selectedPilgrimId);
  const pos = idx >= 0 ? idx + 1 : 1;
  chip.textContent = `${pos} of ${total}`;
}

function updateStatusBadges() {
  const connBadge = document.getElementById("conn-badge");
  const connText = document.getElementById("conn-text");
  const offlineBanner = document.getElementById("offline-banner");
  if (api.connected) {
    connBadge.className = "status-pill status-online";
    connText.textContent = "Desktop Connected";
    offlineBanner.classList.add("hidden");
  } else {
    connBadge.className = "status-pill status-offline";
    connText.textContent = "Disconnected";
    offlineBanner.classList.remove("hidden");
  }

  const ffBadge = document.getElementById("freefall-badge");
  const ffText = document.getElementById("freefall-text");
  const ff = state.freefall || (state.meta && state.meta.freefall);
  if (!ff || !ff.enabled) {
    ffBadge.className = "status-pill status-muted";
    ffText.textContent = "Freefall: Off";
  } else if (ff.connected) {
    ffBadge.className = "status-pill status-online";
    ffText.textContent = "Freefall: Connected";
  } else {
    ffBadge.className = "status-pill status-offline";
    ffText.textContent = "Freefall: Offline";
  }
}

function applyTheme(theme) {
  const t = theme === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", t);
  state.settings.theme = t;
  const btn = document.getElementById("btn-theme-toggle");
  if (btn) btn.textContent = t === "dark" ? "Light" : "Dark";
}

function applyCompactMode(enabled) {
  const flag = Boolean(enabled);
  document.body.classList.toggle("compact-mode", flag);
  state.settings.compact_mode = flag;
  const btn = document.getElementById("btn-compact-toggle");
  if (btn) btn.textContent = flag ? "Full View" : "Compact Mode";
}

function switchTab(tab) {
  if (!TAB_TITLES[tab]) tab = "pilgrims";
  state.activeTab = tab;
  document.getElementById("page-title").textContent = TAB_TITLES[tab];

  document.querySelectorAll(".nav-item").forEach((btn) => {
    const active = btn.dataset.tab === tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });

  document.querySelectorAll(".view").forEach((el) => {
    el.classList.toggle("active", el.id === `view-${tab}`);
  });

  renderActiveTab();
}

function renderActiveTab() {
  updatePositionIndicator();
  updateStatusBadges();
  if (state.activeTab === "pilgrims") renderPilgrimsView(state, hooks);
  else if (state.activeTab === "voice") renderVoiceView(state, hooks);
  else if (state.activeTab === "dates") renderDatesView(state, hooks);
  else if (state.activeTab === "settings") renderSettingsView(state, hooks);
}

async function refreshMeta() {
  const meta = await api.get("/api/meta");
  state.meta = meta;
  state.freefall = meta.freefall;
  updateStatusBadges();
}

async function refreshGroups() {
  const res = await api.get("/api/groups");
  state.groups = res.groups || [];
}

async function refreshPilgrims() {
  const params = new URLSearchParams();
  if (state.searchQuery.trim()) params.set("search", state.searchQuery.trim());
  if (state.filterGroupId !== null) params.set("group_id", String(state.filterGroupId));
  params.set("sort_by", state.sortBy);
  params.set("sort_dir", state.sortDir);
  const res = await api.get(`/api/pilgrims?${params.toString()}`);
  state.pilgrims = res.pilgrims || [];
  if (!state.pilgrims.some((p) => p.id === state.selectedPilgrimId)) {
    state.selectedPilgrimId = state.pilgrims.length ? state.pilgrims[0].id : null;
  }
  updatePositionIndicator();
}

async function refreshAll() {
  const [metaRes, settingsRes, groupsRes, prefsRes] = await Promise.all([
    api.get("/api/meta"),
    api.get("/api/settings"),
    api.get("/api/groups"),
    api.get("/api/preferences"),
  ]);
  state.meta = metaRes;
  state.freefall = metaRes.freefall;
  state.settings = settingsRes.settings;
  state.groups = groupsRes.groups || [];
  state.preferences = prefsRes.preferences || {};

  applyTheme(state.settings.theme);
  applyCompactMode(state.settings.compact_mode);
  await refreshPilgrims();
  renderActiveTab();
}

function openPairModal() {
  const modal = document.getElementById("pair-modal");
  const input = document.getElementById("pair-token-input");
  const err = document.getElementById("pair-error");
  err.classList.add("hidden");
  input.value = api.token || "";
  modal.classList.remove("hidden");
  setTimeout(() => input.focus(), 50);
}

function closePairModal() {
  document.getElementById("pair-modal").classList.add("hidden");
}

function bindGlobalEvents() {
  api.onConnectionChange = () => updateStatusBadges();

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.getElementById("btn-theme-toggle").addEventListener("click", async () => {
    const next = state.settings.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    if (api.connected) {
      try {
        await api.put("/api/settings", { theme: next });
      } catch (err) {
        toast(err.message, "warn");
      }
    }
    if (state.activeTab === "settings") renderSettingsView(state, hooks);
  });

  document.getElementById("btn-compact-toggle").addEventListener("click", async () => {
    const next = !state.settings.compact_mode;
    applyCompactMode(next);
    if (api.connected) {
      try {
        await api.put("/api/settings", { compact_mode: next });
      } catch {
        // non-fatal
      }
    }
  });

  document.getElementById("btn-topmost-toggle").addEventListener("click", async () => {
    if (!api.connected) {
      toast("Connect to the desktop service first.", "warn");
      return;
    }
    const target = !state.settings.always_on_top;
    try {
      const res = await api.post("/api/desktop/topmost", { always_on_top: target });
      if (res.supported && res.ok) {
        state.settings.always_on_top = res.always_on_top;
        await api.put("/api/settings", { always_on_top: res.always_on_top });
        document.getElementById("btn-topmost-toggle").textContent = res.always_on_top ? "Pinned" : "Pin";
        toast(res.always_on_top ? "Window pinned on top." : "Window unpinned.", "ok");
      } else {
        toast(res.reason || "Always-on-top is only available in desktop launcher mode.", "info", 5000);
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("btn-open-ttd").addEventListener("click", async () => {
    const url = (state.meta && state.meta.official_ttd_url) || "https://ttdevasthanams.ap.gov.in/";
    window.open(url, "_blank", "noopener,noreferrer");
  });

  document.getElementById("btn-quick-voice").addEventListener("click", () => {
    toggleListening(state, hooks);
  });

  document.getElementById("btn-retry-connect").addEventListener("click", async () => {
    await bootstrapConnection(true);
  });

  document.getElementById("btn-pair-cancel").addEventListener("click", closePairModal);
  document.getElementById("btn-pair-submit").addEventListener("click", async () => {
    const input = document.getElementById("pair-token-input");
    const err = document.getElementById("pair-error");
    err.classList.add("hidden");
    try {
      await api.pair(input.value);
      closePairModal();
      await refreshAll();
      toast("Paired with local TTDBOT-AI desktop service.", "ok");
    } catch (e) {
      err.textContent = e.message;
      err.classList.remove("hidden");
    }
  });

  // Global keyboard shortcuts (disabled while typing inside inputs/textareas/selects)
  document.addEventListener("keydown", (e) => {
    const tag = (document.activeElement && document.activeElement.tagName) || "";
    const inInput = ["INPUT", "TEXTAREA", "SELECT"].includes(tag);
    const modalOpen = !document.getElementById("modal-root").classList.contains("hidden")
      || !document.getElementById("pair-modal").classList.contains("hidden");

    const combo = normalizeShortcutEvent(e);
    const sc = state.settings.shortcuts || {};

    if (combo === (sc.stop_voice || "Escape") && state.voiceListening) {
      e.preventDefault();
      stopListening();
      return;
    }

    if (inInput || modalOpen) return;
    if (!api.connected) return;

    if (combo === sc.prev_pilgrim) {
      e.preventDefault();
      navigatePilgrim(-1, state, hooks);
    } else if (combo === sc.next_pilgrim) {
      e.preventDefault();
      navigatePilgrim(1, state, hooks);
    } else if (combo === sc.copy_name) {
      e.preventDefault();
      const p = getSelectedPilgrim();
      if (p) copyPilgrimField(p, "full_name", state, hooks);
    } else if (combo === sc.copy_age) {
      e.preventDefault();
      const p = getSelectedPilgrim();
      if (p) copyPilgrimField(p, "age", state, hooks);
    } else if (combo === sc.copy_gender) {
      e.preventDefault();
      const p = getSelectedPilgrim();
      if (p) copyPilgrimField(p, "gender", state, hooks);
    } else if (combo === sc.copy_id_type) {
      e.preventDefault();
      const p = getSelectedPilgrim();
      if (p) copyPilgrimField(p, "id_type", state, hooks);
    } else if (combo === sc.copy_all) {
      e.preventDefault();
      const p = getSelectedPilgrim();
      if (p) copyAllDetails(p, state, hooks);
    } else if (combo === sc.toggle_voice) {
      e.preventDefault();
      toggleListening(state, hooks);
    } else if (combo === "Home") {
      e.preventDefault();
      selectPilgrimByIndex(1, state, hooks);
    }
  });
}

async function bootstrapConnection(promptOnAuthFail = true) {
  const health = await api.checkHealth();
  if (!health) {
    updateStatusBadges();
    renderActiveTab();
    toast("Local TTDBOT-AI service not reachable. Start Start-TTDBOT-AI.bat.", "warn", 5000);
    return;
  }
  if (!api.token) {
    updateStatusBadges();
    renderActiveTab();
    if (promptOnAuthFail) openPairModal();
    return;
  }
  try {
    await refreshAll();
  } catch (err) {
    if (err.status === 401) {
      updateStatusBadges();
      renderActiveTab();
      if (promptOnAuthFail) openPairModal();
    } else {
      toast(err.message, "error");
    }
  }
}

initVoiceController(state, hooks);
bindGlobalEvents();
bootstrapConnection(true);
