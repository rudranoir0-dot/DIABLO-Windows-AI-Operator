"use strict";

const state = {
  chatId: null,
  mode: "diablo",
  busy: false,
  handsFree: false,
  isRecording: false,
  micPollTimer: null,
  allChats: [],
};

const els = {
  chatFeed: document.getElementById("chatFeed"),
  chatForm: document.getElementById("chatForm"),
  chatInput: document.getElementById("chatInput"),
  sendBtn: document.getElementById("sendBtn"),
  micBtn: document.getElementById("micBtn"),
  newChatBtn: document.getElementById("newChatBtn"),
  recentChats: document.getElementById("recentChats"),
  chatSearch: document.getElementById("chatSearch"),
  clearChatsBtn: document.getElementById("clearChatsBtn"),
  sidebarModelTag: document.getElementById("sidebarModelTag"),
  liveDot: document.getElementById("liveDot"),
  liveStatusText: document.getElementById("liveStatusText"),
  ringCpu: document.getElementById("ringCpu"),
  ringRam: document.getElementById("ringRam"),
  ringDisk: document.getElementById("ringDisk"),
  valCpu: document.getElementById("valCpu"),
  valRam: document.getElementById("valRam"),
  valDisk: document.getElementById("valDisk"),
  ttsToggle: document.getElementById("ttsToggle"),
  voiceSelect: document.getElementById("voiceSelect"),
  stopSpeechBtn: document.getElementById("stopSpeechBtn"),
  headerVisionBtn: document.getElementById("headerVisionBtn"),
  headerBriefBtn: document.getElementById("headerBriefBtn"),
  composerSeeBtn: document.getElementById("composerSeeBtn"),
  panelVoiceBtn: document.getElementById("panelVoiceBtn"),
  panelBriefBtn: document.getElementById("panelBriefBtn"),
  handsFreeBtn: document.getElementById("handsFreeBtn"),
};

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

function diabloAvatarNode() {
  const orb = el("div", "diablo-orb sm");
  orb.innerHTML =
    '<svg viewBox="0 0 36 36" width="20" height="20"><path d="M8 7 L14 14 L22 14 L28 7 L27 21 C27 27 22 30 18 30 C14 30 9 27 9 21 Z" fill="#C084FC"/><circle cx="14.5" cy="20" r="2.1" fill="#0B0914"/><circle cx="21.5" cy="20" r="2.1" fill="#0B0914"/></svg>';
  return orb;
}

function setStatus(text, listening = false) {
  els.liveStatusText.textContent = text;
  els.liveDot.className = listening ? "dot-cyan" : "dot-green";
}

function scrollToBottom() {
  els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
}

function renderWelcome() {
  els.chatFeed.replaceChildren();
  const row = el("div", "msg-row assistant");
  row.appendChild(diabloAvatarNode());

  const bubble = el("div", "bubble");
  bubble.appendChild(
    el("div", "", "Hail, Rudra.\nI'm Diablo — your personal Windows AI operator.\nWhat would you like me to do today?")
  );

  const chips = el("div", "quick-chips");
  [
    ["Check Files", "Check my downloads folder and show me the files"],
    ["Check Security", "/secposture"],
    ["See My Screen", "/see"],
    ["Disk Layout", "/disks"],
    ["My Projects", "/projects"],
  ].forEach(([label, prompt]) => {
    const b = el("button", "chip-btn", label);
    b.type = "button";
    b.addEventListener("click", () => sendMessage(prompt));
    chips.appendChild(b);
  });

  bubble.appendChild(chips);
  row.appendChild(bubble);
  els.chatFeed.appendChild(row);
}

function appendMessage(role, content, timeStr, attachments = []) {
  const row = el("div", `msg-row ${role}`);
  if (role === "assistant") {
    row.appendChild(diabloAvatarNode());
  } else {
    row.appendChild(el("div", "avatar user-avatar", "R"));
  }

  const bubble = el("div", "bubble");
  bubble.appendChild(el("div", "", content));

  (attachments || []).forEach((att) => {
    if (att.type === "screenshot") {
      const card = el("div", "media-card");
      const img = document.createElement("img");
      img.src = att.url;
      img.alt = att.filename;
      card.appendChild(img);

      const foot = el("div", "media-card-foot");
      foot.appendChild(el("span", "", att.filename));
      const openBtn = el("button", "", "Open Folder");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => sendMessage(`Open ${att.path} in File Explorer`));
      foot.appendChild(openBtn);
      card.appendChild(foot);
      bubble.appendChild(card);
    }
  });

  const t = el("div", "msg-time", role === "user" ? `${timeStr || ""}  ✓✓` : timeStr || "");
  bubble.appendChild(t);
  row.appendChild(bubble);
  els.chatFeed.appendChild(row);
  scrollToBottom();
  return row;
}

