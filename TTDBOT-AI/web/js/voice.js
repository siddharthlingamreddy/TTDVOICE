// Voice Assistant engine (browser Web Speech API + deterministic backend parser + safe TTS).
// Does NOT claim microphone/recognition works until browser confirms permission & events.

import { api } from "./api.js";
import { copyAllDetails, copyPilgrimField, navigatePilgrim, renderPilgrimsView, selectPilgrimByIndex } from "./pilgrims.js";
import { escapeHtml, formatDateDisplay, scrubForDisplay, toast } from "./utils.js";

let recognition = null;
let isListening = false;
let manualStop = false;

const SAMPLE_COMMANDS = [
  "Show the first pilgrim",
  "Next pilgrim",
  "Previous pilgrim",
  "Go to pilgrim 2",
  "Copy name",
  "Copy age",
  "Copy gender",
  "Copy ID type",
  "Copy all details",
  "Show my preferred date",
  "Show my preferred time slot",
  "Stop",
];

function getSpeechRecognitionCtor() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

export function speakConfirmation(text, state) {
  if (!state.settings.voice_confirmations) return;
  if (!("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(scrubForDisplay(text));
    utter.lang = state.settings.voice_language || "en-IN";
    utter.rate = 1.05;
    window.speechSynthesis.speak(utter);
  } catch {
    // Non-fatal: TTS unavailable
  }
}

export function initVoiceController(_state, _hooks) {
  // SpeechRecognition is lazily constructed on user gesture for proper mic permission handling.
}

export function stopListening() {
  manualStop = true;
  if (recognition) {
    try {
      recognition.stop();
    } catch {
      // ignore
    }
  }
  isListening = false;
  if (window.speechSynthesis) {
    try { window.speechSynthesis.cancel(); } catch { /* ignore */ }
  }
}

export function toggleListening(state, hooks) {
  if (isListening) {
    stopListening();
    hooks.onVoiceStateChange(false, "Stopped listening");
    return;
  }
  startListening(state, hooks);
}

export async function startListening(state, hooks) {
  const Ctor = getSpeechRecognitionCtor();
  if (!Ctor) {
    const msg = "Web Speech Recognition is not supported in this browser. Use Chrome/Edge or type commands below.";
    hooks.onVoiceStateChange(false, "Browser speech recognition unavailable");
    toast(msg, "warn", 5500);
    return;
  }

  // Request mic permission cleanly first so permission errors are actionable.
  if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach((t) => t.stop());
    } catch (err) {
      const msg = err && err.name === "NotAllowedError"
        ? "Microphone permission denied. Allow microphone access in browser/Windows Privacy Settings."
        : `Microphone unavailable: ${(err && err.message) || "no audio device detected"}. Use the command box below.`;
      hooks.onVoiceStateChange(false, "Microphone unavailable");
      toast(msg, "error", 6500);
      return;
    }
  }

  manualStop = false;
  recognition = new Ctor();
  recognition.lang = state.settings.voice_language || "en-IN";
  recognition.continuous = state.settings.voice_activation !== "push_to_talk";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  recognition.onstart = () => {
    isListening = true;
    hooks.onVoiceStateChange(true, "Listening… speak a command");
  };

  recognition.onresult = async (event) => {
    for (let i = event.resultIndex; i < event.results.length; i++) {
      const res = event.results[i];
      if (res.isFinal && res[0] && res[0].transcript) {
        const transcript = res[0].transcript.trim();
        await runVoiceCommandText(transcript, state, hooks, false);
      }
    }
  };

  recognition.onerror = (event) => {
    const code = event.error || "unknown";
    if (code === "no-speech") {
      hooks.onVoiceStateChange(isListening, "No speech detected");
      return;
    }
    if (code === "aborted" && manualStop) return;
    const friendly = {
      "not-allowed": "Microphone permission blocked.",
      "audio-capture": "No microphone found or mic is in use.",
      "network": "Browser speech service network error (use typed commands if offline).",
    }[code] || `Speech recognition error: ${code}`;
    isListening = false;
    hooks.onVoiceStateChange(false, friendly);
    toast(friendly, "error", 5500);
  };

  recognition.onend = () => {
    if (!manualStop && state.settings.voice_activation !== "push_to_talk" && isListening) {
      try {
        recognition.start();
        return;
      } catch {
        // fall through
      }
    }
    isListening = false;
    hooks.onVoiceStateChange(false, "Idle");
  };

  try {
    recognition.start();
  } catch (err) {
    isListening = false;
    hooks.onVoiceStateChange(false, "Could not start recognition");
    toast(`Could not start voice recognition: ${err.message}`, "error");
  }
}

