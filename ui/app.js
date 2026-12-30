"use strict";

const state = {
  view: "chat",
  chatId: null,
  mode: "diablo",
  busy: false,
  allChats: [],
  fileLocation: "desktop",
  isRecording: false,
  micPollTimer: null,
};

const els = {
  newChatIconBtn: document.getElementById("newChatIconBtn"),
  miniTelemetry: document.getElementById("miniTelemetry"),
  miniCpu: document.getElementById("miniCpu"),
  miniRam: document.getElementById("miniRam"),
  miniDisk: document.getElementById("miniDisk"),
  sidebarModelTag: document.getElementById("sidebarModelTag"),
  chatHeaderTitle: document.getElementById("chatHeaderTitle"),
  liveDot: document.getElementById("liveDot"),
  liveStatus: document.getElementById("liveStatus"),
  modeSelect: document.getElementById("modeSelect"),
  headerTtsBtn: document.getElementById("headerTtsBtn"),
  globalStopSpeakBtn: document.getElementById("globalStopSpeakBtn"),
  headerMicBtn: document.getElementById("headerMicBtn"),
  headerVisionBtn: document.getElementById("headerVisionBtn"),
  homeHero: document.getElementById("homeHero"),
  chatFeed: document.getElementById("chatFeed"),
  chatForm: document.getElementById("chatForm"),
  chatInput: document.getElementById("chatInput"),
  micBtn: document.getElementById("micBtn"),
  sendBtn: document.getElementById("sendBtn"),
  historySearch: document.getElementById("historySearch"),
  historyList: document.getElementById("historyList"),
  historyNewBtn: document.getElementById("historyNewBtn"),
  historyClearBtn: document.getElementById("historyClearBtn"),
  filesPathSub: document.getElementById("filesPathSub"),
  filesSearch: document.getElementById("filesSearch"),
  filesGrid: document.getElementById("filesGrid"),
  filesOpenExplorerBtn: document.getElementById("filesOpenExplorerBtn"),
  filesPreviewOrgBtn: document.getElementById("filesPreviewOrgBtn"),
  themeSelect: document.getElementById("themeSelect"),
  voiceSelect: document.getElementById("voiceSelect"),
  ttsToggle: document.getElementById("ttsToggle"),
  memoryForm: document.getElementById("memoryForm"),
  memoryInput: document.getElementById("memoryInput"),
  memoryList: document.getElementById("memoryList"),
  voiceOverlay: document.getElementById("voiceOverlay"),
  voiceOrb: document.getElementById("voiceOrb"),
  voiceOverlayTitle: document.getElementById("voiceOverlayTitle"),
  voiceOverlaySub: document.getElementById("voiceOverlaySub"),
  voiceStopBtn: document.getElementById("voiceStopBtn"),
  voiceCloseBtn: document.getElementById("voiceCloseBtn"),
};

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

function diabloAvatarSm() {
  const d = el("div", "diablo-avatar sm");
  d.innerHTML =
    '<svg viewBox="0 0 36 36" width="17" height="17"><path d="M7 6 L13.5 13.5 L22.5 13.5 L29 6 L28 21 C28 27.5 23 31 18 31 C13 31 8 27.5 8 21 Z" fill="currentColor"/><circle cx="14.5" cy="20" r="2" fill="var(--eye-fill)"/><circle cx="21.5" cy="20" r="2" fill="var(--eye-fill)"/></svg>';
  return d;
}

function syncSendButton() {
  els.sendBtn.disabled = state.busy || !els.chatInput.value.trim();
}

function syncTtsUi(enabled) {
  els.ttsToggle.checked = enabled;
  els.headerTtsBtn.classList.toggle("active", enabled);
  els.headerTtsBtn.title = enabled ? "Spoken replies ON (click to mute)" : "Spoken replies MUTED (click to unmute)";
  els.headerTtsBtn.querySelector(".ic-speaker-on").classList.toggle("hidden", !enabled);
  els.headerTtsBtn.querySelector(".ic-speaker-off").classList.toggle("hidden", enabled);
  localStorage.setItem("diablo_tts", enabled ? "1" : "0");
  if (!enabled) stopSpeakingImmediately();
}

