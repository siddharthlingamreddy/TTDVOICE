// Pilgrim Management & Clipboard Dashboard.
// Displays the currently selected pilgrim immediately with fast Previous/Next,
// Copy buttons, masked sensitive fields with explicit confirmation, groups, search, and sort.

import { api } from "./api.js";
import { browserClipboardWrite, confirmDialog, escapeHtml, formatDateDisplay, openModal, toast } from "./utils.js";

const SENSITIVE_LABELS = {
  id_number: "ID Number",
  phone: "Phone Number",
  email: "Email Address",
};

export function navigatePilgrim(delta, state, hooks) {
  if (!state.pilgrims.length) return;
  const idx = state.pilgrims.findIndex((p) => p.id === state.selectedPilgrimId);
  const current = idx >= 0 ? idx : 0;
  const next = (current + delta + state.pilgrims.length) % state.pilgrims.length;
  state.selectedPilgrimId = state.pilgrims[next].id;
  hooks.updatePositionIndicator();
  if (state.activeTab === "pilgrims") renderPilgrimsView(state, hooks);
}

export function selectPilgrimByIndex(oneBased, state, hooks) {
  if (!state.pilgrims.length) return false;
  if (oneBased < 1 || oneBased > state.pilgrims.length) {
    toast(`Only ${state.pilgrims.length} pilgrim(s) in current list.`, "warn");
    return false;
  }
  state.selectedPilgrimId = state.pilgrims[oneBased - 1].id;
  hooks.updatePositionIndicator();
  if (state.activeTab === "pilgrims") renderPilgrimsView(state, hooks);
  return true;
}

export async function copyPilgrimField(pilgrim, field, state, hooks, confirmSensitiveOverride = false) {
  if (!pilgrim) {
    toast("No pilgrim selected.", "warn");
    return false;
  }
  const isSensitive = Boolean(SENSITIVE_LABELS[field]);
  let confirmed = confirmSensitiveOverride;
  if (isSensitive && !confirmed) {
    confirmed = await confirmDialog({
      title: `Copy Sensitive Field (${SENSITIVE_LABELS[field]})`,
      message: `You are about to copy the ${SENSITIVE_LABELS[field]} for "${pilgrim.full_name}" to the clipboard. Make sure you are pasting it only into the official TTD booking portal.`,
      confirmLabel: "Yes, Copy Securely",
      danger: true,
    });
    if (!confirmed) return false;
  }

  try {
    const res = await api.post("/api/clipboard/copy-field", {
      pilgrim_id: pilgrim.id,
      field,
      confirm_sensitive: isSensitive ? confirmed : false,
    });
    const label = res.label || field;
    const extra = res.is_sensitive && res.clipboard && res.clipboard.auto_clear_sec > 0
      ? ` (auto-clears in ${res.clipboard.auto_clear_sec}s)`
      : "";
    toast(`Copied ${label} for ${res.pilgrim_name}${extra}.`, "ok");
    return true;
  } catch (err) {
    // Try browser clipboard fallback ONLY for non-sensitive fields if backend clipboard fails
    if (!isSensitive && pilgrim[field] !== undefined && pilgrim[field] !== "") {
      try {
        await browserClipboardWrite(String(pilgrim[field]));
        toast(`Copied ${field.replace("_", " ")} via browser clipboard for ${pilgrim.full_name}.`, "ok");
        return true;
      } catch {
        // fall through to real error
      }
    }
    const recovery = err.data && err.data.recovery ? ` ${err.data.recovery}` : "";
    toast(`Clipboard failed: ${err.message}${recovery}`, "error", 6000);
    return false;
  }
}

export async function copyAllDetails(pilgrim, state, hooks) {
  if (!pilgrim) {
    toast("No pilgrim selected.", "warn");
    return false;
  }
  try {
    const res = await api.post("/api/clipboard/copy-all", { pilgrim_id: pilgrim.id });
    toast(`Copied all non-sensitive details for ${res.pilgrim_name}. (Sensitive ID excluded.)`, "ok");
    return true;
  } catch (err) {
    const recovery = err.data && err.data.recovery ? ` ${err.data.recovery}` : "";
    toast(`Copy All failed: ${err.message}${recovery}`, "error", 6000);
    return false;
  }
}