function appendApprovalCard(approval) {
  const row = el("div", "msg-row assistant");
  row.appendChild(diabloAvatarNode());

  const card = el("div", "approval-card");
  card.appendChild(el("div", "approval-title", `Permission Required: ${approval.label}`));
  card.appendChild(el("pre", "approval-args", JSON.stringify(approval.arguments, null, 2)));

  let phraseInput = null;
  if (approval.typed_phrase) {
    card.appendChild(el("div", "", `Type '${approval.typed_phrase}' to confirm destructive merge:`));
    phraseInput = el("input", "approval-phrase-input");
    phraseInput.placeholder = approval.typed_phrase;
    card.appendChild(phraseInput);
  }

  const actions = el("div", "approval-actions");
  const approveBtn = el("button", "btn-approve", "Approve");
  const denyBtn = el("button", "btn-deny", "Deny");
  approveBtn.type = "button";
  denyBtn.type = "button";

  async function decide(approved) {
    approveBtn.disabled = true;
    denyBtn.disabled = true;
    setStatus(approved ? "Executing approved tool..." : "Cancelling...");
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
  scrollToBottom();
}

function handleServerReply(data) {
  if (data.chat_id) state.chatId = data.chat_id;
  if (data.model) els.sidebarModelTag.textContent = `${data.engine || ""} · ${data.model}`;
  if (data.pending_approval) {
    appendApprovalCard(data.pending_approval);
    refreshChats();
    return;
  }
  if (data.reply) {
    appendMessage("assistant", data.reply, data.time, data.attachments || []);
    if (els.ttsToggle.checked) els.stopSpeechBtn.classList.remove("hidden");
  }
  refreshChats();
}

async function sendMessage(text) {
  const cleaned = (text || "").trim();
  if (!cleaned || state.busy) return;
  state.busy = true;
  els.sendBtn.disabled = true;
  els.chatInput.value = "";

  const now = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  appendMessage("user", cleaned, now);
  setStatus("Thinking...", true);

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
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
    appendMessage("assistant", `Error: ${err.message}`, now);
  } finally {
    state.busy = false;
    els.sendBtn.disabled = false;
    setStatus("Online · Ready to assist");
  }
}

function resetMicUi() {
  state.isRecording = false;
  if (state.micPollTimer) {
    clearInterval(state.micPollTimer);
    state.micPollTimer = null;
  }
  els.micBtn.classList.remove("listening");
  els.chatInput.placeholder = "Ask me anything... (or type /disks, /see, /secaudit, /brief)";
}

async function handleTranscribedResult(data) {
  resetMicUi();
  if (data.error) {
    appendMessage("assistant", `Microphone error: ${data.error}`, "");
    state.handsFree = false;
    els.handsFreeBtn.classList.remove("active");
    els.handsFreeBtn.textContent = "Voice Loop";
    setStatus("Online · Ready to assist");
    return;
  }
  const heard = (data.text || "").trim();
  if (heard) {
    els.chatInput.value = heard;
    await sendMessage(heard);
    if (state.handsFree) {
      setTimeout(() => { if (state.handsFree && !state.busy) listenOnce(); }, 900);
    }
  } else {
    setStatus("No speech heard — tap mic and speak clearly");
    state.handsFree = false;
    els.handsFreeBtn.classList.remove("active");
    els.handsFreeBtn.textContent = "Voice Loop";
  }
}

async function listenOnce() {
  // If already recording, tapping the mic button again immediately finishes & transcribes!
  if (state.isRecording) {
    if (state.micPollTimer) {
      clearInterval(state.micPollTimer);
      state.micPollTimer = null;
    }
    setStatus("Transcribing voice...", true);
    try {
      const res = await fetch("/api/voice/finish", { method: "POST" });
      const data = await res.json();
      await handleTranscribedResult(data);
    } catch (err) {
      resetMicUi();
      appendMessage("assistant", `Voice error: ${err.message}`, "");
    }
    return;
  }

  if (state.busy) return;
  await fetch("/api/voice/stop", { method: "POST" }).catch(() => {});

  try {
    const res = await fetch("/api/voice/start", { method: "POST" });
    const startData = await res.json();
    if (!res.ok) throw new Error(startData.detail || "Could not start microphone.");

    state.isRecording = true;
    els.micBtn.classList.add("listening");
    els.chatInput.placeholder = "Listening... speak now (pause or tap red mic to send)";
    setStatus("Listening... speak now (tap mic to stop)", true);

    state.micPollTimer = setInterval(async () => {
      try {
        const stRes = await fetch("/api/voice/status");
        const st = await stRes.json();
        if (st.done) {
          await handleTranscribedResult(st);
        } else if (!st.recording) {
          setStatus("Transcribing voice...", true);
        }
      } catch {
        resetMicUi();
      }
    }, 250);
  } catch (err) {
    resetMicUi();
    appendMessage("assistant", `Voice error: ${err.message}`, "");
  }
}