function appendLog(state, raw, response, kind = "ok") {
  state.voiceLog.unshift({
    ts: new Date().toLocaleTimeString(),
    raw: scrubForDisplay(raw),
    response: scrubForDisplay(response),
    kind,
  });
  state.voiceLog = state.voiceLog.slice(0, 20);
}

export async function runVoiceCommandText(text, state, hooks, isRepeatBypass = false) {
  if (!api.connected) {
    toast("Connect to the local desktop service to run commands.", "warn");
    return;
  }
  const activeBefore = hooks.getSelectedPilgrim();
  let cmd;
  try {
    const res = await api.post("/api/voice/parse", {
      text,
      selected_pilgrim_id: activeBefore ? activeBefore.id : null,
      group_id: state.filterGroupId,
      is_repeat_bypass: isRepeatBypass,
    });
    cmd = res.command;
  } catch (err) {
    appendLog(state, text, `Error: ${err.message}`, "error");
    toast(err.message, "error");
    if (state.activeTab === "voice") renderVoiceView(state, hooks);
    return;
  }

  state.pendingClarification = null;

  if (cmd.duplicate_suppressed) {
    appendLog(state, text, cmd.message, "warn");
    if (state.activeTab === "voice") renderVoiceView(state, hooks);
    return;
  }

  let reply = cmd.message || "Done.";
  let kind = "ok";

  switch (cmd.intent) {
    case "stop":
      stopListening();
      hooks.onVoiceStateChange(false, "Stopped");
      break;

    case "next_pilgrim":
      navigatePilgrim(1, state, hooks);
      {
        const p = hooks.getSelectedPilgrim();
        reply = p ? `Showing ${p.full_name}.` : "No pilgrims available.";
      }
      break;

    case "prev_pilgrim":
      navigatePilgrim(-1, state, hooks);
      {
        const p = hooks.getSelectedPilgrim();
        reply = p ? `Showing ${p.full_name}.` : "No pilgrims available.";
      }
      break;

    case "goto_index": {
      const ok = selectPilgrimByIndex(cmd.params.index, state, hooks);
      const p = hooks.getSelectedPilgrim();
      reply = ok && p ? `Showing pilgrim ${cmd.params.index}: ${p.full_name}.` : `Could not jump to pilgrim ${cmd.params.index}.`;
      kind = ok ? "ok" : "warn";
      break;
    }

    case "goto_last": {
      const ok = selectPilgrimByIndex(state.pilgrims.length, state, hooks);
      const p = hooks.getSelectedPilgrim();
      reply = ok && p ? `Showing last pilgrim: ${p.full_name}.` : "No pilgrims available.";
      kind = ok ? "ok" : "warn";
      break;
    }

    case "select_pilgrim": {
      state.selectedPilgrimId = cmd.params.pilgrim_id;
      hooks.updatePositionIndicator();
      if (state.activeTab === "pilgrims") renderPilgrimsView(state, hooks);
      reply = `Selected ${cmd.params.full_name}.`;
      break;
    }

    case "show_list":
      hooks.switchTab("pilgrims");
      reply = `Showing ${state.pilgrims.length} pilgrim(s).`;
      break;

    case "copy_field": {
      const p = hooks.getSelectedPilgrim();
      if (!p) {
        reply = "No pilgrim selected to copy from.";
        kind = "warn";
        break;
      }
      // Always display selected pilgrim's name before executing a copy operation.
      toast(`Copying for selected pilgrim: ${p.full_name}`, "info", 2200);
      const ok = await copyPilgrimField(p, cmd.params.field, state, hooks, false);
      reply = ok
        ? `Copied ${cmd.params.field.replace("_", " ")} for ${p.full_name}.`
        : `Copy cancelled or failed for ${p.full_name}.`;
      kind = ok ? "ok" : "warn";
      break;
    }

    case "copy_all": {
      const p = hooks.getSelectedPilgrim();
      if (!p) {
        reply = "No pilgrim selected to copy from.";
        kind = "warn";
        break;
      }
      toast(`Copying all non-sensitive details for: ${p.full_name}`, "info", 2200);
      const ok = await copyAllDetails(p, state, hooks);
      reply = ok
        ? `Copied all non-sensitive details for ${p.full_name}.`
        : `Copy All failed for ${p.full_name}.`;
      kind = ok ? "ok" : "warn";
      break;
    }

    case "show_dates": {
      const pr = state.preferences || {};
      reply = `Preferred dates (not live availability) — Primary: ${formatDateDisplay(pr.primary_date)}, Secondary: ${formatDateDisplay(pr.secondary_date)}, Third: ${formatDateDisplay(pr.third_date)}.`;
      hooks.switchTab("dates");
      break;
    }

    case "show_slots": {
      const pr = state.preferences || {};
      reply = `Preferred slot: ${pr.preferred_slot || "Not set"}. Backup slot: ${pr.backup_slot || "Not set"}. (Preferences only, not live availability.)`;
      hooks.switchTab("dates");
      break;
    }

    case "clarify":
      kind = "warn";
      state.pendingClarification = cmd;
      break;

    case "not_found":
    case "unknown":
      kind = "warn";
      break;

    default:
      break;
  }

  appendLog(state, cmd.raw_text || text, reply, kind);
  speakConfirmation(reply, state);
  toast(reply, kind === "error" ? "error" : kind === "warn" ? "warn" : "ok", 3200);

  if (state.activeTab === "voice") renderVoiceView(state, hooks);
  else hooks.updatePositionIndicator();
}

