"use strict";

const state = {
  view: "overview",
  chatId: null,
  mode: "diablo",
  busy: false,
  allChats: [],
  fileLocation: "desktop",
  fileSubpath: "",
  fileSort: "name",
  fileViewMode: "grid",
  selectedFilePath: null,
  secTab: "posture",
  secCache: null,
  isRecording: false,
  micPollTimer: null,
  modalApproval: null,
  lastFocused: null,
  connFailures: 0,
  disconnected: false,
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

// Unified safe API client: validates status & JSON cleanly, never throws raw SyntaxError
async function apiFetch(url, options = {}) {
  const res = await fetch(url, options);
  const contentType = res.headers.get("content-type") || "";
  const raw = await res.text();
  let data = null;
  if (raw && contentType.includes("application/json")) {
    try {
      data = JSON.parse(raw);
    } catch {
      data = null;
    }
  } else if (raw) {
    try {
      data = JSON.parse(raw);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const detail = (data && (data.detail || data.error || data.message)) || raw.slice(0, 180) || `HTTP ${res.status}`;
    const err = new Error(String(detail));
    err.status = res.status;
    err.payload = data;
    throw err;
  }
  if (data === null) {
    throw new Error("Server returned an unexpected non-JSON response.");
  }
  return data;
}

function applyTheme(theme) {
  const resolved = theme === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", resolved);
  const meta = $("themeColorMeta");
  if (meta) meta.setAttribute("content", resolved === "light" ? "#ebebef" : "#161618");
  localStorage.setItem("diablo_apple_theme", resolved);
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
  if (name === "disks") loadDisks(false);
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

function renderTrendChart(history) {
  const svg = $("sysTrendSvg");
  if (!svg || !history || !history.length) return;
  const pts = history.slice(-30);
  const w = 600;
  const h = 110;
  const pad = 8;
  const stepX = pts.length > 1 ? (w - pad * 2) / (pts.length - 1) : 0;
  const toPath = (key) =>
    pts
      .map((p, i) => {
        const x = pad + i * stepX;
        const val = Math.max(0, Math.min(100, Number(p[key]) || 0));
        const y = h - pad - (val / 100) * (h - pad * 2);
        return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");

  const gridLines = [25, 50, 75]
    .map((g) => {
      const y = (h - pad - (g / 100) * (h - pad * 2)).toFixed(1);
      return `<line x1="0" y1="${y}" x2="${w}" y2="${y}" stroke="currentColor" stroke-opacity="0.08" stroke-dasharray="3 3" />`;
    })
    .join("");

  svg.innerHTML =
    gridLines +
    `<path d="${toPath("ram")}" fill="none" stroke="var(--green)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />` +
    `<path d="${toPath("cpu")}" fill="none" stroke="var(--blue)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />`;

  const last = pts[pts.length - 1];
  $("trendCpuNow").textContent = `${last.cpu}%`;
  $("trendRamNow").textContent = `${last.ram}%`;
  const maxCpu = Math.max(...pts.map((p) => p.cpu));
  const maxRam = Math.max(...pts.map((p) => p.ram));
  $("trendFoot").textContent = `${pts.length} live sample(s) · Peak CPU ${maxCpu}% · Peak RAM ${maxRam}% · Updated ${last.t}`;
}

function renderErrorRecovery(container, message, technical, retryFn) {
  container.replaceChildren();
  const box = el("div", "error-recovery");
  const head = el("div", "error-recovery-head");
  head.appendChild(el("span", "", message));
  const retry = el("button", "btn-secondary", "Retry");
  retry.type = "button";
  retry.addEventListener("click", retryFn);
  head.appendChild(retry);
  box.appendChild(head);
  if (technical && technical !== message) {
    const det = el("details", "tech-details");
    det.appendChild(el("summary", "", "Technical Details"));
    det.appendChild(el("pre", "code-output", technical));
    box.appendChild(det);
  }
  container.appendChild(box);
}

async function pollTelemetry() {
  try {
    const d = await apiFetch("/api/telemetry");
    if (state.disconnected) {
      state.disconnected = false;
      $("disconnectedBanner").classList.add("hidden");
      $("sidebarDot").className = "status-dot ok";
      toast("Reconnected to DIABLO service", "ok");
    }
    state.connFailures = 0;

    $("sidebarOsTag").textContent = d.os_label || "Windows";
    $("sidebarHostTag").textContent = d.hostname || "Windows Operator";
    $("sidebarModelTag").textContent = d.model ? `${d.engine} · ${d.model}` : "Local Mode";
    const privNote = $("aiPrivacyNote");
    if (privNote && d.model) {
      privNote.textContent = `Natural-language prompts are sent to ${d.engine} (${d.model}) · Local tabs and /system, /disks, /secposture stay on this PC`;
    }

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

    if (d.history && d.history.length) renderTrendChart(d.history);
    setSpeakingUi(Boolean(d.speaking));
  } catch {
    state.connFailures += 1;
    if (state.connFailures >= 2 && !state.disconnected) {
      state.disconnected = true;
      $("disconnectedBanner").classList.remove("hidden");
      $("sidebarDot").className = "status-dot err";
      $("sidebarOsTag").textContent = "Disconnected";
    }
  }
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
      state.secCache = await apiFetch("/api/security/overview");
    } catch {}
  }
  const secBox = $("ovSecuritySummary");
  secBox.replaceChildren();
  const sp = state.secCache && state.secCache.structured && state.secCache.structured.posture;
  if (sp && sp.ok) {
    const mp = sp.defender || {};
    const fw = sp.firewall || [];
    const fwOn = fw.filter((p) => p.enabled).length;
    const summaryRows = [
      ["Defender Real-Time", mp.available ? (mp.realtime_protection ? "Protected" : "Disabled") : "Unavailable", mp.available && mp.realtime_protection ? "ok" : "warn"],
      ["Tamper Protection", mp.available ? (mp.tamper_protection ? "On" : "Off") : "Unknown", mp.available && mp.tamper_protection ? "ok" : "warn"],
      ["Firewall Profiles", fw.length ? `${fwOn}/${fw.length} Active` : "Unchecked", fw.length && fwOn === fw.length ? "ok" : "warn"],
      ["User Account Control", sp.uac_enabled === true ? "Enabled" : sp.uac_enabled === false ? "Disabled" : "Unknown", sp.uac_enabled === true ? "ok" : "warn"],
    ];
    summaryRows.forEach(([label, status, tone]) => {
      const r = el("div", "list-row");
      r.appendChild(el("span", "", label));
      r.appendChild(el("span", `badge ${tone}`, status));
      secBox.appendChild(r);
    });
  } else {
    secBox.appendChild(el("div", "empty-note", "Open Security Centre to inspect Defender, Firewall, and UAC."));
  }
}

// ==================== SECURITY CENTRE (STRUCTURED + EXPANDABLE TECHNICAL OUTPUT) ====================
function addSecRow(container, title, subtitle, badgeText, badgeTone) {
  const row = el("div", "list-row");
  const left = el("div");
  left.appendChild(el("strong", "", title));
  if (subtitle) left.appendChild(el("small", "", subtitle));
  row.appendChild(left);
  row.appendChild(el("span", `badge ${badgeTone}`, badgeText));
  container.appendChild(row);
}

function renderPostureStructured(container, data) {
  container.replaceChildren();
  if (!data || !data.ok) {
    $("secPanelBadge").className = "badge warn";
    $("secPanelBadge").textContent = "Unavailable";
    container.appendChild(el("div", "empty-note", (data && data.error) || "Could not read security posture."));
    return;
  }

  let warnings = 0;
  const mp = data.defender || {};
  container.appendChild(el("div", "sec-group-label", "Microsoft Defender"));
  if (mp.available) {
    addSecRow(container, "Antivirus Engine", "Primary endpoint malware engine", mp.antivirus_enabled ? "Enabled" : "Disabled", mp.antivirus_enabled ? "ok" : "danger");
    addSecRow(container, "Real-Time Protection", "Active file and process monitoring", mp.realtime_protection ? "Protected" : "Disabled", mp.realtime_protection ? "ok" : "danger");
    addSecRow(container, "Tamper Protection", "Prevents unauthorized apps from disabling Defender", mp.tamper_protection ? "On" : "Off", mp.tamper_protection ? "ok" : "warn");
    if (!mp.realtime_protection || !mp.antivirus_enabled) warnings += 1;
    if (!mp.tamper_protection) {
      warnings += 1;
      container.appendChild(el("p", "sec-warn-note", "Warning: Tamper Protection is OFF. Enable it in Windows Security → Virus & threat protection settings to prevent scripts from disabling Defender."));
    }
    const sigAge = Number(mp.signature_age_days);
    const scanAge = Number(mp.last_quick_scan_age_days);
    addSecRow(container, "Threat Signatures", "Days since latest security intelligence update", `${sigAge} day(s) old`, sigAge <= 3 ? "ok" : "warn");
    addSecRow(container, "Last Quick Scan", "Days since the last completed Defender quick scan", scanAge >= 0 && scanAge < 1000 ? `${scanAge} day(s) ago` : "Not recently recorded", scanAge >= 0 && scanAge <= 14 ? "ok" : "warn");
  } else {
    warnings += 1;
    addSecRow(container, "Defender Status", mp.error || "Third-party antivirus or restricted query", "Unchecked", "warn");
  }

  container.appendChild(el("div", "sec-group-label", "Windows Firewall Profiles"));
  const fw = data.firewall || [];
  if (fw.length) {
    fw.forEach((p) => {
      if (!p.enabled) warnings += 1;
      addSecRow(container, `${p.name} Profile`, `Default inbound policy: ${p.default_inbound || "Unknown"}`, p.enabled ? "Active" : "Disabled", p.enabled ? "ok" : "danger");
    });
  } else {
    warnings += 1;
    addSecRow(container, "Firewall Profiles", "Unable to query profile status", "Unchecked", "warn");
  }

  container.appendChild(el("div", "sec-group-label", "Privilege Boundaries"));
  if (data.uac_enabled === true) {
    addSecRow(container, "User Account Control (UAC)", "Prompts before administrative elevation", "Enabled", "ok");
  } else if (data.uac_enabled === false) {
    warnings += 1;
    addSecRow(container, "User Account Control (UAC)", "Administrative elevation prompts are turned off", "Disabled", "danger");
  } else {
    warnings += 1;
    addSecRow(container, "User Account Control (UAC)", "Status could not be verified", "Unchecked", "warn");
  }

  $("secPanelBadge").className = `badge ${warnings ? "warn" : "ok"}`;
  $("secPanelBadge").textContent = warnings ? `${warnings} Attention Item(s)` : "All Checked OK";
}

function renderPortsStructured(container, data) {
  container.replaceChildren();
  if (!data || !data.ok) {
    $("secPanelBadge").className = "badge warn";
    $("secPanelBadge").textContent = "Unavailable";
    container.appendChild(el("div", "empty-note", (data && data.error) || "Unable to enumerate listening ports."));
    return;
  }
  $("secPanelBadge").className = `badge ${data.exposed_count > 0 ? "info" : "ok"} mono`;
  $("secPanelBadge").textContent = `${data.total} Total · ${data.exposed_count} Exposed`;

  const wrap = el("div", "table-wrap");
  const tbl = el("table", "data-table");
  tbl.innerHTML = "<thead><tr><th>Proto</th><th>Address</th><th class='num'>Port</th><th class='num'>PID</th><th>Scope</th><th>Process</th></tr></thead>";
  const tbody = document.createElement("tbody");
  (data.items || []).forEach((item) => {
    const tr = document.createElement("tr");
    tr.appendChild(el("td", "mono", item.proto));
    tr.appendChild(el("td", "mono", item.ip));
    tr.appendChild(el("td", "num", item.port));
    tr.appendChild(el("td", "num", item.pid));
    const scopeTd = document.createElement("td");
    scopeTd.appendChild(el("span", `badge ${item.exposed ? "warn" : "neutral"}`, item.exposed ? "Exposed" : "Local"));
    tr.appendChild(scopeTd);
    tr.appendChild(el("td", "", item.process));
    tbody.appendChild(tr);
  });
  tbl.appendChild(tbody);
  wrap.appendChild(tbl);
  container.appendChild(wrap);
}

function renderStartupStructured(container, data) {
  container.replaceChildren();
  if (!data || !data.ok) {
    $("secPanelBadge").className = "badge warn";
    $("secPanelBadge").textContent = "Unavailable";
    container.appendChild(el("div", "empty-note", (data && data.error) || "Startup audit unavailable."));
    return;
  }
  $("secPanelBadge").className = "badge neutral mono";
  $("secPanelBadge").textContent = `${data.total} Entry(s)`;
  if (!data.items || !data.items.length) {
    container.appendChild(el("div", "empty-note", "No startup entries detected in standard Run keys or Startup folders."));
    return;
  }
  data.items.forEach((it) => {
    const row = el("div", "list-row");
    const left = el("div");
    left.appendChild(el("strong", "", it.Name || "(Unnamed)"));
    left.appendChild(el("small", "mono", String(it.Value || "").slice(0, 110)));
    row.appendChild(left);
    row.appendChild(el("span", "badge neutral mono", it.Scope || "Run"));
    container.appendChild(row);
  });
}

async function loadAuditLogView() {
  $("secPanelTitle").textContent = "Security & Approval Audit Trail";
  $("secPanelBadge").className = "badge neutral";
  $("secPanelBadge").textContent = "Loading...";
  const body = $("secStructuredBody");
  body.replaceChildren(el("div", "empty-note", "Loading audit log..."));
  try {
    const data = await apiFetch("/api/audit-log?limit=40");
    const entries = data.entries || [];
    $("secPanelBadge").textContent = `${entries.length} Event(s)`;
    body.replaceChildren();
    if (!entries.length) {
      body.appendChild(el("div", "empty-note", "No security or approval events recorded yet."));
      $("secOutput").textContent = "No audit events recorded yet.";
      return;
    }
    const wrap = el("div", "table-wrap");
    const tbl = el("table", "data-table");
    tbl.innerHTML = "<thead><tr><th>Timestamp</th><th>Event</th><th>Details</th></tr></thead>";
    const tbody = document.createElement("tbody");
    entries.forEach((e) => {
      const tr = document.createElement("tr");
      tr.appendChild(el("td", "mono", e.ts));
      const evTd = document.createElement("td");
      const tone = e.event.includes("BLOCKED") || e.event.includes("ERROR") || e.event.includes("MISMATCH")
        ? "danger"
        : e.event.includes("GRANTED")
        ? "ok"
        : e.event.includes("DENIED")
        ? "warn"
        : "info";
      evTd.appendChild(el("span", `badge ${tone} mono`, e.event));
      tr.appendChild(evTd);
      const meta = Object.entries(e.detail || {}).map(([k, v]) => `${k}=${v}`).join("  ");
      tr.appendChild(el("td", "mono", meta));
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    wrap.appendChild(tbl);
    body.appendChild(wrap);
    $("secOutput").textContent = entries.map((e) => `${e.ts}  ${e.event}  ${JSON.stringify(e.detail)}`).join("\n");
  } catch (err) {
    body.replaceChildren(el("div", "empty-note", `Could not load audit log: ${err.message}`));
  }
}

function renderSecurityTab() {
  const isHash = state.secTab === "hash";
  $("secReportPanel").classList.toggle("hidden", isHash);
  $("secHashPanel").classList.toggle("hidden", !isHash);
  if (isHash) return;
  if (state.secTab === "audit") {
    loadAuditLogView();
    return;
  }

  const titles = {
    posture: "Windows Defender, Firewall & UAC",
    ports: "Listening TCP/UDP Ports",
    startup: "Startup Persistence Entries",
  };
  $("secPanelTitle").textContent = titles[state.secTab] || "Security Summary";
  if (!state.secCache) {
    $("secStructuredBody").replaceChildren(el("div", "empty-note", "Inspecting host security..."));
    $("secOutput").textContent = "Inspecting host security...";
    return;
  }

  $("secOutput").textContent = state.secCache[state.secTab] || "No technical output available.";
  const s = state.secCache.structured || {};
  if (state.secTab === "posture") renderPostureStructured($("secStructuredBody"), s.posture);
  else if (state.secTab === "ports") renderPortsStructured($("secStructuredBody"), s.ports);
  else if (state.secTab === "startup") renderStartupStructured($("secStructuredBody"), s.startup);
}

async function loadSecurity(force = false) {
  renderSecurityTab();
  if (state.secTab === "audit") return;
  if (state.secCache && !force) return;
  $("secPanelBadge").className = "badge info";
  $("secPanelBadge").textContent = "Inspecting...";
  try {
    state.secCache = await apiFetch(`/api/security/overview${force ? "?refresh=true" : ""}`);
    renderSecurityTab();
    if (force) toast("Security inspection updated", "ok");
  } catch (err) {
    $("secPanelBadge").className = "badge danger";
    $("secPanelBadge").textContent = "Error";
    renderErrorRecovery($("secStructuredBody"), "Could not complete Windows security check.", err.message, () => loadSecurity(true));
  }
}

function renderHashStructured(res) {
  const box = $("secHashResult");
  box.replaceChildren();
  const s = res.structured || {};
  if (!s.ok) {
    box.appendChild(el("div", "inline-error-banner", s.error || res.report || "Could not hash file."));
    $("secHashTechDetails").classList.add("hidden");
    return;
  }
  const rows = [
    ["File", s.file || ""],
    ["Size", s.size || ""],
    ["MD5", s.md5 || ""],
    ["SHA-1", s.sha1 || ""],
    ["SHA-256", s.sha256 || ""],
  ];
  rows.forEach(([k, v]) => {
    const r = el("div", "sec-hash-row");
    r.appendChild(el("strong", "", k));
    r.appendChild(el("span", "sec-hash-val", v));
    box.appendChild(r);
  });
  const actRow = el("div", "sec-hash-row");
  const copyBtn = el("button", "btn-secondary", "Copy SHA-256");
  copyBtn.type = "button";
  copyBtn.addEventListener("click", () => {
    navigator.clipboard?.writeText(s.sha256 || "");
    toast("SHA-256 copied to clipboard", "ok");
  });
  actRow.appendChild(copyBtn);
  if (s.vt_link) {
    const a = el("a", "btn-text", "Open VirusTotal Lookup ↗");
    a.href = s.vt_link;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    actRow.appendChild(a);
  }
  box.appendChild(actRow);
  $("secHashOutput").textContent = res.report || "";
  $("secHashTechDetails").classList.remove("hidden");
}

// ==================== SYSTEM MONITOR ====================
async function loadSystemDetails() {
  try {
    const data = await apiFetch("/api/system/details");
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

// ==================== FILE INTELLIGENCE (BREADCRUMBS, GRID/LIST, SORT, PREVIEW) ====================
function formatSize(bytes) {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fileTypeIcon(isDir, ext) {
  if (isDir) {
    return '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
  }
  const e = (ext || "").toLowerCase();
  if ([".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"].includes(e)) {
    return '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>';
  }
  if ([".py", ".js", ".ts", ".html", ".css", ".json", ".ps1", ".bat", ".sh", ".md"].includes(e)) {
    return '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>';
  }
  if ([".zip", ".rar", ".7z", ".tar", ".gz"].includes(e)) {
    return '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M21 8v13H3V8"/><path d="M1 3h22v5H1z"/><line x1="10" y1="12" x2="14" y2="12"/></svg>';
  }
  return '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>';
}

async function openPathInExplorer(pathStr) {
  try {
    await apiFetch("/api/open-path", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: pathStr }),
    });
    toast("Opened in File Explorer", "info");
  } catch (err) {
    toast(err.message, "err");
  }
}

async function showFilePreview(item) {
  state.selectedFilePath = item.path;
  document.querySelectorAll(".file-tile").forEach((n) => n.classList.toggle("selected", n.dataset.path === item.path));
  const pane = $("filePreviewPane");
  pane.classList.remove("hidden");
  $("previewFileName").textContent = item.name;
  $("previewMeta").replaceChildren(el("div", "", "Loading metadata..."));
  $("previewContent").replaceChildren();
  $("previewActions").replaceChildren();

  try {
    const info = await apiFetch(`/api/files/preview?path=${encodeURIComponent(item.path)}`);
    const meta = $("previewMeta");
    meta.replaceChildren();
    meta.appendChild(el("div", "", `Type: ${info.is_dir ? "Folder" : (info.ext || "File").toUpperCase()}`));
    meta.appendChild(el("div", "mono", info.is_dir ? `Items: ${info.child_count ?? 0}` : `Size: ${formatSize(info.size_bytes) || "0 B"}`));
    meta.appendChild(el("div", "mono", `Modified: ${info.modified || "--"}`));

    const content = $("previewContent");
    content.replaceChildren();
    if (info.preview_type === "image" && info.image_url) {
      const img = document.createElement("img");
      img.src = info.image_url;
      img.alt = info.name;
      content.appendChild(img);
    } else if (info.preview_type === "text" || info.preview_type === "protected") {
      content.appendChild(el("pre", "", info.text_snippet || "(Empty file)"));
    } else {
      content.appendChild(el("div", "empty-note", info.is_dir ? "Double-click folder or click Open Folder below to browse contents." : "Binary file — preview not available."));
    }

    const acts = $("previewActions");
    acts.replaceChildren();
    if (info.is_dir) {
      const enterBtn = el("button", "btn-primary", "Open Folder");
      enterBtn.type = "button";
      enterBtn.addEventListener("click", () => {
        state.fileSubpath = item.subpath;
        pane.classList.add("hidden");
        loadFiles();
      });
      acts.appendChild(enterBtn);
    }
    const expBtn = el("button", "btn-secondary", "Explorer");
    expBtn.type = "button";
    expBtn.addEventListener("click", () => openPathInExplorer(info.path));
    acts.appendChild(expBtn);

    if (!info.is_dir) {
      const hashBtn = el("button", "btn-secondary", "Hash File");
      hashBtn.type = "button";
      hashBtn.addEventListener("click", async () => {
        switchView("security");
        state.secTab = "hash";
        document.querySelectorAll(".seg-btn").forEach((b) => {
          const a = b.dataset.secTab === "hash";
          b.classList.toggle("active", a);
          b.setAttribute("aria-selected", String(a));
        });
        renderSecurityTab();
        $("secHashInput").value = info.path;
        const r = await apiFetch("/api/security/hash", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: info.path }),
        });
        renderHashStructured(r);
      });
      acts.appendChild(hashBtn);
    }

    const copyBtn = el("button", "btn-text", "Copy Path");
    copyBtn.type = "button";
    copyBtn.addEventListener("click", () => {
      navigator.clipboard?.writeText(info.path);
      toast("Path copied", "ok");
    });
    acts.appendChild(copyBtn);
  } catch (err) {
    $("previewMeta").replaceChildren(el("div", "inline-error-banner", err.message));
  }
}

async function loadFiles() {
  const q = ($("filesSearch").value || "").trim();
  const grid = $("filesGrid");
  grid.classList.toggle("list-mode", state.fileViewMode === "list");
  try {
    const url = `/api/files?location=${encodeURIComponent(state.fileLocation)}&subpath=${encodeURIComponent(state.fileSubpath)}&q=${encodeURIComponent(q)}&sort=${encodeURIComponent(state.fileSort)}`;
    const data = await apiFetch(url);
    $("filesPathSub").textContent = data.path;

    const bc = $("filesBreadcrumbs");
    bc.replaceChildren();
    (data.breadcrumbs || []).forEach((crumb, idx, arr) => {
      const btn = el("button", `crumb-btn${idx === arr.length - 1 ? " current" : ""}`, crumb.label);
      btn.type = "button";
      btn.addEventListener("click", () => {
        state.fileSubpath = crumb.subpath;
        $("filePreviewPane").classList.add("hidden");
        loadFiles();
      });
      bc.appendChild(btn);
      if (idx < arr.length - 1) bc.appendChild(el("span", "crumb-sep", "›"));
    });

    grid.replaceChildren();
    if (!data.items.length) {
      grid.appendChild(el("div", "empty-note", "No matching items in this folder."));
      return;
    }
    data.items.forEach((item) => {
      const tile = el("button", `file-tile${state.selectedFilePath === item.path ? " selected" : ""}`);
      tile.type = "button";
      tile.dataset.path = item.path;
      const ic = el("span");
      ic.innerHTML = fileTypeIcon(item.is_dir, item.ext);
      const meta = el("div", "ft-meta");
      meta.appendChild(el("span", "ft-name", item.name));
      if (state.fileViewMode === "grid") {
        meta.appendChild(el("small", "mono", item.is_dir ? "Folder" : formatSize(item.size_bytes)));
      }
      tile.appendChild(ic);
      tile.appendChild(meta);
      if (state.fileViewMode === "list") {
        const right = el("div", "ft-right");
        right.appendChild(el("span", "", item.is_dir ? "Folder" : formatSize(item.size_bytes) || "0 B"));
        right.appendChild(el("span", "", item.modified || ""));
        tile.appendChild(right);
      }
      tile.addEventListener("click", () => showFilePreview(item));
      tile.addEventListener("dblclick", () => {
        if (item.is_dir) {
          state.fileSubpath = item.subpath;
          $("filePreviewPane").classList.add("hidden");
          loadFiles();
        } else {
          openPathInExplorer(item.path);
        }
      });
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
    const res = await apiFetch("/api/files/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: `${op}:${loc}` }),
    });
    $("filesReportText").textContent = res.report || "Completed.";
  } catch (err) {
    $("filesReportText").textContent = `Analysis failed: ${err.message}`;
  }
}

// ==================== APPLICATIONS ====================
async function loadApps() {
  const q = ($("appsSearch").value || "").trim();
  try {
    const data = await apiFetch(`/api/apps?q=${encodeURIComponent(q)}`);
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
          try {
            const r = await apiFetch("/api/apps/close-request", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ name: w.title }),
            });
            if (r.pending_approval) openApprovalModal(r.pending_approval, () => loadApps());
          } catch (err) {
            toast(err.message, "err");
          }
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
          try {
            const r = await apiFetch("/api/apps/open", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ name }),
            });
            toast(r.message || `Launched ${name}`, "ok");
          } catch (err) {
            toast(err.message, "err");
          }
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
    const data = await apiFetch(`/api/disks${force ? "?refresh=true" : ""}`);
    const wrap = $("disksCards");
    wrap.replaceChildren();
    if (!data.disks || !data.disks.length) {
      const p = el("div", "panel");
      p.appendChild(el("div", "empty-note", "No disk topology available."));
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
    const data = await apiFetch("/api/screen/info");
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

// ==================== APPROVAL SUMMARY & MODAL ====================
function renderApprovalPreview(container, approval) {
  container.replaceChildren();
  const pv = approval.preview || {};
  if (pv.summary) container.appendChild(el("div", "", pv.summary));
  if (pv.items && pv.items.length) {
    const list = el("div", "preview-list");
    pv.items.forEach((it) => {
      const row = el("div", "preview-list-item");
      row.appendChild(el("span", "", `${it.source}  →  ${it.destination}`));
      list.appendChild(row);
    });
    container.appendChild(list);
    return;
  }
  const entries = Object.entries(approval.arguments || {}).filter(([, v]) => v !== "" && v !== null && v !== undefined);
  if (!entries.length && !pv.summary) {
    container.textContent = "Uses default parameters.";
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
  $("approvalModalDesc").textContent = `Explicit approval is required to run '${approval.tool_name}'.`;
  renderApprovalPreview($("approvalModalSummary"), approval);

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
  $("approvalApproveBtn").disabled = true;
  $("approvalDenyBtn").disabled = true;
  try {
    const res = await apiFetch("/api/approve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approval_id: approval.id, approved, typed_confirmation: typed }),
    });
    closeApprovalModal();
    toast(res.reply || (approved ? "Approved and completed" : "Action denied"), res.ok === false ? "err" : approved ? "ok" : "info");
    if (onDone) onDone(res);
  } catch (err) {
    toast(err.message, "err");
  } finally {
    $("approvalApproveBtn").disabled = false;
    $("approvalDenyBtn").disabled = false;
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

function appendMessage(role, content, timeStr, attachments = [], toolEvents = [], externalAi = null) {
  $("assistantEmpty").classList.add("hidden");
  $("chatFeed").classList.remove("hidden");

  const wrap = el("div", `msg ${role}`);
  const bubble = el("div", "msg-bubble");

  if (role === "assistant" && toolEvents && toolEvents.length) {
    const trace = el("div", "tool-trace");
    toolEvents.forEach((ev) => {
      const tone = ev.status === "failed" ? "danger" : ev.status === "denied" ? "warn" : "info";
      trace.appendChild(el("span", `badge ${tone} mono`, `${ev.name} · ${ev.status}`));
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
  const metaRow = el("div", "msg-meta");
  if (timeStr) metaRow.appendChild(el("span", "", timeStr));
  if (role === "assistant" && externalAi !== null && externalAi !== undefined) {
    metaRow.appendChild(el("span", "badge neutral", externalAi ? "External AI" : "Local Only"));
  }
  wrap.appendChild(metaRow);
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
  renderApprovalPreview(box, approval);
  card.appendChild(box);

  let phraseInput = null;
  if (approval.typed_phrase) {
    card.appendChild(el("div", "field-label", `Type "${approval.typed_phrase}" to confirm:`));
    phraseInput = el("input", "input");
    phraseInput.placeholder = approval.typed_phrase;
    phraseInput.style.width = "100%";
    card.appendChild(phraseInput);
  }

  const errBanner = el("div", "inline-error-banner hidden");
  card.appendChild(errBanner);

  const actions = el("div", "approval-inline-actions");
  const okBtn = el("button", "btn-primary", "Approve");
  const noBtn = el("button", "btn-danger", "Deny");
  okBtn.type = "button";
  noBtn.type = "button";

  async function decide(approved) {
    errBanner.classList.add("hidden");
    okBtn.disabled = true;
    noBtn.disabled = true;
    okBtn.textContent = approved ? "Running..." : "Approve";
    setExecState(approved ? "tool" : "completed", approved ? `Executing ${approval.tool_name}...` : "Cancelling action...");
    try {
      const data = await apiFetch("/api/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approval_id: approval.id,
          approved,
          typed_confirmation: phraseInput ? phraseInput.value : "",
        }),
      });
      wrap.remove();
      handleServerReply(data);
    } catch (err) {
      // Show ONE clean inline error message inside the card and allow Retry (unless expired 404)
      setExecState("failed", "Approval execution failed");
      errBanner.textContent = err.message;
      errBanner.classList.remove("hidden");
      if (err.status === 404) {
        okBtn.textContent = "Expired";
      } else {
        okBtn.disabled = false;
        noBtn.disabled = false;
        okBtn.textContent = "Retry Approve";
      }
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
    const failed = data.ok === false || data.reply.startsWith("Model error:") || data.reply.startsWith("Error:") || data.reply.startsWith("Tool execution error");
    setExecState(failed ? "failed" : "completed", failed ? "Operation failed" : "Completed");
    appendMessage("assistant", data.reply, data.time, data.attachments || [], data.tool_events || [], data.external_ai);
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
    const data = await apiFetch("/api/chat", {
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
    state.allChats = await apiFetch("/api/chats");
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
    const c = await apiFetch(`/api/chats/${encodeURIComponent(chatId)}`);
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
    await apiFetch("/api/voice/start", { method: "POST" });
    state.isRecording = true;
    state.micPollTimer = setInterval(async () => {
      if (!state.isRecording) return;
      try {
        const cur = await apiFetch("/api/voice/status");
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
    const data = await apiFetch("/api/voice/finish", { method: "POST" });
    await finishVoiceData(data);
  } catch {
    closeVoiceOverlay();
  }
}

// ==================== SETTINGS MEMORY ====================
async function loadMemory() {
  try {
    const data = await apiFetch("/api/memory");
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
      const res = await apiFetch(`/api/memory/${idx + 1}`, { method: "DELETE" });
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

// Overview & Reconnect
$("reconnectBtn").addEventListener("click", () => pollTelemetry());
$("ovMorningBriefBtn").addEventListener("click", () => sendMessage("/brief"));
$("ovAskAiBtn").addEventListener("click", () => switchView("assistant"));

// Security
$("secRefreshBtn").addEventListener("click", () => loadSecurity(true));
$("secFullAuditBtn").addEventListener("click", () => sendMessage("/secaudit"));
$("secHashForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const path = $("secHashInput").value.trim();
  if (!path) return;
  $("secHashSubmit").disabled = true;
  $("secHashResult").replaceChildren(el("div", "empty-note", "Computing cryptographic hashes..."));
  try {
    const res = await apiFetch("/api/security/hash", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    renderHashStructured(res);
  } catch (err) {
    $("secHashResult").replaceChildren(el("div", "inline-error-banner", err.message));
  } finally {
    $("secHashSubmit").disabled = false;
  }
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
    state.fileSubpath = "";
    state.selectedFilePath = null;
    $("filePreviewPane").classList.add("hidden");
    document.querySelectorAll(".sub-nav-btn[data-loc]").forEach((x) => x.classList.toggle("active", x === b));
    loadFiles();
  });
});
$("filesSearch").addEventListener("input", loadFiles);
$("filesSort").addEventListener("change", () => { state.fileSort = $("filesSort").value; loadFiles(); });
$("filesModeGrid").addEventListener("click", () => {
  state.fileViewMode = "grid";
  $("filesModeGrid").classList.add("active");
  $("filesModeList").classList.remove("active");
  loadFiles();
});
$("filesModeList").addEventListener("click", () => {
  state.fileViewMode = "list";
  $("filesModeList").classList.add("active");
  $("filesModeGrid").classList.remove("active");
  loadFiles();
});
$("previewCloseBtn").addEventListener("click", () => $("filePreviewPane").classList.add("hidden"));
$("filesOpenExplorerBtn").addEventListener("click", () => openPathInExplorer($("filesPathSub").textContent || state.fileLocation));
$("filesReportClose").addEventListener("click", () => $("filesReportBox").classList.add("hidden"));
$("filesOrganizeBtn").addEventListener("click", async () => {
  const loc = ["desktop", "downloads", "documents"].includes(state.fileLocation) ? state.fileLocation : "desktop";
  try {
    const r = await apiFetch("/api/files/organize-request", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: loc }),
    });
    if (r.pending_approval) openApprovalModal(r.pending_approval, () => loadFiles());
  } catch (err) {
    toast(err.message, "err");
  }
});
$("filesUndoBtn").addEventListener("click", async () => {
  try {
    const r = await apiFetch("/api/files/undo-request", { method: "POST" });
    if (r.pending_approval) openApprovalModal(r.pending_approval, () => loadFiles());
  } catch (err) {
    toast(err.message, "err");
  }
});

// Applications
$("appsRefreshBtn").addEventListener("click", loadApps);
$("appsSearch").addEventListener("input", loadApps);

// Disks
$("disksRefreshBtn").addEventListener("click", () => loadDisks(true));
$("disksOpenConsoleBtn").addEventListener("click", async () => {
  try {
    const r = await apiFetch("/api/disks/open-mgmt", { method: "POST" });
    toast(r.message || "Opened Disk Management", "info");
  } catch (err) {
    toast(err.message, "err");
  }
});
$("mergePlanForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const keep = $("mergeKeepInput").value.trim();
  const rem = $("mergeRemoveInput").value.trim();
  if (!keep || !rem) return;
  $("mergePlanOutput").classList.remove("hidden");
  $("mergePlanOutput").textContent = "Running read-only merge safety preflight...";
  try {
    const r = await apiFetch("/api/disks/plan-merge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keep_drive: keep, remove_drive: rem }),
    });
    $("mergePlanOutput").textContent = r.plan || "Done.";
  } catch (err) {
    $("mergePlanOutput").textContent = `Preflight failed: ${err.message}`;
  }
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
    const r = await apiFetch("/api/screen/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: $("screenVisionInput").value.trim() }),
    });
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
  await apiFetch("/api/chats", { method: "DELETE" });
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
$("themeSelect").addEventListener("change", () => applyTheme($("themeSelect").value));
$("voiceSelect").addEventListener("change", async () => {
  try {
    await apiFetch("/api/voice/profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ voice_key: $("voiceSelect").value }),
    });
    toast("Speech voice updated", "ok");
  } catch (err) {
    toast(err.message, "err");
  }
});
$("memoryForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const note = $("memoryInput").value.trim();
  if (note.length < 2) return;
  try {
    const res = await apiFetch("/api/memory", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note }),
    });
    $("memoryInput").value = "";
    renderMemoryList(res.items || []);
    toast("Preference saved to memory", "ok");
  } catch (err) {
    toast(err.message, "err");
  }
});

// Boot
const savedTheme = localStorage.getItem("diablo_apple_theme") || "dark";
applyTheme(savedTheme);
$("themeSelect").value = savedTheme;

const savedTts = localStorage.getItem("diablo_tts");
syncTtsUi(savedTts === null ? true : savedTts === "1");
syncSendButton();

loadOverview();
setInterval(pollTelemetry, 3000);
