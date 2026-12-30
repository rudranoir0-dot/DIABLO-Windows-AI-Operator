"use strict";

const state = {
  view: "overview",
  chatId: null,
  mode: "diablo",
  busy: false,
  allChats: [],
  fileLocation: "desktop",
  secTab: "posture",
  secCache: null,
  isRecording: false,
  micPollTimer: null,
  modalApproval: null,
  lastFocused: null,
};

const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

function toast(msg, kind = "info") {
  const t = el("div", `toast ${kind}`, msg);
  $("toastStack").appendChild(t);
  setTimeout(() => t.remove(), 3400);
}

// ==================== NAVIGATION ====================
function switchView(name) {
  state.view = name;
  document.querySelectorAll(".nav-item").forEach((b) => {
    const active = b.dataset.view === name;
    b.classList.toggle("active", active);
    if (active) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));

  if (name === "overview") loadOverview();
  if (name === "security") loadSecurity(false);
  if (name === "system") loadSystemDetails();
  if (name === "files") loadFiles();
  if (name === "apps") loadApps();
  if (name === "disks") loadDisks();
  if (name === "screen") loadScreenInfo();
  if (name === "assistant") refreshChats();
  if (name === "settings") loadMemory();
}

// ==================== TELEMETRY & OVERVIEW ====================
function applyMeter(barEl, pct) {
  const p = Math.max(0, Math.min(100, pct || 0));
  barEl.style.width = `${p}%`;
  barEl.classList.toggle("danger", p >= 88);
  barEl.classList.toggle("warn", p >= 72 && p < 88);
}

async function pollTelemetry() {
  try {
    const d = await (await fetch("/api/telemetry")).json();
    $("sidebarOsTag").textContent = d.os_label || "Windows";
    $("sidebarHostTag").textContent = d.hostname || "Windows Operator";
    $("sidebarModelTag").textContent = d.model ? `${d.engine} · ${d.model}` : "Local Mode";

    $("ovCpu").textContent = `${d.cpu_percent}%`;
    applyMeter($("ovCpuBar"), d.cpu_percent);
    $("ovUptime").textContent = `Uptime ${d.uptime || "--"}`;

    $("ovRam").textContent = `${d.ram_percent}%`;
    applyMeter($("ovRamBar"), d.ram_percent);
    $("ovRamDetail").textContent = `${d.ram_used_gb} / ${d.ram_total_gb} GB`;

    $("ovDisk").textContent = `${d.storage_percent}%`;
    applyMeter($("ovDiskBar"), d.storage_percent);
    $("ovDiskDetail").textContent = `${d.storage_free_gb} GB free of ${d.storage_total_gb} GB`;

    $("ovNetRecv").textContent = `${d.net_recv_mb} MB`;
    $("ovNetSent").textContent = `Sent ${d.net_sent_mb} MB since boot`;
    $("ovBattery").textContent = d.battery
      ? `Battery ${d.battery.percent}% (${d.battery.plugged ? "Plugged in" : "On battery"})`
      : "AC Power";

    setSpeakingUi(Boolean(d.speaking));
  } catch {}
}

async function loadOverview() {
  await Promise.all([pollTelemetry(), refreshChats()]);
  const recent = $("ovRecentChats");
  recent.replaceChildren();
  if (!state.allChats.length) {
    recent.appendChild(el("div", "empty-note", "No assistant sessions yet."));
  } else {
    state.allChats.slice(0, 4).forEach((c) => {
      const row = el("button", "action-row");
      row.type = "button";
      const left = el("div");
      left.appendChild(el("strong", "", c.title));
      left.appendChild(el("span", "", `${c.count} message(s) · ${c.updated_at || ""}`));
      row.appendChild(left);
      row.appendChild(el("span", "row-chevron", "›"));
      row.addEventListener("click", () => loadChat(c.id));
      recent.appendChild(row);
    });
  }

  if (!state.secCache) {
    try {
      const res = await (await fetch("/api/security/overview")).json();
      state.secCache = res;
    } catch {}
  }
  const secBox = $("ovSecuritySummary");
  if (state.secCache && state.secCache.posture) {
    const lines = state.secCache.posture.split("\n").filter((l) => l.trim() && !/^=+$/.test(l.trim())).slice(0, 6);
    secBox.textContent = lines.join("\n");
  } else {
    secBox.textContent = "Open Security Centre to inspect Defender, Firewall, and UAC.";
  }
}

// ==================== SECURITY CENTRE ====================
async function loadAuditLogText() {
  $("secPanelTitle").textContent = "Security & Approval Audit Trail (logs/audit.jsonl)";
  $("secOutput").textContent = "Loading audit trail...";
  try {
    const data = await (await fetch("/api/audit-log?limit=40")).json();
    const entries = data.entries || [];
    if (!entries.length) {
      $("secOutput").textContent = "No audit events recorded yet.";
      return;
    }
    $("secOutput").textContent = entries
      .map((e) => {
        const meta = Object.entries(e.detail || {}).map(([k, v]) => `${k}=${v}`).join("  ");
        return `${e.ts}  ${e.event.padEnd(22)}  ${meta}`;
      })
      .join("\n");
  } catch (err) {
    $("secOutput").textContent = `Could not read audit log: ${err.message}`;
  }
}

