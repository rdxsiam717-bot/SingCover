/* Song Voice Swap — GitHub API layer.
   Reads work without a token (public repo). Control actions need a
   fine-grained PAT stored only in this browser's localStorage. */
const REPO = { owner: "rdxsiam717-bot", name: "SingCover", branch: "main" };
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

/* ---------- Cinematic helpers ---------- */
function initReveals() {
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { threshold: .12 });
  document.querySelectorAll(".reveal").forEach(el => io.observe(el));
}
function initHeroWave(canvasId) {
  const c = document.getElementById(canvasId); if (!c) return;
  const ctx = c.getContext("2d"); let t = 0;
  function size() { const r = c.getBoundingClientRect(); c.width = r.width * devicePixelRatio; c.height = r.height * devicePixelRatio; }
  size(); addEventListener("resize", size);
  (function frame() {
    t += .016; const W = c.width, H = c.height; ctx.clearRect(0, 0, W, H);
    const bars = 72, bw = W / bars;
    for (let i = 0; i < bars; i++) {
      const x = i / bars;
      const env = Math.sin(x * Math.PI) ** 1.4;
      const h = (Math.abs(Math.sin(i * .55 + t * 2.1)) * .55 + Math.abs(Math.sin(i * .21 - t * 1.3)) * .3 + .12) * env * H * .92;
      const g = ctx.createLinearGradient(0, H / 2 - h / 2, 0, H / 2 + h / 2);
      g.addColorStop(0, "#f7e08b"); g.addColorStop(.5, "#d9a441"); g.addColorStop(1, "#8a5a12");
      ctx.fillStyle = g;
      const w = Math.max(2, bw * .52), bx = i * bw + (bw - w) / 2, by = H / 2 - h / 2;
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(bx, by, w, h, w / 2); else ctx.rect(bx, by, w, h);
      ctx.fill();
    }
    requestAnimationFrame(frame);
  })();
}

/* ---------- OpenSSL-compatible encryption (AES-256-CBC, PBKDF2 200k, Salted__) ---------- */
async function encryptOpenSSL(arrayBuffer, passphrase) {
  const enc = new TextEncoder();
  const salt = crypto.getRandomValues(new Uint8Array(8));
  const keyMaterial = await crypto.subtle.importKey("raw", enc.encode(passphrase), "PBKDF2", false, ["deriveBits"]);
  const bits = new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", salt, iterations: 200000, hash: "SHA-256" }, keyMaterial, 384));
  const key = await crypto.subtle.importKey("raw", bits.slice(0, 32), { name: "AES-CBC" }, false, ["encrypt"]);
  const cipher = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-CBC", iv: bits.slice(32, 48) }, key, arrayBuffer));
  const out = new Uint8Array(16 + cipher.length);
  out.set(enc.encode("Salted__"), 0); out.set(salt, 8); out.set(cipher, 16);
  return out.buffer;
}
function bufferToBase64(buf) {
  const bytes = new Uint8Array(buf); let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}
async function uploadBytesToRepo(path, arrayBuffer, message) {
  let sha;
  try { const cur = await gh(`/repos/${REPO.owner}/${REPO.name}/contents/${path}?ref=${REPO.branch}`); sha = cur.sha; } catch (e) { /* new file */ }
  return gh(`/repos/${REPO.owner}/${REPO.name}/contents/${path}`, {
    method: "PUT",
    body: JSON.stringify({ message, content: bufferToBase64(arrayBuffer), branch: REPO.branch, ...(sha ? { sha } : {}) })
  });
}

/* ---------- WAV encode + recording merge (mic studio) ---------- */
function encodeWav(samples, sampleRate) {
  const n = samples.length, buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
  const wstr = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  wstr(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); wstr(8, "WAVEfmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, sampleRate, true); v.setUint32(28, sampleRate * 2, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true); wstr(36, "data"); v.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) { const s = Math.max(-1, Math.min(1, samples[i])); v.setInt16(44 + i * 2, s * 32767, true); }
  return buf;
}
async function mergeRecordings(blobs, targetRate = 44100, gapSec = .45) {
  const AC = new (window.AudioContext || window.webkitAudioContext)();
  const parts = [];
  for (const b of blobs) {
    const ab = await b.arrayBuffer();
    const decoded = await AC.decodeAudioData(ab);
    const off = new OfflineAudioContext(1, Math.ceil(decoded.duration * targetRate), targetRate);
    const src = off.createBufferSource(); src.buffer = decoded; src.connect(off.destination); src.start();
    const rendered = await off.startRendering();
    parts.push(rendered.getChannelData(0));
  }
  await AC.close();
  const gap = new Float32Array(Math.round(gapSec * targetRate));
  const total = parts.reduce((a, p) => a + p.length, 0) + gap.length * Math.max(0, parts.length - 1);
  const merged = new Float32Array(total); let o = 0;
  parts.forEach((p, i) => { merged.set(p, o); o += p.length; if (i < parts.length - 1) { merged.set(gap, o); o += gap.length; } });
  return encodeWav(merged, targetRate);
}

/* ---------- Run rows + live watcher ---------- */
function runRow(run) {
  const title = run.display_title || run.name || "Run";
  const when = run.status === "completed" ? ago(run.updated_at) : elapsed(run);
  return `<div class="run-row">
    <div class="run-main"><div class="run-title">${title}</div>
    <div class="run-meta">${run.name || ""} · #${run.run_number} · ${when}</div></div>
    ${runPill(run)}
    <a class="btn small ghost" href="${run.html_url}" target="_blank" rel="noopener">Open</a>
  </div>`;
}
function watchLatestRun(elId, workflowFile) {
  const el = document.getElementById(elId); if (!el) return;
  el.innerHTML = `<div class="skel"></div>`;
  let tries = 0;
  const tick = async () => {
    try {
      const runs = await getRuns(10);
      const run = runs.find(r => (r.path || "").includes(workflowFile)) || runs[0];
      if (!run) { el.innerHTML = `<div class="empty">Waiting for the run to appear…</div>`; }
      else {
        let extra = "";
        if (run.status === "completed" && run.conclusion === "success") {
          const arts = await getRunArtifacts(run.id).catch(() => []);
          extra = arts.map(a => `<button class="btn small" style="margin-top:8px" onclick="downloadArtifact(${a.id},'${a.name.replace(/'/g, "")}')">Download ${a.name}</button>`).join(" ");
        }
        el.innerHTML = runRow(run) + extra;
        if (run.status === "completed") return;
      }
    } catch (e) { el.innerHTML = `<div class="empty">${e.message}</div>`; }
    if (++tries < 90) setTimeout(tick, 8000);
  };
  tick();
}