export function renderVoiceView(state, hooks) {
  const container = document.getElementById("view-voice");
  const active = hooks.getSelectedPilgrim();
  const hasWebSpeech = Boolean(getSpeechRecognitionCtor());
  const clar = state.pendingClarification;

  container.innerHTML = `
    <div class="card" style="margin-bottom:16px;">
      <div class="voice-hero">
        <button id="btn-voice-orb" class="voice-orb ${state.voiceListening ? "listening" : ""}" aria-label="${state.voiceListening ? "Stop listening" : "Start listening"}">
          <svg viewBox="0 0 24 24"><path d="M12 14c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3zm5-3c0 2.76-2.24 5-5 5s-5-2.24-5-5H5c0 3.53 2.61 6.43 6 6.92V21h2v-3.08c3.39-.49 6-3.39 6-6.92h-2z"/></svg>
        </button>
        <div style="flex:1; min-width:220px;">
          <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
            <strong style="font-size:16px;">${escapeHtml(state.voiceStatus)}</strong>
            <span class="badge ${hasWebSpeech ? "badge-ok" : "badge-warn"}">
              ${hasWebSpeech ? "Browser Speech API Ready" : "Speech API Unavailable"}
            </span>
          </div>
          <p class="muted" style="margin:4px 0 0; font-size:13px;">
            Selected pilgrim before any copy: <strong>${active ? escapeHtml(active.full_name) : "None selected"}</strong>
          </p>
          <p class="soft" style="margin:4px 0 0; font-size:12px;">
            Known commands are parsed locally and deterministically (zero AI calls). Sensitive ID numbers are scrubbed from transcripts.
          </p>
        </div>
        <div style="display:flex; gap:8px;">
          <button id="btn-voice-start" class="btn btn-primary">${state.voiceListening ? "Listening…" : "Start Listening"}</button>
          <button id="btn-voice-stop" class="btn btn-danger" ${state.voiceListening ? "" : "disabled"}>Stop</button>
        </div>
      </div>

      ${clar ? `
        <div class="alert-banner alert-warn" style="margin:0 0 14px; flex-direction:column; align-items:flex-start;">
          <strong>Clarification needed: ${escapeHtml(clar.message)}</strong>
          ${clar.candidates && clar.candidates.length ? `
            <div class="command-chips" style="margin-top:6px;">
              ${clar.candidates.map((c) => {
                if (c.command) {
                  return `<button type="button" class="command-chip clar-btn" data-cmd="${escapeHtml(c.command)}">${escapeHtml(c.label)}</button>`;
                }
                return `<button type="button" class="command-chip clar-select" data-id="${c.pilgrim_id}">${escapeHtml(c.full_name)}${c.age !== undefined ? ` (${escapeHtml(c.age)})` : ""}</button>`;
              }).join("")}
            </div>
          ` : ""}
        </div>
      ` : ""}

      <form id="voice-text-form" style="display:flex; gap:8px; margin-bottom:14px;">
        <input id="voice-text-input" class="input" placeholder="Type or test a command (works even without a microphone)…" autocomplete="off" />
        <button type="submit" class="btn btn-secondary">Execute</button>
      </form>

      <div>
        <div class="field-label">Supported Deterministic Commands (click to run)</div>
        <div class="command-chips">
          ${SAMPLE_COMMANDS.map((c) => `<button type="button" class="command-chip sample-cmd" data-cmd="${escapeHtml(c)}">${escapeHtml(c)}</button>`).join("")}
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <h2 class="card-title">Recognised Commands History</h2>
        <button id="btn-clear-voice-log" class="btn btn-ghost btn-sm" ${state.voiceLog.length ? "" : "disabled"}>Clear</button>
      </div>
      <div class="transcript-log">
        ${state.voiceLog.length === 0
          ? `<p class="muted" style="margin:0;">No commands yet. Speak or click a sample command above.</p>`
          : state.voiceLog.map((item) => `
              <div class="log-item" style="border-left:3px solid var(--${item.kind === "error" ? "danger" : item.kind === "warn" ? "warn" : "ok"});">
                <div style="display:flex; justify-content:space-between; gap:8px;">
                  <strong>“${escapeHtml(item.raw)}”</strong>
                  <span class="soft" style="font-size:11px;">${escapeHtml(item.ts)}</span>
                </div>
                <div class="muted" style="margin-top:2px;">${escapeHtml(item.response)}</div>
              </div>
            `).join("")}
      </div>
    </div>
  `;

  container.querySelector("#btn-voice-orb").addEventListener("click", () => toggleListening(state, hooks));
  container.querySelector("#btn-voice-start").addEventListener("click", () => startListening(state, hooks));
  container.querySelector("#btn-voice-stop").addEventListener("click", () => {
    stopListening();
    hooks.onVoiceStateChange(false, "Stopped");
  });

  container.querySelector("#voice-text-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const inp = container.querySelector("#voice-text-input");
    const txt = inp.value.trim();
    if (!txt) return;
    inp.value = "";
    await runVoiceCommandText(txt, state, hooks, true);
  });

  container.querySelectorAll(".sample-cmd").forEach((btn) => {
    btn.addEventListener("click", () => runVoiceCommandText(btn.dataset.cmd, state, hooks, true));
  });

  container.querySelectorAll(".clar-btn").forEach((btn) => {
    btn.addEventListener("click", () => runVoiceCommandText(btn.dataset.cmd, state, hooks, true));
  });

  container.querySelectorAll(".clar-select").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedPilgrimId = parseInt(btn.dataset.id, 10);
      state.pendingClarification = null;
      hooks.updatePositionIndicator();
      const p = hooks.getSelectedPilgrim();
      appendLog(state, "clarification", `Selected ${p ? p.full_name : "pilgrim"}.`, "ok");
      toast(`Selected ${p ? p.full_name : "pilgrim"}.`, "ok");
      renderVoiceView(state, hooks);
    });
  });

  container.querySelector("#btn-clear-voice-log").addEventListener("click", () => {
    state.voiceLog = [];
    renderVoiceView(state, hooks);
  });
}