function renderSecurityTab() {
  const isHash = state.secTab === "hash";
  $("secReportPanel").classList.toggle("hidden", isHash);
  $("secHashPanel").classList.toggle("hidden", !isHash);
  if (isHash) return;
  if (state.secTab === "audit") {
    loadAuditLogText();
    return;
  }

  const titles = {
    posture: "Windows Defender, Firewall & UAC",
    ports: "Listening TCP/UDP Ports Mapped to Processes",
    startup: "Registry Run Keys & Startup Persistence",
  };
  $("secPanelTitle").textContent = titles[state.secTab] || "Security Report";
  if (!state.secCache) {
    $("secOutput").textContent = "Inspecting host security...";
    return;
  }
  $("secOutput").textContent = state.secCache[state.secTab] || "No data returned.";
}

async function loadSecurity(force = false) {
  renderSecurityTab();
  if (state.secTab === "audit") return;
  if (state.secCache && !force) return;
  $("secOutput").textContent = "Inspecting Windows security posture, open ports, and startup keys...";
  try {
    state.secCache = await (await fetch(`/api/security/overview${force ? "?refresh=true" : ""}`)).json();
    renderSecurityTab();
    if (force) toast("Security inspection updated", "ok");
  } catch (err) {
    $("secOutput").textContent = `Security check failed: ${err.message}`;
    toast("Security check failed", "err");
  }
}

// ==================== SYSTEM MONITOR ====================
async function loadSystemDetails() {
  try {
    const data = await (await fetch("/api/system/details")).json();
    const tbody = $("sysProcBody");
    tbody.replaceChildren();
    (data.processes || []).forEach((p) => {
      const tr = document.createElement("tr");
      tr.appendChild(el("td", "mono", p.pid));
      tr.appendChild(el("td", "", p.name));
      tr.appendChild(el("td", "num", `${p.ram_mb} MB`));
      tr.appendChild(el("td", "", p.status));
      tbody.appendChild(tr);
    });

    const dList = $("sysDrivesList");
    dList.replaceChildren();
    (data.drives || []).forEach((d) => {
      const row = el("div", "list-row");
      const left = el("div");
      left.appendChild(el("strong", "mono", `${d.mount} (${d.fstype})`));
      left.appendChild(el("small", "mono", `${d.used_gb} / ${d.total_gb} GB used · ${d.free_gb} GB free`));
      row.appendChild(left);
      row.appendChild(el("span", `badge ${d.percent >= 88 ? "danger" : d.percent >= 75 ? "warn" : "neutral"} mono`, `${d.percent}%`));
      dList.appendChild(row);
    });

    const aList = $("sysAdaptersList");
    aList.replaceChildren();
    (data.adapters || []).forEach((a) => {
      const row = el("div", "list-row");
      const left = el("div");
      left.appendChild(el("strong", "", a.name));
      left.appendChild(el("small", "mono", `Recv ${a.recv_mb} MB · Sent ${a.sent_mb} MB${a.speed_mbps ? ` · ${a.speed_mbps} Mbps` : ""}`));
      row.appendChild(left);
      row.appendChild(el("span", `badge ${a.up ? "ok" : "neutral"}`, a.up ? "Up" : "Down"));
      aList.appendChild(row);
    });
  } catch (err) {
    toast(`System monitor failed: ${err.message}`, "err");
  }
}

// ==================== FILE INTELLIGENCE ====================
function formatSize(bytes) {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fileSvg(isDir) {
  return isDir
    ? '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>'
    : '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>';
}

async function openPathInExplorer(pathStr) {
  await fetch("/api/open-path", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: pathStr }),
  });
  toast("Opened in File Explorer", "info");
}

async function loadFiles() {
  const q = ($("filesSearch").value || "").trim();
  try {
    const data = await (await fetch(`/api/files?location=${encodeURIComponent(state.fileLocation)}&q=${encodeURIComponent(q)}`)).json();
    $("filesPathSub").textContent = data.path;
    const grid = $("filesGrid");
    grid.replaceChildren();
    if (!data.items.length) {
      grid.appendChild(el("div", "empty-note", "No matching items in this folder."));
      return;
    }
    data.items.forEach((item) => {
      const tile = el("button", "file-tile");
      tile.type = "button";
      const ic = el("span");
      ic.innerHTML = fileSvg(item.is_dir);
      const meta = el("div", "ft-meta");
      meta.appendChild(el("span", "ft-name", item.name));
      meta.appendChild(el("small", "mono", item.is_dir ? "Folder" : formatSize(item.size_bytes)));
      tile.appendChild(ic);
      tile.appendChild(meta);
      tile.addEventListener("click", () => openPathInExplorer(item.path));
      grid.appendChild(tile);
    });
  } catch (err) {
    toast(`Could not read folder: ${err.message}`, "err");
  }
}