async function revealSensitiveModal(pilgrim, field) {
  const label = SENSITIVE_LABELS[field] || field;
  const ok = await confirmDialog({
    title: `Reveal ${label}`,
    message: `Show the unmasked ${label} for "${pilgrim.full_name}" on screen? It will never be logged.`,
    confirmLabel: "Reveal",
    danger: true,
  });
  if (!ok) return;
  try {
    const res = await api.post(`/api/pilgrims/${pilgrim.id}/reveal`, {
      field,
      confirm_sensitive: true,
    });
    const wrap = document.createElement("div");
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent = `${label} for ${pilgrim.full_name}:`;
    const box = document.createElement("input");
    box.className = "input";
    box.style.fontFamily = "var(--font-mono)";
    box.style.fontSize = "16px";
    box.value = res.value || "(empty)";
    box.readOnly = true;
    wrap.appendChild(note);
    wrap.appendChild(box);
    openModal({
      title: label,
      bodyEl: wrap,
      buttons: [
        { label: "Close", className: "btn btn-primary" },
      ],
    });
    setTimeout(() => box.select(), 40);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function previewCopyAllModal(pilgrim) {
  try {
    const res = await api.get(`/api/clipboard/preview/${pilgrim.id}`);
    const wrap = document.createElement("div");
    const info = document.createElement("p");
    info.className = "muted";
    info.textContent = `Formatted non-sensitive output for ${res.pilgrim_name} (ID numbers, phone & email strictly excluded):`;
    const pre = document.createElement("pre");
    pre.style.cssText = "background:var(--bg-input);border:1px solid var(--border);border-radius:8px;padding:12px;overflow:auto;font-family:var(--font-mono);font-size:13px;margin:0;";
    pre.textContent = res.text || "(empty)";
    wrap.appendChild(info);
    wrap.appendChild(pre);
    openModal({
      title: "Copy All Preview",
      bodyEl: wrap,
      buttons: [{ label: "Close", className: "btn btn-primary" }],
    });
  } catch (err) {
    toast(err.message, "error");
  }
}

function openPilgrimFormModal(existing, state, hooks) {
  const isEdit = Boolean(existing);
  const genders = (state.meta && state.meta.genders) || ["Male", "Female", "Other"];
  const idTypes = (state.meta && state.meta.id_types) || ["Aadhaar Card", "Passport", "Voter ID", "PAN Card", "Driving Licence"];

  const form = document.createElement("form");
  form.className = "form-grid";
  form.innerHTML = `
    <div class="form-full">
      <label class="field-label" for="pf-name">Full Name (exact match to Photo ID) *</label>
      <input id="pf-name" class="input" required maxlength="120" value="${escapeHtml(existing ? existing.full_name : "")}" placeholder="e.g. Rama Rao Naidu" />
    </div>
    <div>
      <label class="field-label" for="pf-age">Age *</label>
      <input id="pf-age" class="input" type="number" min="0" max="120" required value="${existing ? existing.age : ""}" />
      <p id="pf-age-warn" class="form-warn hidden"></p>
    </div>
    <div>
      <label class="field-label" for="pf-gender">Gender *</label>
      <select id="pf-gender" class="select" required>
        ${genders.map((g) => `<option value="${escapeHtml(g)}" ${existing && existing.gender === g ? "selected" : ""}>${escapeHtml(g)}</option>`).join("")}
      </select>
    </div>
    <div>
      <label class="field-label" for="pf-id-type">Identity Document Type *</label>
      <select id="pf-id-type" class="select" required>
        ${idTypes.map((t) => `<option value="${escapeHtml(t)}" ${existing && existing.id_type === t ? "selected" : ""}>${escapeHtml(t)}</option>`).join("")}
      </select>
    </div>
    <div>
      <label class="field-label" for="pf-id-num">ID Document Number (encrypted at rest)</label>
      <input id="pf-id-num" class="input" type="password" autocomplete="off" placeholder="${isEdit && existing.has_id_number ? `Stored (${existing.id_number_masked}) — leave blank to keep` : "Optional"}" />
    </div>
    <div>
      <label class="field-label" for="pf-group">Family Group</label>
      <select id="pf-group" class="select">
        <option value="">Ungrouped</option>
        ${state.groups.map((g) => `<option value="${g.id}" ${existing && existing.family_group_id === g.id ? "selected" : ""}>${escapeHtml(g.name)}</option>`).join("")}
      </select>
    </div>
    <div>
      <label class="field-label" for="pf-gothram">Gothram (optional)</label>
      <input id="pf-gothram" class="input" maxlength="80" value="${escapeHtml(existing ? existing.gothram || "" : "")}" />
    </div>
    <div>
      <label class="field-label" for="pf-phone">Phone (encrypted, optional)</label>
      <input id="pf-phone" class="input" type="password" autocomplete="off" placeholder="${isEdit && existing.has_phone ? `Stored (${existing.phone_masked}) — leave blank to keep` : "Optional"}" />
    </div>
    <div>
      <label class="field-label" for="pf-email">Email (encrypted, optional)</label>
      <input id="pf-email" class="input" type="password" autocomplete="off" placeholder="${isEdit && existing.has_email ? `Stored (${existing.email_masked}) — leave blank to keep` : "Optional"}" />
    </div>
    <div class="form-full">
      <label class="field-label" for="pf-notes">Notes (non-sensitive, optional)</label>
      <input id="pf-notes" class="input" maxlength="300" value="${escapeHtml(existing ? existing.notes || "" : "")}" placeholder="e.g. Senior citizen, Wheelchair needed" />
    </div>
    <p id="pf-error" class="form-error form-full hidden"></p>
  `;

  const ageInput = form.querySelector("#pf-age");
  const ageWarn = form.querySelector("#pf-age-warn");
  const updateAgeHint = () => {
    const val = parseInt(ageInput.value, 10);
    if (!Number.isNaN(val) && val < 12) {
      ageWarn.textContent = "Note: Children under 12 do not need a separate ₹300 darshan ticket.";
      ageWarn.classList.remove("hidden");
    } else {
      ageWarn.classList.add("hidden");
    }
  };
  ageInput.addEventListener("input", updateAgeHint);
  updateAgeHint();

  const submitPilgrim = async (force, close) => {
    const errEl = form.querySelector("#pf-error");
    errEl.classList.add("hidden");
    const payload = {
      full_name: form.querySelector("#pf-name").value.trim(),
      age: parseInt(form.querySelector("#pf-age").value, 10),
      gender: form.querySelector("#pf-gender").value,
      id_type: form.querySelector("#pf-id-type").value,
      gothram: form.querySelector("#pf-gothram").value.trim(),
      notes: form.querySelector("#pf-notes").value.trim(),
      family_group_id: form.querySelector("#pf-group").value ? parseInt(form.querySelector("#pf-group").value, 10) : null,
      force,
    };
    const idNum = form.querySelector("#pf-id-num").value.trim();
    const phone = form.querySelector("#pf-phone").value.trim();
    const email = form.querySelector("#pf-email").value.trim();
    if (!isEdit || idNum !== "") payload.id_number = idNum;
    if (!isEdit || phone !== "") payload.phone = phone;
    if (!isEdit || email !== "") payload.email = email;

    try {
      const res = isEdit
        ? await api.put(`/api/pilgrims/${existing.id}`, payload)
        : await api.post("/api/pilgrims", payload);
      state.selectedPilgrimId = res.pilgrim.id;
      await Promise.all([hooks.refreshGroups(), hooks.refreshPilgrims()]);
      renderPilgrimsView(state, hooks);
      toast(isEdit ? "Pilgrim updated." : "Pilgrim added.", "ok");
      if (res.warnings && res.warnings.length) {
        res.warnings.forEach((w) => toast(w, "warn", 5500));
      }
      close();
    } catch (err) {
      if (err.status === 409 && err.data && err.data.duplicate && !force) {
        const allowDup = await confirmDialog({
          title: "Possible Duplicate Pilgrim",
          message: `${err.message} Do you still want to save this record?`,
          confirmLabel: "Save Anyway",
        });
        if (allowDup) {
          await submitPilgrim(true, close);
        }
        return false;
      }
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
      return false;
    }
    return true;
  };

  openModal({
    title: isEdit ? `Edit Pilgrim — ${existing.full_name}` : "Add Pilgrim",
    bodyEl: form,
    buttons: [
      { label: "Cancel", className: "btn btn-ghost" },
      {
        label: isEdit ? "Save Changes" : "Add Pilgrim",
        className: "btn btn-primary",
        autoClose: false,
        onClick: (close) => submitPilgrim(false, close),
      },
    ],
  });
}

function openGroupManagerModal(state, hooks) {
  const wrap = document.createElement("div");

  const renderInner = () => {
    wrap.innerHTML = `
      <form id="gm-create-form" style="display:flex; gap:8px; margin-bottom:14px;">
        <input id="gm-name" class="input" placeholder="New family group name" required maxlength="80" />
        <button type="submit" class="btn btn-primary btn-sm">Add</button>
      </form>
      <div class="kv-list" id="gm-list">
        ${state.groups.length === 0
          ? `<p class="muted" style="margin:0;">No family groups created yet.</p>`
          : state.groups.map((g) => `
              <div class="copy-tile">
                <div class="copy-tile-info">
                  <div class="copy-tile-value">${escapeHtml(g.name)}</div>
                  <div class="soft" style="font-size:12px;">${g.member_count || 0} pilgrim(s)</div>
                </div>
                <div class="copy-tile-actions">
                  <button type="button" class="btn btn-ghost btn-sm gm-rename" data-id="${g.id}" data-name="${escapeHtml(g.name)}">Rename</button>
                  <button type="button" class="btn btn-danger btn-sm gm-del" data-id="${g.id}" data-name="${escapeHtml(g.name)}">Delete</button>
                </div>
              </div>
            `).join("")}
      </div>
    `;

    wrap.querySelector("#gm-create-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = wrap.querySelector("#gm-name").value.trim();
      if (!name) return;
      try {
        await api.post("/api/groups", { name });
        await hooks.refreshGroups();
        renderInner();
        renderPilgrimsView(state, hooks);
        toast(`Created family group "${name}".`, "ok");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    wrap.querySelectorAll(".gm-rename").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const nextName = window.prompt("Rename family group:", btn.dataset.name);
        if (!nextName || !nextName.trim()) return;
        try {
          await api.put(`/api/groups/${btn.dataset.id}`, { name: nextName.trim() });
          await Promise.all([hooks.refreshGroups(), hooks.refreshPilgrims()]);
          renderInner();
          renderPilgrimsView(state, hooks);
          toast("Group renamed.", "ok");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    wrap.querySelectorAll(".gm-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const ok = await confirmDialog({
          title: "Delete Family Group",
          message: `Delete "${btn.dataset.name}"? Pilgrims in this group will NOT be deleted — they will become Ungrouped.`,
          confirmLabel: "Delete Group",
          danger: true,
        });
        if (!ok) return;
        try {
          await api.del(`/api/groups/${btn.dataset.id}`);
          if (state.filterGroupId === parseInt(btn.dataset.id, 10)) state.filterGroupId = null;
          await Promise.all([hooks.refreshGroups(), hooks.refreshPilgrims()]);
          renderInner();
          renderPilgrimsView(state, hooks);
          toast("Family group deleted.", "ok");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  };

  renderInner();
  openModal({
    title: "Manage Family Groups",
    bodyEl: wrap,
    buttons: [{ label: "Done", className: "btn btn-primary" }],
  });
}

export function renderPilgrimsView(state, hooks) {
  const container = document.getElementById("view-pilgrims");
  const active = hooks.getSelectedPilgrim();
  const activeIdx = active ? state.pilgrims.findIndex((p) => p.id === active.id) + 1 : 0;
  const prefs = state.preferences || {};

  const activeHtml = active
    ? `
      <div class="card active-pilgrim-card">
        <div class="active-hero">
          <div>
            <h2 class="active-name">${escapeHtml(active.full_name)}</h2>
            <div class="active-meta">
              <span class="badge badge-accent">Pilgrim ${activeIdx} of ${state.pilgrims.length}</span>
              ${active.family_group_name ? `<span class="badge">${escapeHtml(active.family_group_name)}</span>` : ""}
              ${active.age < 12 ? `<span class="badge badge-warn">Child (&lt;12 yrs)</span>` : ""}
              ${active.age >= 65 ? `<span class="badge badge-ok">Senior</span>` : ""}
            </div>
          </div>
          <div style="display:flex; gap:6px;">
            <button id="btn-edit-active" class="btn btn-secondary btn-sm">Edit</button>
            <button id="btn-delete-active" class="btn btn-danger btn-sm">Delete</button>
          </div>
        </div>

        <div class="nav-controls">
          <button id="btn-prev-pilgrim" class="btn btn-secondary" ${state.pilgrims.length < 2 ? "disabled" : ""}>← Previous</button>
          <button id="btn-next-pilgrim" class="btn btn-secondary" ${state.pilgrims.length < 2 ? "disabled" : ""}>Next →</button>
          <select id="select-jump-pilgrim" class="select jump-select" aria-label="Jump to pilgrim">
            ${state.pilgrims.map((p, i) => `<option value="${p.id}" ${p.id === active.id ? "selected" : ""}>${i + 1}. ${escapeHtml(p.full_name)}</option>`).join("")}
          </select>
        </div>

        <div class="copy-grid">
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">Full Name</div>
              <div class="copy-tile-value">${escapeHtml(active.full_name)}</div>
            </div>
            <button class="btn btn-primary btn-sm copy-field-btn" data-field="full_name">Copy</button>
          </div>
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">Age</div>
              <div class="copy-tile-value">${escapeHtml(active.age)}</div>
            </div>
            <button class="btn btn-primary btn-sm copy-field-btn" data-field="age">Copy</button>
          </div>
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">Gender</div>
              <div class="copy-tile-value">${escapeHtml(active.gender)}</div>
            </div>
            <button class="btn btn-primary btn-sm copy-field-btn" data-field="gender">Copy</button>
          </div>
          <div class="copy-tile">
            <div class="copy-tile-info">
              <div class="copy-tile-label">ID Document Type</div>
              <div class="copy-tile-value">${escapeHtml(active.id_type)}</div>
            </div>
            <button class="btn btn-primary btn-sm copy-field-btn" data-field="id_type">Copy</button>
          </div>
          ${active.gothram ? `
            <div class="copy-tile">
              <div class="copy-tile-info">
                <div class="copy-tile-label">Gothram</div>
                <div class="copy-tile-value">${escapeHtml(active.gothram)}</div>
              </div>
              <button class="btn btn-secondary btn-sm copy-field-btn" data-field="gothram">Copy</button>
            </div>
          ` : ""}
          ${active.notes ? `
            <div class="copy-tile">
              <div class="copy-tile-info">
                <div class="copy-tile-label">Notes</div>
                <div class="copy-tile-value">${escapeHtml(active.notes)}</div>
              </div>
              <button class="btn btn-secondary btn-sm copy-field-btn" data-field="notes">Copy</button>
            </div>
          ` : ""}

          <!-- Sensitive fields (always masked, explicit confirmation required) -->
          <div class="copy-tile sensitive">
            <div class="copy-tile-info">
              <div class="copy-tile-label">ID Number (Protected)</div>
              <div class="copy-tile-value">${active.has_id_number ? escapeHtml(active.id_number_masked) : `<span class="soft">Not stored</span>`}</div>
            </div>
            <div class="copy-tile-actions">
              <button class="btn btn-ghost btn-sm reveal-btn" data-field="id_number" ${active.has_id_number ? "" : "disabled"}>Show</button>
              <button class="btn btn-danger btn-sm copy-field-btn" data-field="id_number" ${active.has_id_number ? "" : "disabled"}>Copy</button>
            </div>
          </div>

          ${active.has_phone ? `
            <div class="copy-tile sensitive">
              <div class="copy-tile-info">
                <div class="copy-tile-label">Phone (Protected)</div>
                <div class="copy-tile-value">${escapeHtml(active.phone_masked)}</div>
              </div>
              <div class="copy-tile-actions">
                <button class="btn btn-ghost btn-sm reveal-btn" data-field="phone">Show</button>
                <button class="btn btn-danger btn-sm copy-field-btn" data-field="phone">Copy</button>
              </div>
            </div>
          ` : ""}

          ${active.has_email ? `
            <div class="copy-tile sensitive">
              <div class="copy-tile-info">
                <div class="copy-tile-label">Email (Protected)</div>
                <div class="copy-tile-value">${escapeHtml(active.email_masked)}</div>
              </div>
              <div class="copy-tile-actions">
                <button class="btn btn-ghost btn-sm reveal-btn" data-field="email">Show</button>
                <button class="btn btn-danger btn-sm copy-field-btn" data-field="email">Copy</button>
              </div>
            </div>
          ` : ""}
        </div>

        <div class="copy-all-bar">
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <button id="btn-copy-all" class="btn btn-ok">Copy All (Non-Sensitive)</button>
            <button id="btn-preview-copy-all" class="btn btn-ghost btn-sm">Preview Format</button>
          </div>
          <span class="soft" style="font-size:12px;">Sensitive ID numbers are never included in Copy All.</span>
        </div>

        <form id="mini-voice-form" class="mini-voice-bar">
          <input id="mini-voice-input" class="input" placeholder="Quick command: e.g. 'Next pilgrim', 'Copy name', 'Copy ID type'" autocomplete="off" />
          <button type="submit" class="btn btn-secondary btn-sm">Run</button>
        </form>

        <div class="pref-strip">
          <span><strong>Preferred Date:</strong> ${escapeHtml(formatDateDisplay(prefs.primary_date))}</span>
          <span><strong>Slot:</strong> ${escapeHtml(prefs.preferred_slot || "Not set")}</span>
          ${prefs.backup_slot ? `<span><strong>Backup:</strong> ${escapeHtml(prefs.backup_slot)}</span>` : ""}
        </div>
      </div>
    `
    : `
      <div class="card">
        <h2 style="margin:0 0 8px;">${api.connected ? "No pilgrims yet" : "Desktop service disconnected"}</h2>
        <p class="muted" style="margin:0 0 14px;">
          ${api.connected
            ? "Add your first pilgrim to start quick navigation, voice commands, and one-click copying."
            : "Connect to your local TTDBOT-AI service to view and manage your encrypted SQLite pilgrim database."}
        </p>
        ${api.connected
          ? `<button id="btn-empty-add" class="btn btn-primary">+ Add First Pilgrim</button>`
          : `<button id="btn-empty-pair" class="btn btn-primary">Pair with Desktop Service</button>`}
      </div>
    `;

  const listHtml = `
    <div class="card">
      <div class="card-header">
        <h2 class="card-title">Pilgrims (${state.pilgrims.length})</h2>
        <div style="display:flex; gap:6px;">
          <button id="btn-manage-groups" class="btn btn-ghost btn-sm" ${api.connected ? "" : "disabled"}>Groups</button>
          <button id="btn-add-pilgrim" class="btn btn-primary btn-sm" ${api.connected ? "" : "disabled"}>+ Add</button>
        </div>
      </div>

      <div class="toolbar">
        <input id="pilgrim-search" class="input search-input" type="search" placeholder="Search by name, group, ID type…" value="${escapeHtml(state.searchQuery)}" />
        <select id="pilgrim-sort" class="select" style="width:auto;" aria-label="Sort pilgrims">
          <option value="order:asc" ${state.sortBy === "order" ? "selected" : ""}>Custom Order</option>
          <option value="name:asc" ${state.sortBy === "name" && state.sortDir === "asc" ? "selected" : ""}>Name A–Z</option>
          <option value="name:desc" ${state.sortBy === "name" && state.sortDir === "desc" ? "selected" : ""}>Name Z–A</option>
          <option value="age:asc" ${state.sortBy === "age" && state.sortDir === "asc" ? "selected" : ""}>Age ↑</option>
          <option value="age:desc" ${state.sortBy === "age" && state.sortDir === "desc" ? "selected" : ""}>Age ↓</option>
          <option value="group:asc" ${state.sortBy === "group" ? "selected" : ""}>Family Group</option>
        </select>
      </div>

      <div class="group-pills">
        <button type="button" class="group-pill ${state.filterGroupId === null ? "active" : ""}" data-group="">All</button>
        ${state.groups.map((g) => `<button type="button" class="group-pill ${state.filterGroupId === g.id ? "active" : ""}" data-group="${g.id}">${escapeHtml(g.name)} (${g.member_count || 0})</button>`).join("")}
        <button type="button" class="group-pill ${state.filterGroupId === 0 ? "active" : ""}" data-group="0">Ungrouped</button>
      </div>

      <div class="pilgrim-list" role="listbox" aria-label="Pilgrim records">
        ${state.pilgrims.length === 0
          ? `<p class="muted" style="margin:12px 0; text-align:center;">No matching pilgrims.</p>`
          : state.pilgrims.map((p, i) => `
              <div class="pilgrim-row ${active && p.id === active.id ? "selected" : ""}" data-id="${p.id}" role="option" aria-selected="${active && p.id === active.id ? "true" : "false"}" tabindex="0">
                <span class="pilgrim-row-idx">${i + 1}</span>
                <div class="pilgrim-row-main">
                  <div class="pilgrim-row-name">${escapeHtml(p.full_name)}</div>
                  <div class="pilgrim-row-sub">${escapeHtml(p.age)} · ${escapeHtml(p.gender)} · ${escapeHtml(p.id_type)}${p.family_group_name ? ` · ${escapeHtml(p.family_group_name)}` : ""}</div>
                </div>
              </div>
            `).join("")}
      </div>
    </div>
  `;

  container.innerHTML = `<div class="pilgrims-grid">${activeHtml}${listHtml}</div>`;

  // Bind events
  const emptyAdd = container.querySelector("#btn-empty-add");
  if (emptyAdd) emptyAdd.addEventListener("click", () => openPilgrimFormModal(null, state, hooks));
  const emptyPair = container.querySelector("#btn-empty-pair");
  if (emptyPair) emptyPair.addEventListener("click", () => hooks.openPairModal());

  const addBtn = container.querySelector("#btn-add-pilgrim");
  if (addBtn) addBtn.addEventListener("click", () => openPilgrimFormModal(null, state, hooks));

  const grpBtn = container.querySelector("#btn-manage-groups");
  if (grpBtn) grpBtn.addEventListener("click", () => openGroupManagerModal(state, hooks));

  if (active) {
    container.querySelector("#btn-edit-active").addEventListener("click", () => openPilgrimFormModal(active, state, hooks));
    container.querySelector("#btn-delete-active").addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Delete Pilgrim",
        message: `Permanently delete "${active.full_name}"? Sensitive encrypted fields will be overwritten and removed.`,
        confirmLabel: "Delete Pilgrim",
        danger: true,
      });
      if (!ok) return;
      try {
        await api.del(`/api/pilgrims/${active.id}`);
        await Promise.all([hooks.refreshGroups(), hooks.refreshPilgrims()]);
        renderPilgrimsView(state, hooks);
        toast("Pilgrim securely deleted.", "ok");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    container.querySelector("#btn-prev-pilgrim").addEventListener("click", () => navigatePilgrim(-1, state, hooks));
    container.querySelector("#btn-next-pilgrim").addEventListener("click", () => navigatePilgrim(1, state, hooks));
    container.querySelector("#select-jump-pilgrim").addEventListener("change", (e) => {
      state.selectedPilgrimId = parseInt(e.target.value, 10);
      hooks.updatePositionIndicator();
      renderPilgrimsView(state, hooks);
    });

    container.querySelectorAll(".copy-field-btn").forEach((btn) => {
      btn.addEventListener("click", () => copyPilgrimField(active, btn.dataset.field, state, hooks));
    });
    container.querySelectorAll(".reveal-btn").forEach((btn) => {
      btn.addEventListener("click", () => revealSensitiveModal(active, btn.dataset.field));
    });

    container.querySelector("#btn-copy-all").addEventListener("click", () => copyAllDetails(active, state, hooks));
    container.querySelector("#btn-preview-copy-all").addEventListener("click", () => previewCopyAllModal(active));

    container.querySelector("#mini-voice-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = container.querySelector("#mini-voice-input");
      const text = input.value.trim();
      if (!text) return;
      input.value = "";
      await hooks.runCommand(text);
    });
  }

  let searchTimer = null;
  const searchEl = container.querySelector("#pilgrim-search");
  searchEl.addEventListener("input", () => {
    state.searchQuery = searchEl.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      if (!api.connected) return;
      await hooks.refreshPilgrims();
      renderPilgrimsView(state, hooks);
      const nextSearch = container.querySelector("#pilgrim-search");
      if (nextSearch) {
        nextSearch.focus();
        nextSearch.setSelectionRange(nextSearch.value.length, nextSearch.value.length);
      }
    }, 140);
  });

  container.querySelector("#pilgrim-sort").addEventListener("change", async (e) => {
    const [sb, sd] = e.target.value.split(":");
    state.sortBy = sb;
    state.sortDir = sd;
    if (!api.connected) return;
    await hooks.refreshPilgrims();
    renderPilgrimsView(state, hooks);
  });

  container.querySelectorAll(".group-pill").forEach((pill) => {
    pill.addEventListener("click", async () => {
      const val = pill.dataset.group;
      state.filterGroupId = val === "" ? null : parseInt(val, 10);
      if (!api.connected) return;
      await hooks.refreshPilgrims();
      renderPilgrimsView(state, hooks);
    });
  });

  container.querySelectorAll(".pilgrim-row").forEach((row) => {
    const select = () => {
      state.selectedPilgrimId = parseInt(row.dataset.id, 10);
      hooks.updatePositionIndicator();
      renderPilgrimsView(state, hooks);
    };
    row.addEventListener("click", select);
    row.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        select();
      }
    });
  });
}