function switchView(viewName) {
  state.view = viewName;
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === viewName));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${viewName}`));
  if (viewName === "history") refreshChats();
  if (viewName === "files") loadFiles();
  if (viewName === "settings") loadMemory();
}

function setStatus(txt, active = false) {
  els.liveStatus.textContent = txt;
  els.liveDot.className = active ? "dot-cyan" : "dot-green";
}

function showHero() {
  els.homeHero.classList.remove("hidden");
  els.chatFeed.classList.add("hidden");
  els.chatFeed.replaceChildren();
  els.chatHeaderTitle.textContent = "Diablo AI";
}

function showFeed() {
  els.homeHero.classList.add("hidden");
  els.chatFeed.classList.remove("hidden");
}

function isStructuredReport(text) {
  if (!text) return false;
  return /={4,}|-{4,}/.test(text) || (text.split("\n").length >= 5 && /\n\s{2,}\S/.test(text));
}

function buildInlineTelemetry(t) {
  const wrap = el("div", "inline-gauges");
  const circ = 2 * Math.PI * 32;
  [
    ["CPU", t.cpu, "#818cf8"],
    ["RAM", t.ram, "#22d3ee"],
    ["Storage", t.storage, "#f59e0b"],
  ].forEach(([lbl, pct, color]) => {
    const item = el("div", "ig-item");
    const offset = circ * (1 - Math.max(0, Math.min(100, pct)) / 100);
    item.innerHTML = `<svg class="ig-svg" viewBox="0 0 80 80"><circle class="ig-track" cx="40" cy="40" r="32"/><circle class="ig-val" stroke="${color}" stroke-dashoffset="${offset}" cx="40" cy="40" r="32"/></svg>`;
    const inner = el("div", "ig-lbl");
    inner.appendChild(el("strong", "", `${pct}%`));
    inner.appendChild(el("small", "", lbl));
    item.appendChild(inner);
    wrap.appendChild(item);
  });
  return wrap;
}

function appendMessage(role, content, timeStr, attachments = []) {
  showFeed();
  const row = el("div", `msg-row ${role}`);
  row.appendChild(role === "assistant" ? diabloAvatarSm() : el("div", "user-dot", "R"));

  const bubble = el("div", "bubble");
  if (role === "assistant" && isStructuredReport(content)) {
    bubble.appendChild(el("pre", "report-block", content));
  } else {
    bubble.appendChild(el("div", "", content));
  }

  (attachments || []).forEach((att) => {
    if (att.type === "telemetry") {
      bubble.appendChild(buildInlineTelemetry(att));
    } else if (att.type === "folder") {
      const card = el("div", "inline-folder-card");
      const left = el("div", "ifc-left");
      left.innerHTML = '<svg class="loc-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
      const txt = el("div");
      txt.appendChild(el("strong", "", att.name));
      txt.appendChild(el("small", "", att.subtitle || att.path));
      left.appendChild(txt);
      card.appendChild(left);
      const openBtn = el("button", "btn-ghost", "Open");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => openPathInExplorer(att.path));
      card.appendChild(openBtn);
      bubble.appendChild(card);
    } else if (att.type === "screenshot") {
      const card = el("div", "media-card");
      const img = document.createElement("img");
      img.src = att.url;
      img.alt = att.filename;
      card.appendChild(img);
      const foot = el("div", "media-card-foot");
      foot.appendChild(el("span", "", att.filename));
      const openBtn = el("button", "btn-ghost", "Open Folder");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => openPathInExplorer(att.path));
      foot.appendChild(openBtn);
      card.appendChild(foot);
      bubble.appendChild(card);
    }
  });

  bubble.appendChild(el("div", "msg-time", role === "user" ? `${timeStr || ""} ✓✓` : timeStr || ""));
  row.appendChild(bubble);
  els.chatFeed.appendChild(row);
  els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
}

function appendApprovalCard(approval) {
  showFeed();
  const row = el("div", "msg-row assistant");
  row.appendChild(diabloAvatarSm());

  const card = el("div", "approval-card");
  card.appendChild(el("div", "approval-title", `Permission Required: ${approval.label}`));

  const summary = el("div", "approval-summary");
  const entries = Object.entries(approval.arguments || {}).filter(([, v]) => v !== "" && v !== null && v !== undefined);
  if (!entries.length) {
    summary.appendChild(el("div", "", "Uses default automatic settings."));
  } else {
    entries.forEach(([k, v]) => {
      const line = el("div");
      const label = k.replace(/_/g, " ");
      line.appendChild(el("strong", "", `${label}: `));
      line.appendChild(document.createTextNode(String(v)));
      summary.appendChild(line);
    });
  }
  card.appendChild(summary);

  let phraseInput = null;
  if (approval.typed_phrase) {
    card.appendChild(el("div", "", `Type '${approval.typed_phrase}' to confirm:`));
    phraseInput = el("input", "approval-phrase-input");
    phraseInput.placeholder = approval.typed_phrase;
    card.appendChild(phraseInput);
  }

  const actions = el("div", "approval-actions");
  const approveBtn = el("button", "btn-primary", "Approve");
  const denyBtn = el("button", "btn-deny", "Deny");
  approveBtn.type = "button";
  denyBtn.type = "button";

  async function decide(approved) {
    approveBtn.disabled = true;
    denyBtn.disabled = true;
    setStatus(approved ? "Executing approved action..." : "Cancelling...", true);
    try {
      const res = await fetch("/api/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approval_id: approval.id,
          approved,
          typed_confirmation: phraseInput ? phraseInput.value : "",
        }),
      });
      const data = await res.json();
      row.remove();
      handleServerReply(data);
    } catch (err) {
      appendMessage("assistant", `Approval error: ${err.message}`, "");
    } finally {
      setStatus("Online · Ready to assist");
    }
  }

  approveBtn.addEventListener("click", () => decide(true));
  denyBtn.addEventListener("click", () => decide(false));
  actions.appendChild(approveBtn);
  actions.appendChild(denyBtn);
  card.appendChild(actions);
  row.appendChild(card);
  els.chatFeed.appendChild(row);
  els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
}

function setSpeakingUi(isSpeaking) {
  els.globalStopSpeakBtn.classList.toggle("hidden", !isSpeaking);
}

async function stopSpeakingImmediately() {
  setSpeakingUi(false);
  await fetch("/api/voice/stop", { method: "POST" }).catch(() => {});
}

function handleServerReply(data) {
  if (data.chat_id) state.chatId = data.chat_id;
  if (data.title) els.chatHeaderTitle.textContent = data.title;
  if (data.model) els.sidebarModelTag.textContent = `${String(data.engine || "").toUpperCase()} · ${data.model}`;
  if (data.pending_approval) {
    appendApprovalCard(data.pending_approval);
    refreshChats();
    return;
  }
  if (data.reply) {
    appendMessage("assistant", data.reply, data.time, data.attachments || []);
    if (els.ttsToggle.checked) setSpeakingUi(true);
  }
  refreshChats();
}

async function sendMessage(text) {
  const cleaned = (text || "").trim();
  if (!cleaned) return;
  switchView("chat");
  if (state.busy) {
    setStatus("Still finishing previous task...", true);
    return;
  }
  stopSpeakingImmediately();
  state.busy = true;
  els.chatInput.value = "";
  syncSendButton();

  const now = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  appendMessage("user", cleaned, now);
  setStatus("Running...", true);

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 45000);

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        message: cleaned,
        chat_id: state.chatId,
        mode: state.mode,
        speak: els.ttsToggle.checked,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request failed");
    handleServerReply(data);
  } catch (err) {
    const msg = err.name === "AbortError" ? "Request timed out after 45s." : err.message;
    appendMessage("assistant", `Error: ${msg}`, now);
  } finally {
    clearTimeout(timeoutId);
    state.busy = false;
    syncSendButton();
    setStatus("Online · Ready to assist");
  }
}

// ==================== VOICE OVERLAY ENGINE ====================
function closeVoiceOverlay() {
  state.isRecording = false;
  if (state.micPollTimer) {
    clearInterval(state.micPollTimer);
    state.micPollTimer = null;
  }
  els.voiceOverlay.classList.add("hidden");
  const core = els.voiceOrb.querySelector(".vo-core");
  if (core) core.style.transform = "scale(1)";
}

async function cancelVoiceOverlay() {
  const wasRecording = state.isRecording;
  closeVoiceOverlay();
  if (wasRecording) {
    await fetch("/api/voice/cancel", { method: "POST" }).catch(() => {});
  }
}

async function finishVoiceData(data) {
  closeVoiceOverlay();
  if (data.error) {
    switchView("chat");
    appendMessage("assistant", `Microphone error: ${data.error}`, "");
    return;
  }
  const heard = (data.text || "").trim();
  if (heard) {
    await sendMessage(heard);
  } else {
    setStatus("No speech detected — tap mic to try again");
  }
}

async function startVoiceOverlay() {
  if (state.busy || state.isRecording) return;
  await stopSpeakingImmediately();

  els.voiceOverlay.classList.remove("hidden");
  els.voiceOverlayTitle.textContent = "Listening...";
  els.voiceOverlaySub.textContent = "Speak naturally — pauses auto-send, or tap Stop below";

  try {
    const res = await fetch("/api/voice/start", { method: "POST" });
    const st = await res.json();
    if (!res.ok) throw new Error(st.detail || "Mic error");
    state.isRecording = true;

    state.micPollTimer = setInterval(async () => {
      if (!state.isRecording) return;
      try {
        const sRes = await fetch("/api/voice/status");
        const cur = await sRes.json();
        if (!state.isRecording) return;
        const core = els.voiceOrb.querySelector(".vo-core");
        if (core) core.style.transform = `scale(${1 + Math.min(0.28, (cur.level || 0) * 0.4)})`;
        if (cur.done) {
          await finishVoiceData(cur);
        } else if (!cur.recording) {
          els.voiceOverlayTitle.textContent = "Transcribing...";
          els.voiceOverlaySub.textContent = "Converting your voice via Groq Whisper...";
        }
      } catch {
        closeVoiceOverlay();
      }
    }, 220);
  } catch (err) {
    closeVoiceOverlay();
    appendMessage("assistant", `Voice error: ${err.message}`, "");
  }
}

async function stopVoiceOverlayNow() {
  if (!state.isRecording) {
    closeVoiceOverlay();
    return;
  }
  state.isRecording = false;
  if (state.micPollTimer) {
    clearInterval(state.micPollTimer);
    state.micPollTimer = null;
  }
  els.voiceOverlayTitle.textContent = "Transcribing...";
  els.voiceOverlaySub.textContent = "Sending audio to Whisper...";
  try {
    const res = await fetch("/api/voice/finish", { method: "POST" });
    const data = await res.json();
    await finishVoiceData(data);
  } catch {
    closeVoiceOverlay();
  }
}

// ==================== HISTORY, FILES, MEMORY, TELEMETRY ====================
async function pollTelemetry() {
  try {
    const d = await (await fetch("/api/telemetry")).json();
    els.miniCpu.textContent = `${d.cpu_percent}%`;
    els.miniRam.textContent = `${d.ram_percent}%`;
    els.miniDisk.textContent = `${d.storage_percent}%`;
    if (d.model) els.sidebarModelTag.textContent = `${String(d.engine || "").toUpperCase()} · ${d.model}`;
    setSpeakingUi(Boolean(d.speaking));
  } catch {}
}

async function refreshChats() {
  try {
    state.allChats = await (await fetch("/api/chats")).json();
    renderHistory();
  } catch {}
}

function renderHistory() {
  const q = (els.historySearch.value || "").trim().toLowerCase();
  els.historyList.replaceChildren();
  const filtered = state.allChats.filter((c) => !q || c.title.toLowerCase().includes(q));
  if (!filtered.length) {
    els.historyList.appendChild(el("div", "vh-sub", "No saved conversations yet."));
    return;
  }
  filtered.forEach((c) => {
    const btn = el("button", "hist-row");
    btn.type = "button";
    const left = el("div");
    left.appendChild(el("strong", "", c.title));
    left.appendChild(el("small", "", ` · ${c.count} message(s)`));
    btn.appendChild(left);
    btn.appendChild(el("small", "", c.updated_at || ""));
    btn.addEventListener("click", () => loadChat(c.id));
    els.historyList.appendChild(btn);
  });
}

async function loadChat(chatId) {
  try {
    const c = await (await fetch(`/api/chats/${encodeURIComponent(chatId)}`)).json();
    state.chatId = c.id;
    switchView("chat");
    els.chatHeaderTitle.textContent = c.title || "Diablo AI";
    els.chatFeed.replaceChildren();
    if (!c.messages.length) showHero();
    else c.messages.forEach((m) => appendMessage(m.role, m.content, m.time, m.attachments || []));
  } catch {}
}

async function openPathInExplorer(pathStr) {
  await fetch("/api/open-path", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: pathStr }),
  });
}

function formatSize(bytes) {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fileSvg(isDir) {
  return isDir
    ? '<svg class="ft-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>'
    : '<svg class="ft-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>';
}

async function loadFiles() {
  const q = (els.filesSearch.value || "").trim();
  try {
    const data = await (await fetch(`/api/files?location=${encodeURIComponent(state.fileLocation)}&q=${encodeURIComponent(q)}`)).json();
    els.filesPathSub.textContent = data.path;
    els.filesGrid.replaceChildren();
    if (!data.items.length) {
      els.filesGrid.appendChild(el("div", "vh-sub", "No matching files in this folder."));
      return;
    }
    data.items.forEach((item) => {
      const tile = el("button", `file-tile${item.is_dir ? " is-dir" : ""}`);
      tile.type = "button";
      const ic = el("span");
      ic.innerHTML = fileSvg(item.is_dir);
      tile.appendChild(ic);
      tile.appendChild(el("span", "ft-name", item.name));
      tile.appendChild(el("small", "", item.is_dir ? "Folder" : formatSize(item.size_bytes)));
      tile.addEventListener("click", () => openPathInExplorer(item.path));
      els.filesGrid.appendChild(tile);
    });
  } catch {}
}

async function loadMemory() {
  try {
    const data = await (await fetch("/api/memory")).json();
    renderMemoryList(data.items || []);
  } catch {}
}

function renderMemoryList(items) {
  els.memoryList.replaceChildren();
  if (!items.length) {
    els.memoryList.appendChild(el("div", "vh-sub", "No saved notes yet."));
    return;
  }
  items.forEach((item, idx) => {
    const row = el("div", "mem-item");
    row.appendChild(el("span", "", item.note));
    const del = el("button", "btn-ghost", "Remove");
    del.type = "button";
    del.addEventListener("click", async () => {
      const res = await (await fetch(`/api/memory/${idx + 1}`, { method: "DELETE" })).json();
      renderMemoryList(res.items || []);
    });
    row.appendChild(del);
    els.memoryList.appendChild(row);
  });
}

// ==================== EVENT BINDINGS ====================
document.addEventListener("click", (e) => {
  const navBtn = e.target.closest(".nav-btn");
  if (navBtn && navBtn.dataset.view) {
    switchView(navBtn.dataset.view);
    return;
  }
  const promptBtn = e.target.closest(".hero-tile, .tool-card");
  if (promptBtn && promptBtn.dataset.prompt) {
    sendMessage(promptBtn.dataset.prompt);
    return;
  }
  const wfBtn = e.target.closest("[data-run-wf]");
  if (wfBtn && wfBtn.dataset.runWf) {
    sendMessage(wfBtn.dataset.runWf);
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (!els.voiceOverlay.classList.contains("hidden")) {
      cancelVoiceOverlay();
    } else {
      stopSpeakingImmediately();
    }
  }
});

els.chatInput.addEventListener("input", syncSendButton);
els.chatForm.addEventListener("submit", (e) => { e.preventDefault(); sendMessage(els.chatInput.value); });
els.newChatIconBtn.addEventListener("click", () => { state.chatId = null; switchView("chat"); showHero(); });
els.historyNewBtn.addEventListener("click", () => { state.chatId = null; switchView("chat"); showHero(); });
els.historyClearBtn.addEventListener("click", async () => { await fetch("/api/chats", { method: "DELETE" }); state.chatId = null; state.allChats = []; renderHistory(); showHero(); });
els.historySearch.addEventListener("input", renderHistory);

els.miniTelemetry.addEventListener("click", () => sendMessage("/system"));
els.headerVisionBtn.addEventListener("click", () => sendMessage("/see"));
els.headerMicBtn.addEventListener("click", startVoiceOverlay);
els.micBtn.addEventListener("click", startVoiceOverlay);
els.voiceStopBtn.addEventListener("click", stopVoiceOverlayNow);
els.voiceCloseBtn.addEventListener("click", cancelVoiceOverlay);

els.headerTtsBtn.addEventListener("click", () => syncTtsUi(!els.ttsToggle.checked));
els.ttsToggle.addEventListener("change", () => syncTtsUi(els.ttsToggle.checked));
els.globalStopSpeakBtn.addEventListener("click", stopSpeakingImmediately);

els.modeSelect.addEventListener("change", () => { state.mode = els.modeSelect.value; });

els.themeSelect.addEventListener("change", () => {
  document.documentElement.setAttribute("data-theme", els.themeSelect.value);
  localStorage.setItem("diablo_theme", els.themeSelect.value);
});

els.voiceSelect.addEventListener("change", async () => {
  await fetch("/api/voice/profile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ voice_key: els.voiceSelect.value }),
  });
});

document.querySelectorAll(".loc-btn").forEach((b) => {
  b.addEventListener("click", () => {
    state.fileLocation = b.dataset.loc;
    document.querySelectorAll(".loc-btn").forEach((x) => x.classList.toggle("active", x === b));
    loadFiles();
  });
});
els.filesSearch.addEventListener("input", loadFiles);
els.filesOpenExplorerBtn.addEventListener("click", () => openPathInExplorer(state.fileLocation));
els.filesPreviewOrgBtn.addEventListener("click", () => sendMessage(`/preview ${state.fileLocation === "screenshots" || state.fileLocation === "portfolio" ? "desktop" : state.fileLocation}`));

els.memoryForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const note = els.memoryInput.value.trim();
  if (note.length < 2) return;
  const res = await (await fetch("/api/memory", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  })).json();
  els.memoryInput.value = "";
  renderMemoryList(res.items || []);
});

// Boot
const savedTheme = localStorage.getItem("diablo_theme") || "black-glass";
document.documentElement.setAttribute("data-theme", savedTheme);
els.themeSelect.value = savedTheme;

const savedTts = localStorage.getItem("diablo_tts");
syncTtsUi(savedTts === null ? true : savedTts === "1");
syncSendButton();

showHero();
refreshChats();
pollTelemetry();
setInterval(pollTelemetry, 3000);
