// Settings, Privacy/Security status, Backups, Export/Import, Freefall adapter, and Pairing.

import { api } from "./api.js";
import { confirmDialog, downloadJson, escapeHtml, formatBytes, toast } from "./utils.js";

const ORDERABLE_FIELDS = ["full_name", "age", "gender", "id_type", "gothram", "notes"];

export async function renderSettingsView(state, hooks) {
  const container = document.getElementById("view-settings");
  const s = state.settings || {};
  const meta = state.meta || {};
  const sec = meta.security || {};
  const ff = state.freefall || meta.freefall || {};
  let backups = [];
  if (api.connected) {
    try {
      const bRes = await api.get("/api/backups");
      backups = bRes.backups || [];
    } catch {
      backups = [];
    }
  }

  const order = Array.isArray(s.clipboard_field_order) ? s.clipboard_field_order : ["full_name", "age", "gender", "id_type"];
  const shortcuts = s.shortcuts || {};

  container.innerHTML = `
    <div class="settings-grid">
      <!-- Appearance & Voice -->
      <div class="card">
        <div class="card-header"><h2 class="card-title">Appearance &amp; Voice</h2></div>
        <div class="setting-row">
          <div>
            <strong>Theme</strong>
            <div class="soft" style="font-size:12px;">Dark is default for low eye strain.</div>
          </div>
          <select id="set-theme" class="select" style="width:auto;">
            <option value="dark" ${s.theme !== "light" ? "selected" : ""}>Dark</option>
            <option value="light" ${s.theme === "light" ? "selected" : ""}>Light</option>
          </select>
        </div>
        <div class="setting-row">
          <div><strong>Voice Language</strong></div>
          <select id="set-voice-lang" class="select" style="width:auto;">
            <option value="en-IN" ${s.voice_language === "en-IN" ? "selected" : ""}>English (India)</option>
            <option value="en-US" ${s.voice_language === "en-US" ? "selected" : ""}>English (US)</option>
            <option value="en-GB" ${s.voice_language === "en-GB" ? "selected" : ""}>English (UK)</option>
            <option value="te-IN" ${s.voice_language === "te-IN" ? "selected" : ""}>Telugu (India)</option>
            <option value="ta-IN" ${s.voice_language === "ta-IN" ? "selected" : ""}>Tamil (India)</option>
            <option value="hi-IN" ${s.voice_language === "hi-IN" ? "selected" : ""}>Hindi (India)</option>
          </select>
        </div>
        <div class="setting-row">
          <div><strong>Speech Recognition Provider</strong></div>
          <select id="set-voice-provider" class="select" style="width:auto;">
            <option value="browser_web_speech" ${s.voice_provider !== "manual_only" ? "selected" : ""}>Browser Web Speech API</option>
            <option value="manual_only" ${s.voice_provider === "manual_only" ? "selected" : ""}>Manual Command Box Only</option>
          </select>
        </div>
        <div class="setting-row">
          <div><strong>Activation Method</strong></div>
          <select id="set-voice-activation" class="select" style="width:auto;">
            <option value="toggle" ${s.voice_activation !== "push_to_talk" ? "selected" : ""}>Toggle (Continuous)</option>
            <option value="push_to_talk" ${s.voice_activation === "push_to_talk" ? "selected" : ""}>Single Utterance</option>
          </select>
        </div>
        <div class="setting-row">
          <div>
            <strong>Spoken Confirmations</strong>
            <div class="soft" style="font-size:12px;">Read back navigation/copy confirmations via browser TTS.</div>
          </div>
          <input id="set-voice-confirm" type="checkbox" ${s.voice_confirmations ? "checked" : ""} />
        </div>
        <div class="setting-row">
          <div>
            <strong>Duplicate Suppression Window (ms)</strong>
            <div class="soft" style="font-size:12px;">Blocks repeated identical voice commands.</div>
          </div>
          <input id="set-dedup-ms" class="input" type="number" min="300" max="8000" style="width:100px;" value="${escapeHtml(s.voice_dedup_window_ms || 1800)}" />
        </div>
        <div style="margin-top:12px; display:flex; justify-content:flex-end;">
          <button id="btn-save-voice-settings" class="btn btn-primary btn-sm" ${api.connected ? "" : "disabled"}>Save Voice Settings</button>
        </div>
      </div>

      <!-- Clipboard Engine -->
      <div class="card">
        <div class="card-header"><h2 class="card-title">Clipboard Format &amp; Safety</h2></div>
        <div class="form-grid">
          <div class="form-full">
            <label class="field-label" for="set-clip-format">Copy All Format (non-sensitive only)</label>
            <select id="set-clip-format" class="select">
              <option value="labeled" ${s.clipboard_format === "labeled" ? "selected" : ""}>Labeled lines (Full Name: …)</option>
              <option value="compact" ${s.clipboard_format === "compact" ? "selected" : ""}>Compact values (one per line)</option>
              <option value="tsv" ${s.clipboard_format === "tsv" ? "selected" : ""}>Tab-separated (TSV)</option>
              <option value="single_line" ${s.clipboard_format === "single_line" ? "selected" : ""}>Single line (pipe separated)</option>
              <option value="custom" ${s.clipboard_format === "custom" ? "selected" : ""}>Custom template</option>
            </select>
          </div>
          <div class="form-full">
            <label class="field-label" for="set-clip-order">Field Order (comma-separated, non-sensitive only)</label>
            <input id="set-clip-order" class="input" value="${escapeHtml(order.join(", "))}" />
            <div class="soft" style="font-size:11.5px; margin-top:3px;">Allowed: ${ORDERABLE_FIELDS.join(", ")}</div>
          </div>
          <div class="form-full">
            <label class="field-label" for="set-clip-template">Custom Template (sensitive fields always excluded)</label>
            <input id="set-clip-template" class="input" value="${escapeHtml(s.clipboard_custom_template || "{full_name} | {age} | {gender} | {id_type}")}" />
          </div>
          <div class="form-full">
            <label class="field-label" for="set-clip-clear">Auto-clear sensitive clipboard after (seconds, 0 = off)</label>
            <input id="set-clip-clear" class="input" type="number" min="0" max="300" value="${escapeHtml(s.auto_clear_sensitive_clipboard_sec ?? 30)}" />
          </div>
        </div>
        <div style="margin-top:12px; display:flex; justify-content:flex-end;">
          <button id="btn-save-clip-settings" class="btn btn-primary btn-sm" ${api.connected ? "" : "disabled"}>Save Clipboard Settings</button>
        </div>
      </div>

      <!-- Keyboard Shortcuts -->
      <div class="card">
        <div class="card-header"><h2 class="card-title">Keyboard Shortcuts</h2></div>
        <div class="kv-list">
          ${[
            ["prev_pilgrim", "Previous Pilgrim"],
            ["next_pilgrim", "Next Pilgrim"],
            ["copy_name", "Copy Name"],
            ["copy_age", "Copy Age"],
            ["copy_gender", "Copy Gender"],
            ["copy_id_type", "Copy ID Type"],
            ["copy_all", "Copy All (Non-Sensitive)"],
            ["toggle_voice", "Start/Stop Voice"],
            ["stop_voice", "Stop Listening"],
          ].map(([k, label]) => `
            <div class="kv-row" style="align-items:center;">
              <span>${label}</span>
              <input class="input shortcut-input" data-key="${k}" style="width:150px; font-family:var(--font-mono); font-size:12px;" value="${escapeHtml(shortcuts[k] || "")}" />
            </div>
          `).join("")}
        </div>
        <div style="margin-top:12px; display:flex; justify-content:flex-end;">
          <button id="btn-save-shortcuts" class="btn btn-primary btn-sm" ${api.connected ? "" : "disabled"}>Save Shortcuts</button>
        </div>
      </div>

      <!-- Privacy & Security Status -->
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Privacy &amp; Security Status</h2>
          <span class="badge ${sec.crypto_selftest_ok ? "badge-ok" : "badge-warn"}">${sec.crypto_selftest_ok ? "Encryption Verified" : "Disconnected"}</span>
        </div>
        <div class="kv-list">
          <div class="kv-row"><span class="muted">Field Encryption</span><strong>${escapeHtml(sec.encryption || "—")}</strong></div>
          <div class="kv-row"><span class="muted">Key Storage</span><strong>${escapeHtml(sec.key_protection || "—")}</strong></div>
          <div class="kv-row"><span class="muted">SQLite Integrity</span><strong>${sec.db_integrity ? (sec.db_integrity.ok ? "OK" : escapeHtml(sec.db_integrity.detail)) : "—"}</strong></div>
          <div class="kv-row"><span class="muted">Schema Version</span><strong>${sec.db_integrity ? escapeHtml(sec.db_integrity.schema_version) : "—"}</strong></div>
          <div class="kv-row"><span class="muted">Database Binding</span><strong>localhost (127.0.0.1 only)</strong></div>
          <div class="kv-row"><span class="muted">Analytics / Telemetry</span><strong>Disabled (zero external calls)</strong></div>
        </div>
        <div class="setting-row" style="margin-top:10px;">
          <div>
            <strong>External AI Interpretation Consent</strong>
            <div class="soft" style="font-size:12px;">Keep OFF to stay 100% deterministic and local-only.</div>
          </div>
          <input id="set-ai-consent" type="checkbox" ${s.ai_consent_given ? "checked" : ""} />
        </div>
        <div style="margin-top:12px; display:flex; gap:8px; justify-content:flex-end; flex-wrap:wrap;">
          <button id="btn-save-privacy" class="btn btn-secondary btn-sm" ${api.connected ? "" : "disabled"}>Save Privacy</button>
          <button id="btn-wipe-data" class="btn btn-danger btn-sm" ${api.connected ? "" : "disabled"}>Secure Wipe All Data</button>
        </div>
      </div>

      <!-- Freefall Optional Integration -->
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Freefall Integration (Optional)</h2>
          <span class="badge ${ff.connected ? "badge-ok" : "badge-muted"}">${ff.connected ? "Connected" : "Optional / Disconnected"}</span>
        </div>
        <p class="muted" style="margin:0 0 10px; font-size:12.5px;">
          Connects to a local <code>freefall</code> brain (MIT License, <code>${escapeHtml(ff.protocol || "urn:freefall:protocol:v1")}</code>) in strict <strong>dry-run</strong> mode. Never sends sensitive IDs or automates TTD booking forms. TTDBOT-AI works completely without Freefall.
        </p>
        <div class="setting-row">
          <div><strong>Enable Optional Freefall Adapter</strong></div>
          <input id="set-ff-enabled" type="checkbox" ${ff.enabled ? "checked" : ""} />
        </div>
        <div style="margin:8px 0;">
          <label class="field-label" for="set-ff-url">Local Freefall WebSocket URL</label>
          <input id="set-ff-url" class="input" value="${escapeHtml(ff.url || "ws://127.0.0.1:8765/v1/session")}" />
        </div>
        ${ff.last_error ? `<p class="form-warn" style="margin:6px 0;">${escapeHtml(ff.last_error)}</p>` : ""}
        <ul class="soft" style="margin:8px 0 10px; padding-left:18px; font-size:12px;">
          ${(ff.windows_limitations || []).map((l) => `<li>${escapeHtml(l)}</li>`).join("")}
        </ul>
        <div style="display:flex; gap:8px; justify-content:flex-end;">
          <button id="btn-ff-probe" class="btn btn-secondary btn-sm" ${api.connected ? "" : "disabled"}>Test Connection</button>
          <button id="btn-ff-save" class="btn btn-primary btn-sm" ${api.connected ? "" : "disabled"}>Save</button>
        </div>
      </div>

      <!-- Desktop / Web Connection & Pairing -->
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Desktop / Web Pairing</h2>
          <span class="badge ${api.connected ? "badge-ok" : "badge-danger"}">${api.connected ? "Paired" : "Disconnected"}</span>
        </div>
        <p class="muted" style="margin:0 0 10px; font-size:12.5px;">
          A hosted website cannot directly read your local SQLite database. Open this companion from your local desktop service on <code>127.0.0.1</code> and pair explicitly.
        </p>
        <div style="display:flex; gap:8px; flex-wrap:wrap;">
          <button id="btn-copy-token" class="btn btn-secondary btn-sm" ${api.token ? "" : "disabled"}>Copy Pairing Token</button>
          <button id="btn-open-pair" class="btn btn-secondary btn-sm">Enter Token</button>
          <button id="btn-rotate-token" class="btn btn-danger btn-sm" ${api.connected ? "" : "disabled"}>Rotate Token</button>
        </div>
      </div>

      <!-- Backups, Export & Import -->
      <div class="card" style="grid-column: 1 / -1;">
        <div class="card-header">
          <h2 class="card-title">Database Backup, Export &amp; Import</h2>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <button id="btn-create-backup" class="btn btn-primary btn-sm" ${api.connected ? "" : "disabled"}>Create Local Backup</button>
            <button id="btn-export-safe" class="btn btn-secondary btn-sm" ${api.connected ? "" : "disabled"}>Export Non-Sensitive JSON</button>
            <button id="btn-export-enc" class="btn btn-secondary btn-sm" ${api.connected ? "" : "disabled"}>Export Encrypted (Full)</button>
            <label class="btn btn-outline btn-sm" style="margin:0;">
              Import JSON
              <input id="input-import-file" type="file" accept=".json,application/json" style="display:none;" ${api.connected ? "" : "disabled"} />
            </label>
          </div>
        </div>
        ${backups.length === 0
          ? `<p class="muted" style="margin:0;">No local SQLite backups created yet.</p>`
          : `<div class="kv-list">
              ${backups.map((b) => `
                <div class="copy-tile">
                  <div class="copy-tile-info">
                    <div class="copy-tile-value" style="font-family:var(--font-mono); font-size:13px;">${escapeHtml(b.filename)}</div>
                    <div class="soft" style="font-size:12px;">${formatBytes(b.size_bytes)} · ${escapeHtml(b.modified_at)}</div>
                  </div>
                  <button class="btn btn-secondary btn-sm btn-restore-backup" data-file="${escapeHtml(b.filename)}">Restore</button>
                </div>
              `).join("")}
            </div>`}
      </div>
    </div>
  `;

  // Bind Settings handlers
  container.querySelector("#set-theme").addEventListener("change", async (e) => {
    const t = e.target.value;
    hooks.applyTheme(t);
    if (api.connected) {
      await api.put("/api/settings", { theme: t });
      toast(`Theme set to ${t}.`, "ok");
    }
  });

  const saveVoice = container.querySelector("#btn-save-voice-settings");
  saveVoice.addEventListener("click", async () => {
    try {
      const res = await api.put("/api/settings", {
        voice_language: container.querySelector("#set-voice-lang").value,
        voice_provider: container.querySelector("#set-voice-provider").value,
        voice_activation: container.querySelector("#set-voice-activation").value,
        voice_confirmations: container.querySelector("#set-voice-confirm").checked,
        voice_dedup_window_ms: parseInt(container.querySelector("#set-dedup-ms").value, 10) || 1800,
      });
      state.settings = res.settings;
      toast("Voice settings saved.", "ok");
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-save-clip-settings").addEventListener("click", async () => {
    const rawOrder = container.querySelector("#set-clip-order").value
      .split(",")
      .map((x) => x.trim())
      .filter((x) => ORDERABLE_FIELDS.includes(x));
    if (!rawOrder.length) {
      toast(`Field order must include at least one of: ${ORDERABLE_FIELDS.join(", ")}`, "error");
      return;
    }
    try {
      const res = await api.put("/api/settings", {
        clipboard_format: container.querySelector("#set-clip-format").value,
        clipboard_field_order: rawOrder,
        clipboard_custom_template: container.querySelector("#set-clip-template").value,
        auto_clear_sensitive_clipboard_sec: parseInt(container.querySelector("#set-clip-clear").value, 10) || 0,
      });
      state.settings = res.settings;
      toast("Clipboard settings saved.", "ok");
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-save-shortcuts").addEventListener("click", async () => {
    const sc = {};
    container.querySelectorAll(".shortcut-input").forEach((inp) => {
      sc[inp.dataset.key] = inp.value.trim();
    });
    try {
      const res = await api.put("/api/settings", { shortcuts: sc });
      state.settings = res.settings;
      toast("Keyboard shortcuts saved.", "ok");
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-save-privacy").addEventListener("click", async () => {
    try {
      const res = await api.put("/api/settings", {
        ai_consent_given: container.querySelector("#set-ai-consent").checked,
      });
      state.settings = res.settings;
      toast("Privacy settings saved.", "ok");
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-wipe-data").addEventListener("click", async () => {
    const phrase = window.prompt("This permanently overwrites and deletes ALL pilgrims, groups, and preferences.\n\nType DELETE ALL to confirm:");
    if (phrase !== "DELETE ALL") {
      toast("Secure wipe cancelled.", "info");
      return;
    }
    try {
      await api.post("/api/data/wipe", { confirm_phrase: phrase });
      await hooks.refreshAll();
      toast("All local pilgrim data securely wiped.", "ok");
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-ff-save").addEventListener("click", async () => {
    try {
      const res = await api.post("/api/freefall/configure", {
        enabled: container.querySelector("#set-ff-enabled").checked,
        url: container.querySelector("#set-ff-url").value.trim(),
      });
      state.freefall = res.freefall;
      hooks.updateStatusBadges();
      toast("Freefall adapter settings saved.", "ok");
      renderSettingsView(state, hooks);
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-ff-probe").addEventListener("click", async () => {
    try {
      const res = await api.post("/api/freefall/probe", {});
      state.freefall = res.freefall;
      hooks.updateStatusBadges();
      if (res.freefall.connected) toast("Connected to Freefall brain (dry-run).", "ok");
      else toast(res.freefall.last_error || "Freefall unreachable.", "warn", 5500);
      renderSettingsView(state, hooks);
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-copy-token").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(api.token);
      toast("Pairing token copied. Share only with trusted local browser tabs.", "ok");
    } catch {
      toast("Could not copy automatically. Use your desktop launcher output.", "warn");
    }
  });

  container.querySelector("#btn-open-pair").addEventListener("click", () => hooks.openPairModal());

  container.querySelector("#btn-rotate-token").addEventListener("click", async () => {
    const ok = await confirmDialog({
      title: "Rotate Pairing Token",
      message: "Generate a new pairing token? Any other open browser tabs will need the new token to reconnect.",
      confirmLabel: "Rotate Token",
      danger: true,
    });
    if (!ok) return;
    try {
      const res = await api.post("/api/auth/rotate-token", {});
      api.setToken(res.pairing_token);
      toast("Pairing token rotated.", "ok");
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-create-backup").addEventListener("click", async () => {
    try {
      const res = await api.post("/api/backups", {});
      toast(`Backup created: ${res.backup.filename}`, "ok");
      renderSettingsView(state, hooks);
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelectorAll(".btn-restore-backup").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Restore Backup",
        message: `Restore database from "${btn.dataset.file}"? Current records will be replaced with the snapshot.`,
        confirmLabel: "Restore",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.post("/api/backups/restore", { filename: btn.dataset.file });
        await hooks.refreshAll();
        toast(`Restored ${res.pilgrim_count} pilgrim(s) from ${res.restored_from}.`, "ok");
      } catch (err) { toast(err.message, "error"); }
    });
  });

  container.querySelector("#btn-export-safe").addEventListener("click", async () => {
    try {
      const res = await api.post("/api/data/export", { include_sensitive: false });
      downloadJson("ttdbot-ai-export-safe.json", res);
      toast("Exported non-sensitive JSON.", "ok");
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#btn-export-enc").addEventListener("click", async () => {
    const pass = window.prompt("Enter a passphrase (min 6 characters) to encrypt the full backup including ID numbers:");
    if (!pass) return;
    try {
      const res = await api.post("/api/data/export", { include_sensitive: true, passphrase: pass });
      downloadJson("ttdbot-ai-export-encrypted.json", res);
      toast("Exported AES-256-GCM encrypted backup.", "ok");
    } catch (err) { toast(err.message, "error"); }
  });

  container.querySelector("#input-import-file").addEventListener("change", async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    try {
      const text = await file.text();
      const envelope = JSON.parse(text);
      let passphrase = "";
      if (envelope.encrypted) {
        passphrase = window.prompt("This import file is encrypted. Enter its passphrase:") || "";
        if (!passphrase) return;
      }
      const res = await api.post("/api/data/import", { envelope, passphrase, skip_duplicates: true });
      await hooks.refreshAll();
      toast(`Import complete: ${res.imported} added, ${res.skipped} skipped.`, "ok");
    } catch (err) {
      toast(`Import failed: ${err.message}`, "error");
    } finally {
      e.target.value = "";
    }
  });
}
