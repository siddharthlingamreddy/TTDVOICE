// Dates & Darshan Slots preference manager (never represents preferences as live availability).

import { api } from "./api.js";
import { escapeHtml, formatDateDisplay, toast } from "./utils.js";

export function renderDatesView(state, hooks) {
  const container = document.getElementById("view-dates");
  const prefs = state.preferences || {};
  const slots = (state.meta && state.meta.common_slots) || [
    "03:00 AM - 04:00 AM",
    "06:00 AM - 07:00 AM",
    "08:00 AM - 09:00 AM",
    "10:00 AM - 11:00 AM",
    "12:00 PM - 01:00 PM",
    "02:00 PM - 03:00 PM",
    "04:00 PM - 05:00 PM",
    "06:00 PM - 07:00 PM",
    "08:00 PM - 09:00 PM",
    "09:00 PM - 10:00 PM",
  ];

  container.innerHTML = `
    <div class="alert-banner alert-info" style="margin: 0 0 16px;">
      <div>
        <strong>Personal preferences only.</strong>
        These dates and slots are saved locally for quick reference during booking preparation. They are <em>not</em> live TTD availability and do <em>not</em> represent confirmed reservations.
      </div>
    </div>

    <div class="pilgrims-grid">
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Edit Preferred Dates &amp; Slots</h2>
        </div>
        <form id="dates-form" class="form-grid">
          <div>
            <label class="field-label" for="pref-primary-date">Primary Preferred Date</label>
            <input id="pref-primary-date" class="input" type="date" value="${escapeHtml(prefs.primary_date || "")}" />
          </div>
          <div>
            <label class="field-label" for="pref-secondary-date">Secondary Preferred Date</label>
            <input id="pref-secondary-date" class="input" type="date" value="${escapeHtml(prefs.secondary_date || "")}" />
          </div>
          <div>
            <label class="field-label" for="pref-third-date">Third Preferred Date</label>
            <input id="pref-third-date" class="input" type="date" value="${escapeHtml(prefs.third_date || "")}" />
          </div>
          <div>
            <label class="field-label" for="pref-preferred-slot">Preferred Darshan Slot</label>
            <input id="pref-preferred-slot" class="input" type="text" placeholder="e.g. 08:00 AM - 09:00 AM" value="${escapeHtml(prefs.preferred_slot || "")}" />
          </div>
          <div class="form-full">
            <label class="field-label">Quick-pick Preferred Slot</label>
            <div class="slot-grid" id="primary-slot-chips">
              ${slots.map((s) => `<button type="button" class="slot-chip ${prefs.preferred_slot === s ? "active" : ""}" data-slot="${escapeHtml(s)}">${escapeHtml(s)}</button>`).join("")}
            </div>
          </div>
          <div>
            <label class="field-label" for="pref-backup-slot">Backup Darshan Slot</label>
            <input id="pref-backup-slot" class="input" type="text" placeholder="e.g. 10:00 AM - 11:00 AM" value="${escapeHtml(prefs.backup_slot || "")}" />
          </div>
          <div class="form-full">
            <label class="field-label">Quick-pick Backup Slot</label>
            <div class="slot-grid" id="backup-slot-chips">
              ${slots.map((s) => `<button type="button" class="slot-chip ${prefs.backup_slot === s ? "active" : ""}" data-slot="${escapeHtml(s)}">${escapeHtml(s)}</button>`).join("")}
            </div>
          </div>
          <div class="form-full">
            <label class="field-label" for="pref-notes">Booking Preparation Notes</label>
            <textarea id="pref-notes" class="textarea" placeholder="Optional reminders (e.g., prefer morning slot for seniors)">${escapeHtml(prefs.notes || "")}</textarea>
          </div>
          <div class="form-full" style="display:flex; gap:8px; justify-content:flex-end;">
            <button type="button" id="btn-clear-prefs" class="btn btn-ghost">Clear All</button>
            <button type="submit" class="btn btn-primary" ${api.connected ? "" : "disabled"}>Save Preferences</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Selected Preferences Summary</h2>
          <span class="badge">Not live status</span>
        </div>
        <div class="kv-list" style="gap:12px;">
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">Primary Date</div>
              <div class="copy-tile-value">${escapeHtml(formatDateDisplay(prefs.primary_date))}</div>
            </div>
          </div>
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">Secondary Date</div>
              <div class="copy-tile-value">${escapeHtml(formatDateDisplay(prefs.secondary_date))}</div>
            </div>
          </div>
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">Third Date</div>
              <div class="copy-tile-value">${escapeHtml(formatDateDisplay(prefs.third_date))}</div>
            </div>
          </div>
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">Preferred Time Slot</div>
              <div class="copy-tile-value">${escapeHtml(prefs.preferred_slot || "Not set")}</div>
            </div>
          </div>
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">Backup Time Slot</div>
              <div class="copy-tile-value">${escapeHtml(prefs.backup_slot || "Not set")}</div>
            </div>
          </div>
        </div>
        ${prefs.notes ? `<p class="muted" style="margin:12px 0 0; font-size:13px;"><strong>Notes:</strong> ${escapeHtml(prefs.notes)}</p>` : ""}
        <p class="soft" style="margin:14px 0 0; font-size:12px;">
          Last updated: ${escapeHtml(prefs.updated_at || "Never")}
        </p>
      </div>
    </div>
  `;

  container.querySelectorAll("#primary-slot-chips .slot-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      container.querySelector("#pref-preferred-slot").value = btn.dataset.slot;
      container.querySelectorAll("#primary-slot-chips .slot-chip").forEach((b) => b.classList.toggle("active", b === btn));
    });
  });

  container.querySelectorAll("#backup-slot-chips .slot-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      container.querySelector("#pref-backup-slot").value = btn.dataset.slot;
      container.querySelectorAll("#backup-slot-chips .slot-chip").forEach((b) => b.classList.toggle("active", b === btn));
    });
  });

  container.querySelector("#btn-clear-prefs").addEventListener("click", () => {
    container.querySelector("#pref-primary-date").value = "";
    container.querySelector("#pref-secondary-date").value = "";
    container.querySelector("#pref-third-date").value = "";
    container.querySelector("#pref-preferred-slot").value = "";
    container.querySelector("#pref-backup-slot").value = "";
    container.querySelector("#pref-notes").value = "";
    container.querySelectorAll(".slot-chip").forEach((b) => b.classList.remove("active"));
  });

  container.querySelector("#dates-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      primary_date: container.querySelector("#pref-primary-date").value,
      secondary_date: container.querySelector("#pref-secondary-date").value,
      third_date: container.querySelector("#pref-third-date").value,
      preferred_slot: container.querySelector("#pref-preferred-slot").value,
      backup_slot: container.querySelector("#pref-backup-slot").value,
      notes: container.querySelector("#pref-notes").value,
    };
    try {
      const res = await api.put("/api/preferences", payload);
      state.preferences = res.preferences;
      toast("Date and slot preferences saved locally.", "ok");
      renderDatesView(state, hooks);
      if (hooks.onPreferencesUpdated) hooks.onPreferencesUpdated();
    } catch (err) {
      toast(err.message, "error");
    }
  });
}