function updateRing(circle, labelEl, pct) {
  const circ = 2 * Math.PI * 32;
  const clamped = Math.max(0, Math.min(100, pct || 0));
  circle.style.strokeDashoffset = String(circ * (1 - clamped / 100));
  labelEl.textContent = `${clamped}%`;
}

async function pollTelemetry() {
  try {
    const res = await fetch("/api/telemetry");
    const d = await res.json();
    updateRing(els.ringCpu, els.valCpu, d.cpu_percent);
    updateRing(els.ringRam, els.valRam, d.ram_percent);
    updateRing(els.ringDisk, els.valDisk, d.storage_percent);
    if (d.model) els.sidebarModelTag.textContent = `${d.engine} · ${d.model}`;
  } catch {}
}

function renderRecentChats() {
  const q = els.chatSearch.value.trim().toLowerCase();
  els.recentChats.replaceChildren();
  const list = state.allChats.filter((c) => !q || c.title.toLowerCase().includes(q));
  if (!list.length) {
    els.recentChats.appendChild(el("div", "recent-time", "No saved chats yet"));
    return;
  }
  list.slice(0, 12).forEach((c) => {
    const btn = el("button", `recent-item${c.id === state.chatId ? " active" : ""}`);
    btn.type = "button";
    btn.appendChild(el("span", "recent-title", c.title));
    btn.appendChild(el("span", "recent-time", c.updated_at || ""));
    btn.addEventListener("click", () => loadChat(c.id));
    els.recentChats.appendChild(btn);
  });
}

async function refreshChats() {
  try {
    state.allChats = await (await fetch("/api/chats")).json();
    renderRecentChats();
  } catch {}
}

async function loadChat(chatId) {
  try {
    const c = await (await fetch(`/api/chats/${encodeURIComponent(chatId)}`)).json();
    state.chatId = c.id;
    els.chatFeed.replaceChildren();
    if (!c.messages.length) renderWelcome();
    else c.messages.forEach((m) => appendMessage(m.role, m.content, m.time, m.attachments || []));
    renderRecentChats();
  } catch {}
}

// Event bindings
els.chatForm.addEventListener("submit", (e) => {
  e.preventDefault();
  sendMessage(els.chatInput.value);
});

els.micBtn.addEventListener("click", listenOnce);
els.panelVoiceBtn.addEventListener("click", listenOnce);
els.headerVisionBtn.addEventListener("click", () => sendMessage("/see"));
els.composerSeeBtn.addEventListener("click", () => sendMessage("/see"));
els.headerBriefBtn.addEventListener("click", () => sendMessage("/brief"));
els.panelBriefBtn.addEventListener("click", () => sendMessage("/brief"));

els.stopSpeechBtn.addEventListener("click", async () => {
  await fetch("/api/voice/stop", { method: "POST" }).catch(() => {});
  els.stopSpeechBtn.classList.add("hidden");
});

els.voiceSelect.addEventListener("change", async () => {
  await fetch("/api/voice/profile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ voice_key: els.voiceSelect.value }),
  });
});

els.handsFreeBtn.addEventListener("click", () => {
  state.handsFree = !state.handsFree;
  els.handsFreeBtn.classList.toggle("active", state.handsFree);
  els.handsFreeBtn.textContent = state.handsFree ? "Stop Loop" : "Voice Loop";
  if (state.handsFree) listenOnce();
});

els.newChatBtn.addEventListener("click", () => {
  state.chatId = null;
  renderWelcome();
  renderRecentChats();
});

els.clearChatsBtn.addEventListener("click", async () => {
  await fetch("/api/chats", { method: "DELETE" });
  state.chatId = null;
  state.allChats = [];
  renderWelcome();
  renderRecentChats();
});

els.chatSearch.addEventListener("input", renderRecentChats);

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    els.chatSearch.focus();
  }
});

document.querySelectorAll(".mode-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.mode = btn.dataset.mode;
    document.querySelectorAll(".mode-item").forEach((b) => b.classList.toggle("active", b === btn));
    setStatus(`Mode: ${btn.textContent.trim()}`);
  });
});

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
    if (btn.dataset.quick) sendMessage(btn.dataset.quick);
  });
});

document.querySelectorAll(".tile-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.dataset.prompt) sendMessage(btn.dataset.prompt);
  });
});

// Boot
renderWelcome();
refreshChats();
pollTelemetry();
setInterval(pollTelemetry, 3000);