async function runFileOp(op) {
  const loc = ["desktop", "downloads", "documents"].includes(state.fileLocation) ? state.fileLocation : "desktop";
  $("filesReportBox").classList.remove("hidden");
  $("filesReportTitle").textContent = `${op.toUpperCase()} — ${loc}`;
  $("filesReportText").textContent = "Running folder analysis...";
  try {
    const res = await (await fetch("/api/files/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: `${op}:${loc}` }),
    })).json();
    $("filesReportText").textContent = res.report || "Completed.";
  } catch (err) {
    $("filesReportText").textContent = `Analysis failed: ${err.message}`;
  }
}

// ==================== APPLICATIONS ====================
async function loadApps() {
  const q = ($("appsSearch").value || "").trim();
  try {
    const data = await (await fetch(`/api/apps?q=${encodeURIComponent(q)}`)).json();
    const runList = $("runningAppsList");
    runList.replaceChildren();
    if (!data.running.length) {
      runList.appendChild(el("div", "empty-note", "No visible application windows detected."));
    } else {
      data.running.forEach((w) => {
        const row = el("div", "list-row");
        const left = el("div");
        left.appendChild(el("strong", "", w.title));
        left.appendChild(el("small", "mono", `${w.process} · PID ${w.pid}`));
        const closeBtn = el("button", "btn-danger", "Close");
        closeBtn.type = "button";
        closeBtn.addEventListener("click", async () => {
          const r = await (await fetch("/api/apps/close-request", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: w.title }),
          })).json();
          if (r.pending_approval) openApprovalModal(r.pending_approval, () => loadApps());
        });
        row.appendChild(left);
        row.appendChild(closeBtn);
        runList.appendChild(row);
      });
    }

    const grid = $("installedAppsGrid");
    grid.replaceChildren();
    if (!data.installed.length) {
      grid.appendChild(el("div", "empty-note", "No matching Start Menu applications."));
    } else {
      data.installed.forEach((name) => {
        const pill = el("div", "app-pill");
        pill.appendChild(el("span", "", name));
        const btn = el("button", "btn-secondary", "Open");
        btn.type = "button";
        btn.addEventListener("click", async () => {
          const r = await (await fetch("/api/apps/open", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name }),
          })).json();
          toast(r.message || `Launched ${name}`, "ok");
        });
        pill.appendChild(btn);
        grid.appendChild(pill);
      });
    }
  } catch (err) {
    toast(`Could not load applications: ${err.message}`, "err");
  }
}

// ==================== DISK MANAGEMENT ====================
async function loadDisks(force = false) {
  try {
    const data = await (await fetch(`/api/disks${force ? "?refresh=true" : ""}`)).json();
    const wrap = $("disksCards");
    wrap.replaceChildren();
    if (!data.disks || !data.disks.length) {
      const p = el("div", "panel");
      p.appendChild(el("pre", "code-output", data.layout_text || "No disk data available."));
      wrap.appendChild(p);
      return;
    }
    data.disks.forEach((d) => {
      const card = el("div", "panel");
      const head = el("div", "panel-head");
      head.appendChild(el("h2", "", `Disk ${d.number} — ${d.name}`));
      head.appendChild(el("span", "badge neutral mono", `${d.style} · ${d.size_gb} GB`));
      card.appendChild(head);

      const list = el("div", "compact-list");
      (d.partitions || []).forEach((pt) => {
        const row = el("div", "list-row");
        const left = el("div");
        left.appendChild(el("strong", "mono", `${pt.letter}  ${pt.label}`));
        left.appendChild(el("small", "mono", pt.free_gb !== null ? `${pt.size_gb} GB total · ${pt.free_gb} GB free` : `${pt.size_gb} GB`));
        row.appendChild(left);
        row.appendChild(el("span", `badge ${pt.protected ? "warn" : "neutral"}`, pt.protected ? "Protected OS" : "Data Volume"));
        list.appendChild(row);
      });
      card.appendChild(list);
      wrap.appendChild(card);
    });
  } catch (err) {
    toast(`Disk query failed: ${err.message}`, "err");
  }
}

