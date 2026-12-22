// Safe DOM, modal, toast, and formatting utilities (strict CSP, zero inline JS).

export function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function $(selector, root = document) {
  return root.querySelector(selector);
}

export function $all(selector, root = document) {
  return Array.from(root.querySelectorAll(selector));
}

export function toast(message, kind = "info", durationMs = 3600) {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  const msgSpan = document.createElement("span");
  msgSpan.textContent = message;
  const closeBtn = document.createElement("button");
  closeBtn.className = "btn-icon";
  closeBtn.setAttribute("aria-label", "Dismiss");
  closeBtn.textContent = "×";
  closeBtn.addEventListener("click", () => el.remove());
  el.appendChild(msgSpan);
  el.appendChild(closeBtn);
  container.appendChild(el);
  if (durationMs > 0) {
    setTimeout(() => el.remove(), durationMs);
  }
}

export function openModal({ title, bodyEl, buttons = [], onClose = null }) {
  const root = document.getElementById("modal-root");
  const titleEl = document.getElementById("modal-title");
  const body = document.getElementById("modal-body");
  const footer = document.getElementById("modal-footer");
  const closeBtn = document.getElementById("modal-close");

  titleEl.textContent = title;
  body.innerHTML = "";
  if (bodyEl) body.appendChild(bodyEl);
  footer.innerHTML = "";

  const close = () => {
    root.classList.add("hidden");
    closeBtn.onclick = null;
    root.onclick = null;
    if (onClose) onClose();
  };

  for (const cfg of buttons) {
    const b = document.createElement("button");
    b.className = cfg.className || "btn btn-secondary";
    b.textContent = cfg.label;
    b.type = "button";
    b.addEventListener("click", async () => {
      if (cfg.onClick) {
        const res = await cfg.onClick(close);
        if (res === false) return;
      }
      if (cfg.autoClose !== false) close();
    });
    footer.appendChild(b);
  }

  closeBtn.onclick = close;
  root.onclick = (e) => {
    if (e.target === root) close();
  };
  root.classList.remove("hidden");
  return close;
}

export function confirmDialog({ title, message, confirmLabel = "Confirm", danger = false }) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (val) => {
      if (!settled) {
        settled = true;
        resolve(val);
      }
    };
    const p = document.createElement("p");
    p.style.margin = "0";
    p.textContent = message;
    openModal({
      title,
      bodyEl: p,
      buttons: [
        { label: "Cancel", className: "btn btn-ghost", onClick: () => finish(false) },
        { label: confirmLabel, className: danger ? "btn btn-danger" : "btn btn-primary", onClick: () => finish(true) },
      ],
      onClose: () => finish(false),
    });
  });
}

export function downloadJson(filename, obj) {
  const blob = new Blob([JSON.stringify(obj, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function formatBytes(bytes) {
  if (!bytes || bytes < 1024) return `${bytes || 0} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatDateDisplay(iso) {
  if (!iso) return "Not set";
  try {
    const dt = new Date(`${iso}T00:00:00`);
    return dt.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
  } catch {
    return iso;
  }
}

export async function browserClipboardWrite(text) {
  if (!navigator.clipboard || !navigator.clipboard.writeText) {
    throw new Error("Browser clipboard API is unavailable on this page.");
  }
  await navigator.clipboard.writeText(text);
  return true;
}

export function normalizeShortcutEvent(e) {
  const parts = [];
  if (e.ctrlKey) parts.push("Ctrl");
  if (e.altKey) parts.push("Alt");
  if (e.shiftKey) parts.push("Shift");
  if (e.metaKey) parts.push("Meta");
  const key = e.key.length === 1 ? e.key.toUpperCase() : e.key;
  if (!["Control", "Alt", "Shift", "Meta"].includes(key)) {
    parts.push(key);
  }
  return parts.join("+");
}

export function scrubForDisplay(text) {
  if (!text) return "";
  return String(text)
    .replace(/\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b/g, "[REDACTED-ID]")
    .replace(/\b[A-Za-z]{5}\d{4}[A-Za-z]\b/g, "[REDACTED-ID]")
    .replace(/[\w.+-]+@[\w-]+\.[\w.-]+/g, "[REDACTED-EMAIL]");
}
