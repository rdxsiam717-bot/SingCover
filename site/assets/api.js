/* Song Voice Swap — GitHub API layer.
   Reads work without a token (public repo). Control actions need a
   fine-grained PAT stored only in this browser's localStorage. */
const REPO = { owner: "rdxsiam717-bot", name: "song-voice-swap", branch: "main" };
const API = "https://api.github.com";
const WORKFLOWS = { convert: "convert-song.yml", addVoice: "add-voice.yml", manage: "manage-voices.yml" };

const token = () => localStorage.getItem("svs_token") || "";
const setToken = t => t ? localStorage.setItem("svs_token", t) : localStorage.removeItem("svs_token");

async function gh(path, opts = {}) {
  const headers = { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", ...(opts.headers || {}) };
  if (token()) headers.Authorization = "Bearer " + token();
  const res = await fetch(API + path, { ...opts, headers });
  if (!res.ok) {
    let msg = res.status + " " + res.statusText;
    try { const j = await res.json(); if (j.message) msg = j.message; } catch (e) {}
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

const repoPath = p => `/repos/${REPO.owner}/${REPO.name}${p}`;

async function getVoices() {
  try {
    const f = await gh(repoPath("/contents/voices/index.json?ref=" + REPO.branch));
    return JSON.parse(atob(f.content.replace(/\n/g, "")));
  } catch (e) { return []; }
}

async function getRuns(limit = 15) {
  const j = await gh(repoPath(`/actions/runs?per_page=${limit}`));
  return j.workflow_runs || [];
}

async function getRunArtifacts(runId) {
  const j = await gh(repoPath(`/actions/runs/${runId}/artifacts`));
  return j.artifacts || [];
}

async function getSecretNames() {
  if (!token()) return null;
  const j = await gh(repoPath("/actions/secrets"));
  return (j.secrets || []).map(s => s.name);
}

async function dispatch(workflowFile, inputs) {
  if (!token()) throw new Error("Connect your GitHub token in Settings first.");
  await gh(repoPath(`/actions/workflows/${workflowFile}/dispatches`), {
    method: "POST",
    body: JSON.stringify({ ref: REPO.branch, inputs })
  });
}

async function uploadFileToRepo(path, file, message) {
  if (!token()) throw new Error("Connect your GitHub token in Settings first.");
  const buf = await file.arrayBuffer();
  let binary = ""; const bytes = new Uint8Array(buf);
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  let sha;
  try { sha = (await gh(repoPath("/contents/" + path + "?ref=" + REPO.branch))).sha; } catch (e) {}
  await gh(repoPath("/contents/" + path), {
    method: "PUT",
    body: JSON.stringify({ message, content: btoa(binary), branch: REPO.branch, ...(sha ? { sha } : {}) })
  });
  return path;
}

async function downloadArtifact(artifactId, filename) {
  const res = await fetch(API + repoPath(`/actions/artifacts/${artifactId}/zip`), {
    headers: { Authorization: "Bearer " + token(), Accept: "application/vnd.github+json" }
  });
  if (!res.ok) throw new Error("Download failed: " + res.status);
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = filename || "converted-song.zip"; a.click();
  URL.revokeObjectURL(a.href);
}

function toast(msg, kind = "") {
  const box = document.getElementById("toasts");
  const el = document.createElement("div");
  el.className = "toast " + kind; el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; setTimeout(() => el.remove(), 350); }, 5200);
}

function runPill(run) {
  if (run.status !== "completed")
    return `<span class="pill amber"><span class="spin"></span>${run.status.replace("_", " ")}</span>`;
  if (run.conclusion === "success") return `<span class="pill green">success</span>`;
  if (run.conclusion === "cancelled") return `<span class="pill">cancelled</span>`;
  return `<span class="pill red">${run.conclusion || "failed"}</span>`;
}

function ago(iso) {
  const s = Math.max(1, Math.floor((Date.now() - new Date(iso)) / 1000));
  if (s < 60) return s + "s ago";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  return Math.floor(s / 86400) + "d ago";
}

function elapsed(run) {
  const start = new Date(run.run_started_at || run.created_at);
  const end = run.status === "completed" ? new Date(run.updated_at) : new Date();
  const s = Math.max(0, Math.floor((end - start) / 1000));
  const m = Math.floor(s / 60), h = Math.floor(m / 60);
  return h ? `${h}h ${m % 60}m` : m ? `${m}m ${s % 60}s` : `${s}s`;
}

/* Encrypted mode availability: secret must exist (checked live via API). */
async function refreshModeAvailability() {
  const opts = document.querySelectorAll("[data-mode-encrypted]");
  const notes = document.querySelectorAll("[data-mode-note]");
  let available = false, reason = "Connect your token in Settings to check the secret.";
  if (token()) {
    try {
      const names = await getSecretNames();
      available = names.includes("VOICE_PASSPHRASE");
      reason = available ? "" : "Set the VOICE_PASSPHRASE secret in repo Settings to unlock.";
    } catch (e) { reason = "Could not check secrets: " + e.message; }
  }
  opts.forEach(o => {
    o.disabled = !available;
    const lock = o.querySelector(".lock");
    if (lock) lock.textContent = available ? "" : "🔒 " + reason;
    if (!available && o.classList.contains("sel")) selectMode(o.closest(".mode-toggle"), "open");
  });
  notes.forEach(n => n.textContent = available ? "Encrypted mode is unlocked." : reason);
  return available;
}

function selectMode(toggle, mode) {
  if (!toggle) return;
  toggle.querySelectorAll(".mode-opt").forEach(o => o.classList.toggle("sel", o.dataset.mode === mode));
  toggle.dataset.value = mode;
}
function modeValue(id) {
  const t = document.getElementById(id);
  return t ? (t.dataset.value || "open") : "open";
}
function initModeToggle(id) {
  const t = document.getElementById(id);
  if (!t) return;
  t.dataset.value = "open";
  t.querySelectorAll(".mode-opt").forEach(o => o.addEventListener("click", () => {
    if (!o.disabled) selectMode(t, o.dataset.mode);
  }));
}

function paintConn() {
  const pill = document.getElementById("conn-pill");
  if (!pill) return;
  const on = !!token();
  pill.innerHTML = `<span class="dot ${on ? "on" : ""}"></span><span>${on ? "Token connected" : "Read-only"}</span>`;
}

function initDrop(zoneId, inputId, labelId) {
  const zone = document.getElementById(zoneId), input = document.getElementById(inputId);
  if (!zone || !input) return;
  const show = f => { if (f) document.getElementById(labelId).innerHTML = "<b>" + f.name + "</b> · " + (f.size / 1048576).toFixed(1) + " MB"; };
  input.addEventListener("change", () => show(input.files[0]));
  ["dragover", "dragenter"].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.remove("over"); }));
  zone.addEventListener("drop", e => { if (e.dataTransfer.files[0]) { input.files = e.dataTransfer.files; show(input.files[0]); } });
}

document.addEventListener("DOMContentLoaded", () => { paintConn(); });