// ==================== SCREEN CONTROL ====================
async function loadScreenInfo() {
  try {
    const data = await (await fetch("/api/screen/info")).json();
    $("screenInfoOutput").textContent = data.info || "No display info.";
    const gal = $("screenGallery");
    gal.replaceChildren();
    if (!data.screenshots || !data.screenshots.length) {
      gal.appendChild(el("div", "empty-note", "No saved screenshots yet."));
      return;
    }
    data.screenshots.forEach((s) => {
      const card = el("div", "shot-card");
      const img = document.createElement("img");
      img.src = s.url;
      img.alt = s.filename;
      card.appendChild(img);
      const foot = el("div", "shot-card-foot");
      foot.appendChild(el("span", "mono", s.filename));
      const openBtn = el("button", "btn-text", "Reveal");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => openPathInExplorer(s.path));
      foot.appendChild(openBtn);
      card.appendChild(foot);
      gal.appendChild(card);
    });
  } catch {}
}

// ==================== APPROVAL MODAL (OPERATIONAL VIEWS) ====================
function renderArgSummary(container, args) {
  container.replaceChildren();
  const entries = Object.entries(args || {}).filter(([, v]) => v !== "" && v !== null && v !== undefined);
  if (!entries.length) {
    container.textContent = "Default parameters.";
    return;
  }
  entries.forEach(([k, v]) => {
    const line = el("div");
    line.appendChild(el("strong", "", `${k.replace(/_/g, " ")}: `));
    line.appendChild(document.createTextNode(String(v)));
    container.appendChild(line);
  });
}

function openApprovalModal(approval, onDone) {
  state.lastFocused = document.activeElement;
  state.modalApproval = { approval, onDone };
  $("approvalModalTitle").textContent = approval.label || "Confirmation Required";
  $("approvalModalDesc").textContent = `DIABLO requires your explicit approval to run '${approval.tool_name}'.`;
  renderArgSummary($("approvalModalSummary"), approval.arguments);

  const phraseWrap = $("approvalPhraseWrap");
  if (approval.typed_phrase) {
    phraseWrap.classList.remove("hidden");
    $("approvalPhraseLabel").textContent = `Type "${approval.typed_phrase}" to confirm this destructive operation:`;
    $("approvalPhraseInput").value = "";
  } else {
    phraseWrap.classList.add("hidden");
  }
  $("approvalModal").classList.remove("hidden");
  $("approvalApproveBtn").focus();
}

function closeApprovalModal() {
  $("approvalModal").classList.add("hidden");
  state.modalApproval = null;
  if (state.lastFocused && typeof state.lastFocused.focus === "function") {
    state.lastFocused.focus();
  }
  state.lastFocused = null;
}

async function resolveApprovalModal(approved) {
  if (!state.modalApproval) return;
  const { approval, onDone } = state.modalApproval;
  const typed = $("approvalPhraseInput").value || "";
  closeApprovalModal();
  try {
    const res = await (await fetch("/api/approve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approval_id: approval.id, approved, typed_confirmation: typed }),
    })).json();
    toast(res.reply || (approved ? "Approved and completed" : "Action denied"), approved ? "ok" : "info");
    if (onDone) onDone(res);
  } catch (err) {
    toast(`Approval failed: ${err.message}`, "err");
  }
}

// ==================== AI ASSISTANT & 5-STATE EXECUTION INDICATOR ====================
function setExecState(kind, label) {
  const map = { ready: "ok", thinking: "busy", tool: "busy", approval: "warn", completed: "ok", failed: "err" };
  $("execDot").className = `status-dot ${map[kind] || "ok"}`;
  $("execStateText").textContent = label;
}

function syncSendButton() {
  $("sendBtn").disabled = state.busy || !$("chatInput").value.trim();
}

function syncTtsUi(enabled) {
  $("ttsToggle").checked = enabled;
  $("headerTtsBtn").classList.toggle("active", enabled);
  $("headerTtsBtn").title = enabled ? "Spoken replies ON" : "Spoken replies muted";
  $("headerTtsBtn").querySelector(".ic-spk-on").classList.toggle("hidden", !enabled);
  $("headerTtsBtn").querySelector(".ic-spk-off").classList.toggle("hidden", enabled);
  localStorage.setItem("diablo_tts", enabled ? "1" : "0");
  if (!enabled) stopSpeakingImmediately();
}

function setSpeakingUi(speaking) {
  $("globalStopSpeakBtn").classList.toggle("hidden", !speaking);
}

async function stopSpeakingImmediately() {
  setSpeakingUi(false);
  await fetch("/api/voice/stop", { method: "POST" }).catch(() => {});
}

function isStructuredReport(text) {
  return Boolean(text && (/={4,}|-{4,}/.test(text) || (text.split("\n").length >= 5 && /\n\s{2,}\S/.test(text))));
}

function showAssistantEmpty() {
  $("assistantEmpty").classList.remove("hidden");
  $("chatFeed").classList.add("hidden");
  $("chatFeed").replaceChildren();
  $("title-assistant").textContent = "AI Assistant";
  setExecState("ready", "Ready");
}

function appendMessage(role, content, timeStr, attachments = [], toolEvents = []) {
  $("assistantEmpty").classList.add("hidden");
  $("chatFeed").classList.remove("hidden");

  const wrap = el("div", `msg ${role}`);
  const bubble = el("div", "msg-bubble");

  if (role === "assistant" && toolEvents && toolEvents.length) {
    const trace = el("div", "tool-trace");
    toolEvents.forEach((ev) => {
      trace.appendChild(el("span", "badge info mono", `${ev.name} · ${ev.status}`));
    });
    bubble.appendChild(trace);
  }

  if (role === "assistant" && isStructuredReport(content)) {
    bubble.appendChild(el("pre", "code-output", content));
  } else {
    bubble.appendChild(el("div", "", content));
  }

  (attachments || []).forEach((att) => {
    if (att.type === "telemetry") {
      const m = el("div", "inline-metrics");
      m.appendChild(el("span", "", `CPU ${att.cpu}%`));
      m.appendChild(el("span", "", `RAM ${att.ram}%`));
      m.appendChild(el("span", "", `Storage ${att.storage}%`));
      bubble.appendChild(m);
    } else if (att.type === "screenshot") {
      const card = el("div", "shot-card");
      card.style.marginTop = "8px";
      const img = document.createElement("img");
      img.src = att.url;
      img.alt = att.filename;
      card.appendChild(img);
      const foot = el("div", "shot-card-foot");
      foot.appendChild(el("span", "mono", att.filename));
      const b = el("button", "btn-text", "Reveal");
      b.type = "button";
      b.addEventListener("click", () => openPathInExplorer(att.path));
      foot.appendChild(b);
      card.appendChild(foot);
      bubble.appendChild(card);
    } else if (att.type === "folder") {
      const b = el("button", "btn-secondary", `Open ${att.name}`);
      b.type = "button";
      b.style.marginTop = "8px";
      b.addEventListener("click", () => openPathInExplorer(att.path));
      bubble.appendChild(b);
    }
  });

  wrap.appendChild(bubble);
  wrap.appendChild(el("div", "msg-meta", timeStr || ""));
  $("chatFeed").appendChild(wrap);
  $("chatFeed").scrollTop = $("chatFeed").scrollHeight;
}

function appendInlineApproval(approval) {
  $("assistantEmpty").classList.add("hidden");
  $("chatFeed").classList.remove("hidden");
  setExecState("approval", `Approval required: ${approval.label}`);

  const wrap = el("div", "msg assistant");
  const card = el("div", "approval-inline");
  card.appendChild(el("h3", "", `Approval Required: ${approval.label}`));
  const box = el("div", "summary-box");
  renderArgSummary(box, approval.arguments);
  card.appendChild(box);

  let phraseInput = null;
  if (approval.typed_phrase) {
    card.appendChild(el("div", "field-label", `Type "${approval.typed_phrase}" to confirm:`));
    phraseInput = el("input", "input");
    phraseInput.placeholder = approval.typed_phrase;
    phraseInput.style.width = "100%";
    card.appendChild(phraseInput);
  }

  const actions = el("div", "approval-inline-actions");
  const okBtn = el("button", "btn-primary", "Approve");
  const noBtn = el("button", "btn-danger", "Deny");
  okBtn.type = "button";
  noBtn.type = "button";

  async function decide(approved) {
    okBtn.disabled = true;
    noBtn.disabled = true;
    setExecState(approved ? "tool" : "completed", approved ? `Executing ${approval.tool_name}...` : "Action cancelled");
    try {
      const data = await (await fetch("/api/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approval_id: approval.id,
          approved,
          typed_confirmation: phraseInput ? phraseInput.value : "",
        }),
      })).json();
      wrap.remove();
      handleServerReply(data);
    } catch (err) {
      setExecState("failed", "Approval execution failed");
      appendMessage("assistant", `Approval error: ${err.message}`, "");
    }
  }

  okBtn.addEventListener("click", () => decide(true));
  noBtn.addEventListener("click", () => decide(false));
  actions.appendChild(okBtn);
  actions.appendChild(noBtn);
  card.appendChild(actions);
  wrap.appendChild(card);
  $("chatFeed").appendChild(wrap);
  $("chatFeed").scrollTop = $("chatFeed").scrollHeight;
}

function handleServerReply(data) {
  if (data.chat_id) state.chatId = data.chat_id;
  if (data.title) $("title-assistant").textContent = data.title;
  if (data.model) $("sidebarModelTag").textContent = `${String(data.engine || "").toUpperCase()} · ${data.model}`;

  if (data.pending_approval) {
    appendInlineApproval(data.pending_approval);
    refreshChats();
    return;
  }
  if (data.reply) {
    const failed = data.reply.startsWith("Model error:") || data.reply.startsWith("Error:");
    setExecState(failed ? "failed" : "completed", failed ? "Operation failed" : "Completed");
    appendMessage("assistant", data.reply, data.time, data.attachments || [], data.tool_events || []);
    if (!failed && $("ttsToggle").checked) setSpeakingUi(true);
  }
  refreshChats();
}

async function sendMessage(text) {
  const cleaned = (text || "").trim();
  if (!cleaned) return;
  switchView("assistant");
  if (state.busy) {
    toast("Waiting for current command to finish", "info");
    return;
  }
  stopSpeakingImmediately();
  state.busy = true;
  $("chatInput").value = "";
  syncSendButton();

  const now = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  appendMessage("user", cleaned, now);
  setExecState(cleaned.startsWith("/") ? "tool" : "thinking", cleaned.startsWith("/") ? `Running ${cleaned.split(" ")[0]}...` : "Thinking...");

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
        speak: $("ttsToggle").checked,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request failed");
    handleServerReply(data);
  } catch (err) {
    const msg = err.name === "AbortError" ? "Request timed out after 45s." : err.message;
    setExecState("failed", "Operation failed");
    appendMessage("assistant", `Error: ${msg}`, now);
  } finally {
    clearTimeout(timeoutId);
    state.busy = false;
    syncSendButton();
  }
}

async function refreshChats() {
  try {
    state.allChats = await (await fetch("/api/chats")).json();
    renderHistory();
  } catch {}
}

function renderHistory() {
  const q = ($("historySearch").value || "").trim().toLowerCase();
  const list = $("historyList");
  list.replaceChildren();
  const items = state.allChats.filter((c) => !q || c.title.toLowerCase().includes(q));
  if (!items.length) {
    list.appendChild(el("div", "empty-note", "No saved sessions."));
    return;
  }
  items.forEach((c) => {
    const btn = el("button", "hist-item");
    btn.type = "button";
    btn.appendChild(el("strong", "", c.title));
    btn.appendChild(el("small", "", `${c.count} msg · ${c.updated_at || ""}`));
    btn.addEventListener("click", () => loadChat(c.id));
    list.appendChild(btn);
  });
}

async function loadChat(chatId) {
  try {
    const c = await (await fetch(`/api/chats/${encodeURIComponent(chatId)}`)).json();
    state.chatId = c.id;
    switchView("assistant");
    $("title-assistant").textContent = c.title || "AI Assistant";
    $("chatFeed").replaceChildren();
    if (!c.messages.length) showAssistantEmpty();
    else c.messages.forEach((m) => appendMessage(m.role, m.content, m.time, m.attachments || [], m.tool_events || []));
  } catch {}
}

// ==================== VOICE INPUT SHEET ====================
function closeVoiceOverlay() {
  state.isRecording = false;
  if (state.micPollTimer) {
    clearInterval(state.micPollTimer);
    state.micPollTimer = null;
  }
  $("voiceOverlay").classList.add("hidden");
  $("voiceOrb").style.transform = "scale(1)";
  if (state.lastFocused && typeof state.lastFocused.focus === "function") {
    state.lastFocused.focus();
    state.lastFocused = null;
  }
}

async function cancelVoiceOverlay() {
  const wasRec = state.isRecording;
  closeVoiceOverlay();
  if (wasRec) await fetch("/api/voice/cancel", { method: "POST" }).catch(() => {});
}

async function finishVoiceData(data) {
  closeVoiceOverlay();
  if (data.error) {
    toast(`Microphone error: ${data.error}`, "err");
    return;
  }
  const heard = (data.text || "").trim();
  if (heard) await sendMessage(heard);
  else toast("No speech detected", "info");
}

async function startVoiceOverlay() {
  if (state.busy || state.isRecording) return;
  state.lastFocused = document.activeElement;
  await stopSpeakingImmediately();
  $("voiceOverlay").classList.remove("hidden");
  $("voiceOverlayTitle").textContent = "Listening...";
  $("voiceOverlaySub").textContent = "Speak naturally. Pauses send automatically, or finish manually below.";
  $("voiceStopBtn").focus();

  try {
    const res = await fetch("/api/voice/start", { method: "POST" });
    const st = await res.json();
    if (!res.ok) throw new Error(st.detail || "Microphone unavailable");
    state.isRecording = true;
    state.micPollTimer = setInterval(async () => {
      if (!state.isRecording) return;
      try {
        const cur = await (await fetch("/api/voice/status")).json();
        if (!state.isRecording) return;
        $("voiceOrb").style.transform = `scale(${1 + Math.min(0.22, (cur.level || 0) * 0.35)})`;
        if (cur.done) await finishVoiceData(cur);
        else if (!cur.recording) {
          $("voiceOverlayTitle").textContent = "Transcribing...";
          $("voiceOverlaySub").textContent = "Converting speech via Groq Whisper...";
        }
      } catch {
        closeVoiceOverlay();
      }
    }, 220);
  } catch (err) {
    closeVoiceOverlay();
    toast(err.message, "err");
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
  $("voiceOverlayTitle").textContent = "Transcribing...";
  try {
    const data = await (await fetch("/api/voice/finish", { method: "POST" })).json();
    await finishVoiceData(data);
  } catch {
    closeVoiceOverlay();
  }
}

// ==================== SETTINGS MEMORY ====================
async function loadMemory() {
  try {
    const data = await (await fetch("/api/memory")).json();
    renderMemoryList(data.items || []);
  } catch {}
}

function renderMemoryList(items) {
  const list = $("memoryList");
  list.replaceChildren();
  if (!items.length) {
    list.appendChild(el("div", "empty-note", "No saved preferences yet."));
    return;
  }
  items.forEach((item, idx) => {
    const row = el("div", "list-row");
    row.appendChild(el("span", "", item.note));
    const del = el("button", "btn-text danger", "Remove");
    del.type = "button";
    del.addEventListener("click", async () => {
      const res = await (await fetch(`/api/memory/${idx + 1}`, { method: "DELETE" })).json();
      renderMemoryList(res.items || []);
      toast("Memory note removed", "info");
    });
    row.appendChild(del);
    list.appendChild(row);
  });
}

// ==================== EVENT WIRING ====================
document.addEventListener("click", (e) => {
  const nav = e.target.closest(".nav-item");
  if (nav && nav.dataset.view) {
    switchView(nav.dataset.view);
    return;
  }
  const jump = e.target.closest("[data-jump]");
  if (jump && jump.dataset.jump) {
    switchView(jump.dataset.jump);
    return;
  }
  const chip = e.target.closest(".chip[data-prompt]");
  if (chip && chip.dataset.prompt) {
    sendMessage(chip.dataset.prompt);
    return;
  }
  const seg = e.target.closest(".seg-btn[data-sec-tab]");
  if (seg) {
    state.secTab = seg.dataset.secTab;
    document.querySelectorAll(".seg-btn").forEach((b) => {
      const a = b === seg;
      b.classList.toggle("active", a);
      b.setAttribute("aria-selected", String(a));
    });
    renderSecurityTab();
    return;
  }
  const fileOp = e.target.closest("[data-file-op]");
  if (fileOp) runFileOp(fileOp.dataset.fileOp);
});

document.addEventListener("keydown", (e) => {
  // WCAG Modal Focus Trap for open dialog sheets
  const openModal = !$("approvalModal").classList.contains("hidden")
    ? $("approvalModal")
    : (!$("voiceOverlay").classList.contains("hidden") ? $("voiceOverlay") : null);
  if (openModal && e.key === "Tab") {
    const focusables = Array.from(openModal.querySelectorAll("button:not([disabled]), input:not([disabled])"))
      .filter((n) => n.offsetParent !== null);
    if (focusables.length) {
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
    return;
  }

  // WAI-ARIA ArrowLeft/ArrowRight navigation inside segmented tablists
  if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && e.target.closest(".segmented[role='tablist']")) {
    const tabs = Array.from(e.target.closest(".segmented").querySelectorAll("[role='tab']"));
    const idx = tabs.indexOf(e.target);
    if (idx >= 0) {
      e.preventDefault();
      const next = tabs[(idx + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
      next.focus();
      next.click();
    }
    return;
  }

  if (e.key === "Escape") {
    if (!$("voiceOverlay").classList.contains("hidden")) cancelVoiceOverlay();
    else if (!$("approvalModal").classList.contains("hidden")) resolveApprovalModal(false);
    else stopSpeakingImmediately();
  }
  if (e.altKey && e.key >= "1" && e.key <= "9") {
    const order = ["overview", "security", "system", "files", "apps", "disks", "screen", "assistant", "settings"];
    const target = order[Number(e.key) - 1];
    if (target) {
      e.preventDefault();
      switchView(target);
    }
  }
});

// Overview
$("ovMorningBriefBtn").addEventListener("click", () => sendMessage("/brief"));
$("ovAskAiBtn").addEventListener("click", () => switchView("assistant"));

// Security
$("secRefreshBtn").addEventListener("click", () => loadSecurity(true));
$("secFullAuditBtn").addEventListener("click", () => sendMessage("/secaudit"));
$("secHashForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const path = $("secHashInput").value.trim();
  if (!path) return;
  $("secHashOutput").textContent = "Computing cryptographic hashes...";
  const res = await (await fetch("/api/security/hash", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  })).json();
  $("secHashOutput").textContent = res.report || "Done.";
});

// System Monitor
$("sysRefreshBtn").addEventListener("click", async () => {
  await loadSystemDetails();
  toast("System telemetry refreshed", "ok");
});

// Files
document.querySelectorAll(".sub-nav-btn[data-loc]").forEach((b) => {
  b.addEventListener("click", () => {
    state.fileLocation = b.dataset.loc;
    document.querySelectorAll(".sub-nav-btn[data-loc]").forEach((x) => x.classList.toggle("active", x === b));
    loadFiles();
  });
});
$("filesSearch").addEventListener("input", loadFiles);
$("filesOpenExplorerBtn").addEventListener("click", () => openPathInExplorer(state.fileLocation));
$("filesPreviewOrgBtn").addEventListener("click", () => runFileOp("preview"));
$("filesReportClose").addEventListener("click", () => $("filesReportBox").classList.add("hidden"));

// Applications
$("appsRefreshBtn").addEventListener("click", loadApps);
$("appsSearch").addEventListener("input", loadApps);

// Disks
$("disksRefreshBtn").addEventListener("click", () => loadDisks(true));
$("disksOpenConsoleBtn").addEventListener("click", async () => {
  const r = await (await fetch("/api/disks/open-mgmt", { method: "POST" })).json();
  toast(r.message || "Opened Disk Management", "info");
});
$("mergePlanForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const keep = $("mergeKeepInput").value.trim();
  const rem = $("mergeRemoveInput").value.trim();
  if (!keep || !rem) return;
  $("mergePlanOutput").classList.remove("hidden");
  $("mergePlanOutput").textContent = "Running read-only merge safety preflight...";
  const r = await (await fetch("/api/disks/plan-merge", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ keep_drive: keep, remove_drive: rem }),
  })).json();
  $("mergePlanOutput").textContent = r.plan || "Done.";
});

// Screen Control
$("screenRefreshBtn").addEventListener("click", loadScreenInfo);
$("screenCaptureBtn").addEventListener("click", () => sendMessage("/screenshot"));
$("screenVisionForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("screenVisionSubmit");
  btn.disabled = true;
  $("screenVisionOutput").classList.remove("hidden");
  $("screenVisionOutput").textContent = "Analyzing live screen with Gemini Vision...";
  try {
    const r = await (await fetch("/api/screen/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: $("screenVisionInput").value.trim() }),
    })).json();
    $("screenVisionOutput").textContent = r.analysis || "Completed.";
  } catch (err) {
    $("screenVisionOutput").textContent = `Vision error: ${err.message}`;
  } finally {
    btn.disabled = false;
  }
});

// AI Assistant
$("historyToggleBtn").addEventListener("click", () => $("historyDrawer").classList.toggle("hidden"));
$("newChatBtn").addEventListener("click", () => { state.chatId = null; showAssistantEmpty(); });
$("clearChatsBtn").addEventListener("click", async () => {
  await fetch("/api/chats", { method: "DELETE" });
  state.chatId = null;
  state.allChats = [];
  renderHistory();
  showAssistantEmpty();
  toast("All sessions cleared", "info");
});
$("historySearch").addEventListener("input", renderHistory);
$("chatInput").addEventListener("input", syncSendButton);
$("chatForm").addEventListener("submit", (e) => { e.preventDefault(); sendMessage($("chatInput").value); });
$("modeSelect").addEventListener("change", () => { state.mode = $("modeSelect").value; });
$("headerTtsBtn").addEventListener("click", () => syncTtsUi(!$("ttsToggle").checked));
$("ttsToggle").addEventListener("change", () => syncTtsUi($("ttsToggle").checked));
$("micBtn").addEventListener("click", startVoiceOverlay);
$("voiceStopBtn").addEventListener("click", stopVoiceOverlayNow);
$("voiceCloseBtn").addEventListener("click", cancelVoiceOverlay);
$("voiceCancelTextBtn").addEventListener("click", cancelVoiceOverlay);
$("globalStopSpeakBtn").addEventListener("click", stopSpeakingImmediately);

// Approval Modal
$("approvalApproveBtn").addEventListener("click", () => resolveApprovalModal(true));
$("approvalDenyBtn").addEventListener("click", () => resolveApprovalModal(false));
$("approvalModalClose").addEventListener("click", () => resolveApprovalModal(false));

// Settings
$("themeSelect").addEventListener("change", () => {
  document.documentElement.setAttribute("data-theme", $("themeSelect").value);
  localStorage.setItem("diablo_apple_theme", $("themeSelect").value);
});
$("voiceSelect").addEventListener("change", async () => {
  await fetch("/api/voice/profile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ voice_key: $("voiceSelect").value }),
  });
  toast("Speech voice updated", "ok");
});
$("memoryForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const note = $("memoryInput").value.trim();
  if (note.length < 2) return;
  const res = await (await fetch("/api/memory", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  })).json();
  $("memoryInput").value = "";
  renderMemoryList(res.items || []);
  toast("Preference saved to memory", "ok");
});

// Boot
const savedTheme = localStorage.getItem("diablo_apple_theme") || "dark";
document.documentElement.setAttribute("data-theme", savedTheme);
$("themeSelect").value = savedTheme;

const savedTts = localStorage.getItem("diablo_tts");
syncTtsUi(savedTts === null ? true : savedTts === "1");
syncSendButton();

loadOverview();
setInterval(pollTelemetry, 3000);
