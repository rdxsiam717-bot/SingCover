/* Song Voice Swap — GitHub API layer.
   Reads work without a token (public repo). Control actions need a
   fine-grained PAT stored only in this browser's localStorage. */
const DEMO_REPO = { owner: "rdxsiam717-bot", name: "SingCover", branch: "main" };
function _loadRepo() {
  try {
    const raw = localStorage.getItem("svs_repo");
    if (raw) { const r = JSON.parse(raw); if (r.owner && r.name) return { owner: r.owner, name: r.name, branch: r.branch || "main", own: true }; }
  } catch (e) {}
  return { ...DEMO_REPO, own: false };
}
const REPO = _loadRepo();
const isOwnWorkspace = () => !!REPO.own;
function setRepoConfig(owner, name) {
  localStorage.setItem("svs_repo", JSON.stringify({ owner: owner.trim(), name: name.trim(), branch: "main" }));
  location.reload();
}
function clearRepoConfig() { localStorage.removeItem("svs_repo"); location.reload(); }
async function checkWorkspace(owner, name) {
  const base = `/repos/${owner}/${name}`;
  const repo = await gh(base);
  const wf = await gh(base + "/actions/workflows?per_page=50");
  const files = (wf.workflows || []).map(w => w.path.split("/").pop());
  const need = ["convert-song.yml", "add-voice.yml", "manage-voices.yml", "narrate.yml"];
  return { repo, missing: need.filter(n => !files.includes(n)) };
}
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


/* ---------- Result player: unzip artifact in-browser, play + download ---------- */
async function _inflateRaw(bytes) {
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}
async function unzipEntries(arrayBuffer) {
  const buf = new Uint8Array(arrayBuffer);
  const dv = new DataView(arrayBuffer);
  let eocd = -1;
  for (let i = buf.length - 22; i >= 0 && i >= buf.length - 66000; i--) {
    if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error("Result file could not be read.");
  const count = dv.getUint16(eocd + 10, true);
  let off = dv.getUint32(eocd + 16, true);
  const entries = [];
  const dec = new TextDecoder();
  for (let n = 0; n < count; n++) {
    if (dv.getUint32(off, true) !== 0x02014b50) break;
    const method = dv.getUint16(off + 10, true);
    const compSize = dv.getUint32(off + 20, true);
    const nameLen = dv.getUint16(off + 28, true);
    const extraLen = dv.getUint16(off + 30, true);
    const commentLen = dv.getUint16(off + 32, true);
    const localOff = dv.getUint32(off + 42, true);
    const name = dec.decode(buf.subarray(off + 46, off + 46 + nameLen));
    const lNameLen = dv.getUint16(localOff + 26, true);
    const lExtraLen = dv.getUint16(localOff + 28, true);
    const dataStart = localOff + 30 + lNameLen + lExtraLen;
    const comp = buf.subarray(dataStart, dataStart + compSize);
    let data;
    if (method === 0) data = comp.slice();
    else if (method === 8) data = await _inflateRaw(comp);
    else throw new Error("Unsupported result compression.");
    entries.push({ name, data });
    off += 46 + nameLen + extraLen + commentLen;
  }
  return entries;
}
async function fetchResultAudio(runId) {
  const arts = await getRunArtifacts(runId);
  if (!arts.length) throw new Error("This result has expired (GitHub keeps results for 90 days).");
  const res = await fetch(API + repoPath(`/actions/artifacts/${arts[0].id}/zip`), {
    headers: { Authorization: "Bearer " + token(), Accept: "application/vnd.github+json" }
  });
  if (!res.ok) throw new Error("Result fetch failed: " + res.status);
  const entries = await unzipEntries(await res.arrayBuffer());
  const audio = entries.filter(e => /\.(mp3|wav)$/i.test(e.name));
  const sealed = entries.filter(e => /\.enc$/i.test(e.name));
  if (!audio.length) {
    if (sealed.length) throw new Error("This result is sealed (encrypted). Download the .enc file and open it in the decrypt panel on the Runs page.");
    throw new Error("No audio found in this result.");
  }
  let engineUsed = null;
  const q = entries.find(e => /quality\.json$/i.test(e.name));
  if (q) { try { engineUsed = JSON.parse(new TextDecoder().decode(q.data)).engine_used || null; } catch (e) {} }
  const pick = audio.find(e => /\.mp3$/i.test(e.name)) || audio[0];
  const type = /\.mp3$/i.test(pick.name) ? "audio/mpeg" : "audio/wav";
  const blob = new Blob([pick.data], { type });
  const wav = audio.find(e => /\.wav$/i.test(e.name));
  return {
    url: URL.createObjectURL(blob), name: pick.name.split("/").pop(), size: pick.data.length,
    wavUrl: wav ? URL.createObjectURL(new Blob([wav.data], { type: "audio/wav" })) : null,
    wavName: wav ? wav.name.split("/").pop() : null,
    artifactId: arts[0].id, artifactName: arts[0].name, engineUsed
  };
}
function voiceDemoUrl(v) {
  return `https://raw.githubusercontent.com/${REPO.owner}/${REPO.name}/${REPO.branch}/voices/${v.slug}/demo.mp3`;
}
function demoPlayerHtml(v) {
  if (!v || v.encrypted || !v.demo) return "";
  return `<audio controls preload="none" src="${voiceDemoUrl(v)}" style="width:100%;margin-top:10px"></audio>
    <p style="color:var(--muted);font-size:.8rem;margin-top:4px">${v.name} demo · ${Math.round(v.demo_seconds || 12)} seconds</p>`;
}
async function renderResultPlayer(container, runId) {
  container.innerHTML = '<div class="skel"></div><p style="color:var(--muted);font-size:.86rem;margin-top:8px">Fetching your audio…</p>';
  try {
    const r = await fetchResultAudio(runId);
    container.innerHTML = `
      <audio controls preload="metadata" src="${r.url}" style="width:100%;margin-top:6px"></audio>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:center">
        <a class="btn small" href="${r.url}" download="${r.name}">Download ${r.name.endsWith(".mp3") ? "MP3" : "audio"}</a>
        ${r.wavUrl ? `<a class="btn small ghost" href="${r.wavUrl}" download="${r.wavName}">Download WAV</a>` : ""}
        <span style="color:var(--muted);font-size:.82rem">${r.name} · ${(r.size / 1048576).toFixed(1)} MB${r.engineUsed ? ` · Engine: ${r.engineUsed}` : ""}</span>
      </div>`;
  } catch (e) {
    container.innerHTML = `<p style="color:var(--rose);font-size:.88rem">${e.message}</p>`;
  }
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
      reason = available ? "" : "Set the VOICE_PASSPHRASE secret in Settings to unlock.";
    } catch (e) { reason = "Could not check secrets: " + e.message; }
  }
  opts.forEach(o => {
    o.disabled = !available;
    const lock = o.querySelector(".lock");
    if (lock) lock.textContent = available ? "" : "🔒 " + reason;
    if (!available && o.classList.contains("sel")) selectMode(o.closest(".mode-toggle"), "open");
  });
  notes.forEach(n => n.textContent = available ? "Encrypted mode is unlocked — sealed results open only with your passphrase. Open stays the default for ready-to-play files." : reason);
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
  const ws = isOwnWorkspace() ? REPO.owner + "/" + REPO.name : "Demo studio";
  pill.innerHTML = `<span class="dot ${on ? "on" : ""}"></span><span>${on ? "Token connected" : "Read-only"} · ${ws}</span>`;
  pill.title = isOwnWorkspace() ? "Your own workspace: " + ws : "Public demo studio. Connect your own workspace in Settings.";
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

/* One sound at a time: starting any player (demo or result) immediately
   pauses every other audio element on the page. */
function initSinglePlayback() {
  document.addEventListener("play", (e) => {
    const el = e.target;
    if (!el || el.tagName !== "AUDIO") return;
    document.querySelectorAll("audio").forEach((a) => {
      if (a !== el && !a.paused) a.pause();
    });
  }, true);
}
window.initSinglePlayback = initSinglePlayback;

document.addEventListener("DOMContentLoaded", () => {
  initSinglePlayback(); paintConn(); });

/* ---------- Cinematic helpers ---------- */
function initReveals() {
  if (window.__revealsInit) return;
  window.__revealsInit = true;
  document.querySelectorAll(".reveal").forEach((el, i) => {
    const sibs = el.parentElement ? [...el.parentElement.querySelectorAll(":scope > .reveal")] : [el];
    el.style.setProperty("--d", Math.min(240, Math.max(0, sibs.indexOf(el)) * 80) + "ms");
  });
  const els = document.querySelectorAll(".reveal");
  if (!("IntersectionObserver" in window)) { els.forEach(el => el.classList.add("in")); return; }
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { threshold: 0, rootMargin: "0px 0px -6% 0px" });
  els.forEach(el => io.observe(el));
  // Safety net: anything already in view must never stay invisible.
  // (The Narrate page once shipped without an initReveals call and rendered
  // blank; reveals now auto-init below and re-check on scroll + timers.)
  const revealVisible = () => els.forEach(el => { if (!el.classList.contains("in") && el.getBoundingClientRect().top < innerHeight * 0.98) el.classList.add("in"); });
  requestAnimationFrame(revealVisible);
  setTimeout(revealVisible, 350);
  setTimeout(revealVisible, 1200);
  let ticking = false;
  addEventListener("scroll", () => { if (!ticking) { ticking = true; requestAnimationFrame(() => { revealVisible(); ticking = false; }); } }, { passive: true });
  // Last resort: after 3s nothing may remain invisible, observer or not.
  setTimeout(() => els.forEach(el => el.classList.add("in")), 3000);
}
/* One sound at a time: starting any player (demo or result) immediately
   pauses every other audio element on the page. */
function initSinglePlayback() {
  document.addEventListener("play", (e) => {
    const el = e.target;
    if (!el || el.tagName !== "AUDIO") return;
    document.querySelectorAll("audio").forEach((a) => {
      if (a !== el && !a.paused) a.pause();
    });
  }, true);
}
window.initSinglePlayback = initSinglePlayback;

document.addEventListener("DOMContentLoaded", () => {
  initSinglePlayback(); try { initReveals(); } catch (e) {} });
function initHeroWave(canvasId) {
  const c = document.getElementById(canvasId); if (!c) return;
  const ctx = c.getContext("2d"); if (!ctx) return; let t = 0;
  const dpr = Math.min(window.matchMedia && window.matchMedia('(pointer: coarse)').matches ? 1 : 1.5, devicePixelRatio || 1);
  function size() { const r = c.getBoundingClientRect(); c.width = r.width * dpr; c.height = r.height * dpr; }
  size(); addEventListener("resize", size);
  let visible = true;
  if ("IntersectionObserver" in window) new IntersectionObserver(es => es.forEach(e => visible = e.isIntersecting)).observe(c);
  (function frame() {
    requestAnimationFrame(frame);
    if (!visible || document.hidden || document.body.classList.contains("scrolling")) return;
    t += .016; const W = c.width, H = c.height; ctx.clearRect(0, 0, W, H);
    // drifting gold sparkles
    for (let i = 0; i < 42; i++) {
      const sx = ((i * 137.5 + t * (6 + i % 5)) % (W + 40)) - 20;
      const sy = H * (0.5 + 0.42 * Math.sin(i * 2.3 + t * .7)) + Math.sin(t * 2 + i) * 4;
      const tw = .25 + .55 * Math.abs(Math.sin(t * 1.6 + i * 1.7));
      ctx.fillStyle = i % 5 === 0 ? `rgba(177,140,255,${tw})` : `rgba(246,212,126,${tw})`;
      ctx.beginPath(); ctx.arc(sx, sy, (i % 3) + 1, 0, 7); ctx.fill();
    }
    const bars = 56, bw = W / bars;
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


/* ---------- Run control + in-browser decrypt ---------- */
async function rerunRun(runId) {
  if (!token()) throw new Error("Connect your GitHub token in Settings first.");
  await gh(repoPath(`/actions/runs/${runId}/rerun`), { method: "POST" });
}
async function cancelRun(runId) {
  if (!token()) throw new Error("Connect your GitHub token in Settings first.");
  await gh(repoPath(`/actions/runs/${runId}/cancel`), { method: "POST" });
}
async function decryptOpenSSL(arrayBuffer, passphrase) {
  const bytes = new Uint8Array(arrayBuffer);
  const magic = new TextDecoder().decode(bytes.slice(0, 8));
  if (magic !== "Salted__") throw new Error("This is not a SingCover sealed file.");
  const salt = bytes.slice(8, 16), cipher = bytes.slice(16);
  const keyMaterial = await crypto.subtle.importKey("raw", new TextEncoder().encode(passphrase), "PBKDF2", false, ["deriveBits"]);
  const bits = new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", salt, iterations: 200000, hash: "SHA-256" }, keyMaterial, 384));
  const key = await crypto.subtle.importKey("raw", bits.slice(0, 32), { name: "AES-CBC" }, false, ["decrypt"]);
  try { return await crypto.subtle.decrypt({ name: "AES-CBC", iv: bits.slice(32, 48) }, key, cipher); }
  catch (e) { throw new Error("Could not open it. Check the passphrase."); }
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

/* ---------- Real-time task progress ----------
   GitHub reports each job step's state and timestamps. Progress is the
   weighted share of finished steps, with the running step interpolated
   by elapsed time against its typical duration (capped below 100% of
   that step), so the percentage moves smoothly and honestly. */
const STEP_RULES = [
  [/run pipeline/i, 60, 1500, "Converting the voice"],
  [/create narration/i, 60, 900, "Performing the narration"],
  [/build voice profile/i, 55, 240, "Building the voice"],
  [/train/i, 65, 3600, "Training the voice model"],
  [/install dependencies/i, 14, 300, "Preparing the studio tools"],
  [/install applio/i, 10, 600, "Preparing the premium engine"],
  [/get song|fetch sample|write script/i, 3, 60, "Fetching the audio"],
  [/upload result/i, 4, 60, "Packaging the result"],
  [/save converted sample/i, 3, 45, "Saving the sample"],
  [/commit/i, 4, 45, "Saving to the studio"],
  [/validate/i, 1, 20, "Checking settings"],
  [/checkout|set up|setup|complete job/i, 2, 30, "Starting the machine"],
];
function stepRule(name) {
  for (const [re, w, secs, label] of STEP_RULES) if (re.test(name || "")) return { w, secs, label };
  return { w: 5, secs: 120, label: name || "Working" };
}
function computeRunProgress(jobs, nowMs) {
  const steps = [];
  (jobs || []).forEach(j => (j.steps || []).forEach(st => steps.push(st)));
  if (!steps.length) return { pct: 0, stage: "Queued — waiting for a machine", done: 0, total: 0 };
  let totalW = 0, doneW = 0, done = 0, stage = "Working", running = null;
  const now = nowMs || Date.now();
  steps.forEach(st => {
    const r = stepRule(st.name);
    totalW += r.w;
    if (st.status === "completed") { doneW += r.w; done++; }
    else if (st.status === "in_progress") {
      running = st; stage = r.label;
      const started = st.started_at ? new Date(st.started_at).getTime() : now;
      const frac = Math.min(0.95, Math.max(0.05, (now - started) / 1000 / r.secs));
      doneW += r.w * frac;
    }
  });
  const pct = Math.min(99, Math.round(100 * doneW / Math.max(totalW, 1)));
  return { pct, stage, done, total: steps.length, running: running ? running.name : null };
}
async function getRunProgress(runId) {
  const j = await gh(repoPath(`/actions/runs/${runId}/jobs?per_page=10`));
  return computeRunProgress(j.jobs || []);
}
function progressHtml(p) {
  return `<div class="prog">
    <div class="prog-bar"><i style="width:${p.pct}%"></i></div>
    <div class="prog-meta"><b>${p.pct}%</b><span>${p.stage}${p.total ? ` · step ${Math.min(p.done + 1, p.total)} of ${p.total}` : ""}</span></div>
  </div>`;
}
async function fillProgressSlot(el, runId) {
  try {
    const p = await getRunProgress(runId);
    const bar = el.querySelector(".prog-bar i");
    const pctEl = el.querySelector(".prog-meta b");
    const stageEl = el.querySelector(".prog-meta span");
    if (bar && pctEl && stageEl) {
      bar.style.width = p.pct + "%";
      pctEl.textContent = p.pct + "%";
      stageEl.textContent = `${p.stage}${p.total ? ` · step ${Math.min(p.done + 1, p.total)} of ${p.total}` : ""}`;
    } else {
      el.innerHTML = progressHtml(p);
    }
  } catch (e) {
    if (!el.querySelector(".prog")) el.innerHTML = `<div class="prog-meta"><span>Progress unavailable right now</span></div>`;
  }
}
let _progTimer = null;
function initProgressSlots() {
  const slots = document.querySelectorAll("[data-prog]");
  slots.forEach(el => fillProgressSlot(el, +el.dataset.prog));
  if (_progTimer) clearInterval(_progTimer);
  if (slots.length) {
    _progTimer = setInterval(() => {
      if (document.hidden) return;
      document.querySelectorAll("[data-prog]").forEach(el => fillProgressSlot(el, +el.dataset.prog));
    }, 6000);
  }
}

function runRow(run) {
  const title = run.display_title || run.name || "Run";
  const when = run.status === "completed" ? ago(run.updated_at) : elapsed(run);
  return `<div class="run-row">
    <div class="run-top">
      <div class="run-main"><div class="run-title">${title}</div>
      <div class="run-meta">${run.name || ""} · #${run.run_number} · ${when}</div></div>
      <div class="run-side">${runPill(run)}
      <a class="btn small ghost" href="${run.html_url}" target="_blank" rel="noopener">Open</a></div>
    </div>
    ${run.status !== "completed" ? `<div data-prog="${run.id}"></div>` : ""}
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
        const sig = run.id + "|" + run.status + "|" + (run.conclusion || "");
        if (el.dataset.sig !== sig) {
          el.dataset.sig = sig;
          let extra = "";
          if (run.status === "completed" && run.conclusion === "success") {
            const arts = await getRunArtifacts(run.id).catch(() => []);
            extra = arts.map(a => `<button class="btn small" style="margin-top:8px" onclick="downloadArtifact(${a.id},'${a.name.replace(/'/g, "")}')">Download ${a.name}</button>`).join(" ");
          }
          el.innerHTML = runRow(run) + extra;
          initProgressSlots();
        } else {
          const meta = el.querySelector(".run-meta");
          if (meta) meta.textContent = `${run.name || ""} · #${run.run_number} · ${elapsed(run)}`;
        }
        if (run.status === "completed") return;
      }
    } catch (e) { el.innerHTML = `<div class="empty">${e.message}</div>`; }
    if (++tries < 90) setTimeout(tick, 8000);
  };
  tick();
}

/* ---------- Token connection (inline, no dead ends) ---------- */
async function testConnection() {
  const checks = [];
  try { const me = await gh("/user"); checks.push({ ok: true, label: "Signed in as " + me.login }); }
  catch (e) { checks.push({ ok: false, label: "Token rejected: " + e.message }); return checks; }
  try { await gh(repoPath("")); checks.push({ ok: true, label: "Repository access" }); }
  catch (e) { checks.push({ ok: false, label: "Repository access failed: " + e.message }); }
  try { await gh(repoPath("/actions/workflows")); checks.push({ ok: true, label: "Actions access" }); }
  catch (e) { checks.push({ ok: false, label: "Actions access failed (needs Actions read/write): " + e.message }); }
  try { const names = await getSecretNames(); checks.push({ ok: true, label: names.includes("VOICE_PASSPHRASE") ? "Encrypted mode unlocked" : "Secret check works (encrypted still locked)" }); }
  catch (e) { checks.push({ ok: false, label: "Secret check unavailable (the token needs Secrets read and write)" }); }
  return checks;
}
function ensureToken() {
  if (token()) return Promise.resolve(true);
  return new Promise(resolve => {
    let back = document.getElementById("token-modal");
    if (!back) {
      back = document.createElement("div"); back.id = "token-modal"; back.className = "modal-back";
      back.innerHTML = `<div class="modal">
        <h2>Connect your studio key</h2>
        <p>Saving voices and starting conversions needs your GitHub token. It stays in this browser only.</p>
        <label class="f">Fine-grained token</label>
        <input type="password" id="tm-input" placeholder="github_pat_…">
        <p class="hint">Create one at GitHub → Settings → Developer settings → Fine-grained tokens. Repository: only your SingCover repository. Permissions: Actions read/write, Contents read/write, Secrets read/write (so the studio can manage the passphrase secret for you).</p>
        <div id="tm-result" style="margin-top:10px;font-size:.9rem"></div>
        <div class="row" style="margin-top:16px">
          <button class="btn" id="tm-save">Connect</button>
          <button class="btn ghost" id="tm-cancel">Not now</button>
        </div>
        <div style="margin-top:10px"><a class="btn small ghost" href="https://github.com/settings/tokens?type=beta" target="_blank" rel="noopener">Create a token on GitHub</a></div>
      </div>`;
      document.body.appendChild(back);
    }
    back.classList.add("show");
    const done = v => { back.classList.remove("show"); resolve(v); };
    back.querySelector("#tm-cancel").onclick = () => done(false);
    back.querySelector("#tm-save").onclick = async () => {
      const v = back.querySelector("#tm-input").value.trim();
      const out = back.querySelector("#tm-result");
      if (!v) { out.innerHTML = '<span class="pill red">Paste a token first</span>'; return; }
      setToken(v); out.innerHTML = '<span class="pill amber"><span class="spin"></span>Testing…</span>';
      const checks = await testConnection();
      out.innerHTML = checks.map(c => `<div style="margin-top:4px">${c.ok ? "✓" : "✗"} ${c.label}</div>`).join("");
      if (checks[0].ok) { paintConn(); refreshModeAvailability(); toast("Studio connected.", "ok"); setTimeout(() => done(true), 900); }
      else setToken("");
    };
  });
}

/* ---------- Mic session persistence (IndexedDB) ---------- */
function idbOpen() {
  return new Promise((res, rej) => {
    const rq = indexedDB.open("singcover", 1);
    rq.onupgradeneeded = () => rq.result.createObjectStore("mic", { keyPath: "id" });
    rq.onsuccess = () => res(rq.result); rq.onerror = () => rej(rq.error);
  });
}
async function idbSaveSession(data) {
  try { const db = await idbOpen(); const tx = db.transaction("mic", "readwrite"); tx.objectStore("mic").put({ id: "session", ...data }); } catch (e) { /* persistence is best-effort */ }
}
async function idbLoadSession() {
  try { const db = await idbOpen(); return await new Promise(res => { const rq = db.transaction("mic").objectStore("mic").get("session"); rq.onsuccess = () => res(rq.result || null); rq.onerror = () => res(null); }); }
  catch (e) { return null; }
}
async function idbClearSession() {
  try { const db = await idbOpen(); db.transaction("mic", "readwrite").objectStore("mic").delete("session"); } catch (e) {}
}

/* ---------- VFX engine ---------- */
function initFx() {
  const fine = matchMedia("(hover:hover) and (pointer:fine)").matches;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Scroll progress
  const bar = document.createElement("div"); bar.id = "scroll-progress"; document.body.appendChild(bar);
  let ticking = false;
  let _scrollTick = false, _scrollIdle = null;
  addEventListener("scroll", () => {
    document.body.classList.add("scrolling");
    clearTimeout(_scrollIdle);
    _scrollIdle = setTimeout(() => document.body.classList.remove("scrolling"), 150);
    if (!_scrollTick) {
      _scrollTick = true;
      requestAnimationFrame(() => {
        const h = document.documentElement;
        bar.style.transform = `scaleX(${h.scrollTop / Math.max(1, h.scrollHeight - h.clientHeight)})`;
        _scrollTick = false;
      });
    }
  }, { passive: true });
  // Aurora backdrop
  const aur = document.createElement("div"); aur.className = "aurora"; aur.innerHTML = "<i></i><i></i><i></i>";
  document.body.appendChild(aur);
  // Gentle parallax (transform only, slow, desktop-class pointers)
  if (fine && !reduced) {
    const px = [];
    document.querySelectorAll(".chapter .num").forEach(el => px.push([el, 0.05]));
    const heroInner = document.querySelector(".hero");
    if (heroInner) px.push([heroInner, 0.03]);
    let pTick = false;
    const applyPx = () => {
      const vh = innerHeight;
      px.forEach(([el, sp]) => {
        const r = el.getBoundingClientRect();
        if (r.bottom < -80 || r.top > vh + 80) return;
        const off = (r.top + r.height / 2 - vh / 2) * -sp;
        el.style.transform = `translateY(${off.toFixed(1)}px)`;
      });
      pTick = false;
    };
    addEventListener("scroll", () => { if (!pTick) { pTick = true; requestAnimationFrame(applyPx); } }, { passive: true });
    applyPx();
  }
  // Wave dividers after chapters
  document.querySelectorAll(".chapter").forEach(ch => {
    const d = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    d.setAttribute("class", "wave-divider"); d.setAttribute("viewBox", "0 0 1200 26"); d.setAttribute("preserveAspectRatio", "none");
    d.innerHTML = '<defs><linearGradient id="wg" x1="0" x2="1"><stop offset="0" stop-color="#e3aa3e"/><stop offset=".55" stop-color="#ff9d7a"/><stop offset="1" stop-color="#b18cff"/></linearGradient></defs><path d="M0 13 Q 75 2 150 13 T 300 13 T 450 13 T 600 13 T 750 13 T 900 13 T 1050 13 T 1200 13" fill="none" stroke="url(#wg)" stroke-width="2"/>';
    ch.after(d);
  });
  // Counters
  const cio = ("IntersectionObserver" in window) ? new IntersectionObserver(es => es.forEach(e => {
    if (!e.isIntersecting) return; cio.unobserve(e.target);
    const raw = e.target.textContent.trim();
    const m = raw.match(/^(\D*)(\d+)(\D*)$/); if (!m) return;
    const end = parseInt(m[2], 10), pre = m[1], suf = m[3];
    const t0 = performance.now(), dur = 900;
    (function step(t) { const p = Math.min(1, (t - t0) / dur); e.target.textContent = pre + Math.round(end * (1 - Math.pow(1 - p, 3))) + suf; if (p < 1) requestAnimationFrame(step); })(t0);
  }), { threshold: .5 }) : null;
  if (cio) document.querySelectorAll(".stat-num").forEach(el => cio.observe(el));
  if (!fine || reduced) return;
  // Wave dividers draw in when seen
  if ("IntersectionObserver" in window) {
    const wio = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add("in"); wio.unobserve(e.target); } }), { threshold: 0.4 });
    document.querySelectorAll(".wave-divider").forEach(d => wio.observe(d));
  }
  // Cursor glow (transform only)
  const glow = document.createElement("div"); glow.id = "cursor-glow"; document.body.appendChild(glow);
  let gx = innerWidth / 2, gy = innerHeight / 3, tx = gx, ty = gy;
  addEventListener("pointermove", e => { tx = e.clientX; ty = e.clientY; }, { passive: true });
  (function follow() { gx += (tx - gx) * .08; gy += (ty - gy) * .08; glow.style.transform = `translate(${gx - 210}px,${gy - 210}px)`; requestAnimationFrame(follow); })();
  // Card tilt + glare
  document.querySelectorAll(".card").forEach(card => {
    let raf = null;
    card.addEventListener("pointermove", e => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = null;
        const r = card.getBoundingClientRect();
        const px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
        card.style.setProperty("--mx", px * 100 + "%"); card.style.setProperty("--my", py * 100 + "%");
        card.style.transform = `perspective(900px) rotateX(${(0.5 - py) * 5}deg) rotateY(${(px - 0.5) * 5}deg) translateY(-3px)`;
      });
    });
    card.addEventListener("pointerleave", () => { card.style.transform = ""; });
  });
}
/* One sound at a time: starting any player (demo or result) immediately
   pauses every other audio element on the page. */
function initSinglePlayback() {
  document.addEventListener("play", (e) => {
    const el = e.target;
    if (!el || el.tagName !== "AUDIO") return;
    document.querySelectorAll("audio").forEach((a) => {
      if (a !== el && !a.paused) a.pause();
    });
  }, true);
}
window.initSinglePlayback = initSinglePlayback;

document.addEventListener("DOMContentLoaded", () => {
  initSinglePlayback(); try { initFx(); } catch (e) {} });

/* Expose shared helpers across classic scripts */

/* ---------- Credential centre: GitHub secret management (sealed box) ----------
   GitHub never returns secret values, so the studio can add, replace and
   delete the passphrase secret without ever revealing the previous one.
   Encryption is libsodium's sealed box (X25519 + XSalsa20-Poly1305),
   implemented here in plain JS and verified against PyNaCl test vectors. */

const _B2_IV = [0x6a09e667f3bcc908n,0xbb67ae8584caa73bn,0x3c6ef372fe94f82bn,0xa54ff53a5f1d36f1n,0x510e527fade682d1n,0x9b05688c2b3e6c1fn,0x1f83d9abfb41bd6bn,0x5be0cd19137e2179n];
const _B2_SIGMA = [[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15],[14,10,4,8,9,15,13,6,1,12,0,2,11,7,5,3],[11,8,12,0,5,2,15,13,10,14,3,6,7,1,9,4],[7,9,3,1,13,12,11,14,2,6,5,10,4,0,15,8],[9,0,5,7,2,4,10,15,14,1,11,12,6,8,3,13],[2,12,6,10,0,11,8,3,4,13,7,5,15,14,1,9],[12,5,1,15,14,13,4,10,0,7,6,3,9,2,8,11],[13,11,7,14,12,1,3,9,5,0,15,4,8,6,2,10],[6,15,14,9,11,3,0,8,12,2,13,7,1,4,10,5],[10,2,8,4,7,6,1,5,15,11,9,14,3,12,13,0],[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15],[14,10,4,8,9,15,13,6,1,12,0,2,11,7,5,3]];
const _M64 = (1n << 64n) - 1n;
function _rotr64(x, n) { return ((x >> BigInt(n)) | (x << BigInt(64 - n))) & _M64; }
function blake2b(input, outlen) {
  const h = _B2_IV.slice();
  h[0] ^= 0x01010000n ^ BigInt(outlen);
  const m = new Array(16), v = new Array(16);
  const G = (a, b, c, d, x, y) => {
    v[a] = (v[a] + v[b] + x) & _M64; v[d] = _rotr64(v[d] ^ v[a], 32);
    v[c] = (v[c] + v[d]) & _M64;     v[b] = _rotr64(v[b] ^ v[c], 24);
    v[a] = (v[a] + v[b] + y) & _M64; v[d] = _rotr64(v[d] ^ v[a], 16);
    v[c] = (v[c] + v[d]) & _M64;     v[b] = _rotr64(v[b] ^ v[c], 63);
  };
  const compress = (block, t0, t1, last) => {
    for (let i = 0; i < 16; i++) { let w = 0n; for (let j = 7; j >= 0; j--) w = (w << 8n) | BigInt(block[i * 8 + j]); m[i] = w; }
    for (let i = 0; i < 8; i++) { v[i] = h[i]; v[i + 8] = _B2_IV[i]; }
    v[12] ^= t0; v[13] ^= t1; if (last) v[14] = ~v[14] & _M64;
    for (let r = 0; r < 12; r++) {
      const s = _B2_SIGMA[r];
      G(0,4,8,12,m[s[0]],m[s[1]]); G(1,5,9,13,m[s[2]],m[s[3]]); G(2,6,10,14,m[s[4]],m[s[5]]); G(3,7,11,15,m[s[6]],m[s[7]]);
      G(0,5,10,15,m[s[8]],m[s[9]]); G(1,6,11,12,m[s[10]],m[s[11]]); G(2,7,8,13,m[s[12]],m[s[13]]); G(3,4,9,14,m[s[14]],m[s[15]]);
    }
    for (let i = 0; i < 8; i++) h[i] ^= v[i] ^ v[i + 8];
  };
  let off = 0, t = 0n;
  while (input.length - off > 128) { t += 128n; compress(input.subarray(off, off + 128), t & _M64, (t >> 64n) & _M64, false); off += 128; }
  const lastBlock = new Uint8Array(128);
  lastBlock.set(input.subarray(off));
  t += BigInt(input.length - off);
  compress(lastBlock, t & _M64, (t >> 64n) & _M64, true);
  const out = new Uint8Array(outlen);
  for (let i = 0; i < outlen; i++) out[i] = Number((h[i >> 3] >> BigInt(8 * (i & 7))) & 0xffn);
  return out;
}

function _leToBig(bytes) { let n = 0n; for (let i = bytes.length - 1; i >= 0; i--) n = (n << 8n) | BigInt(bytes[i]); return n; }
function _bigToLe(n, len) { const out = new Uint8Array(len); for (let i = 0; i < len; i++) { out[i] = Number(n & 0xffn); n >>= 8n; } return out; }
function x25519(scalarBytes, uBytes) {
  const p = (1n << 255n) - 19n;
  const k = new Uint8Array(scalarBytes);
  k[0] &= 248; k[31] &= 127; k[31] |= 64;
  const n = _leToBig(k);
  const x1 = _leToBig(uBytes) & ((1n << 255n) - 1n);
  let x2 = 1n, z2 = 0n, x3 = x1, z3 = 1n, swap = 0n;
  const mod = a => ((a % p) + p) % p;
  const inv = a => { let r = 1n, b = mod(a), e = p - 2n; while (e > 0n) { if (e & 1n) r = (r * b) % p; b = (b * b) % p; e >>= 1n; } return r; };
  for (let t = 254; t >= 0; t--) {
    const bit = (n >> BigInt(t)) & 1n;
    swap ^= bit;
    if (swap === 1n) { [x2, x3] = [x3, x2]; [z2, z3] = [z3, z2]; }
    swap = bit;
    const A = mod(x2 + z2), AA = mod(A * A), B = mod(x2 - z2), BB = mod(B * B);
    const E = mod(AA - BB), C = mod(x3 + z3), D = mod(x3 - z3);
    const DA = mod(D * A), CB = mod(C * B);
    x3 = mod((DA + CB) * (DA + CB));
    z3 = mod(x1 * mod((DA - CB) * (DA - CB)));
    x2 = mod(AA * BB);
    z2 = mod(E * mod(AA + 121665n * E));
  }
  if (swap === 1n) { [x2, x3] = [x3, x2]; [z2, z3] = [z3, z2]; }
  return _bigToLe(mod(x2 * inv(z2)), 32);
}

const _SIGMA = new TextEncoder().encode("expand 32-byte k");
function _ld32(x, i) { return (x[i] | (x[i+1] << 8) | (x[i+2] << 16) | (x[i+3] << 24)) >>> 0; }
function _st32(x, j, u) { x[j] = u & 255; x[j+1] = (u >>> 8) & 255; x[j+2] = (u >>> 16) & 255; x[j+3] = (u >>> 24) & 255; }
function _salsaCore(inp, k, hsalsa) {
  const x = new Uint32Array(16), y = new Uint32Array(16);
  for (let i = 0; i < 4; i++) { x[5*i] = _ld32(_SIGMA, 4*i); x[1+i] = _ld32(k, 4*i); x[6+i] = _ld32(inp, 4*i); x[11+i] = _ld32(k, 16+4*i); }
  y.set(x);
  const L = (v, c) => ((v << c) | (v >>> (32 - c))) >>> 0;
  const QR = (a, b, c, d) => {
    x[b] ^= L((x[a] + x[d]) >>> 0, 7);
    x[c] ^= L((x[b] + x[a]) >>> 0, 9);
    x[d] ^= L((x[c] + x[b]) >>> 0, 13);
    x[a] ^= L((x[d] + x[c]) >>> 0, 18);
  };
  for (let r = 0; r < 10; r++) {
    QR(0,4,8,12); QR(5,9,13,1); QR(10,14,2,6); QR(15,3,7,11);
    QR(0,1,2,3); QR(5,6,7,4); QR(10,11,8,9); QR(15,12,13,14);
  }
  const out = new Uint8Array(hsalsa ? 32 : 64);
  if (hsalsa) {
    for (let i = 0; i < 16; i++) x[i] = (x[i] + y[i]) >>> 0;
    for (let i = 0; i < 4; i++) { x[5*i] = (x[5*i] - _ld32(_SIGMA, 4*i)) >>> 0; x[6+i] = (x[6+i] - _ld32(inp, 4*i)) >>> 0; }
    for (let i = 0; i < 4; i++) { _st32(out, 4*i, x[5*i]); _st32(out, 16 + 4*i, x[6+i]); }
  } else {
    for (let i = 0; i < 16; i++) _st32(out, 4*i, (x[i] + y[i]) >>> 0);
  }
  return out;
}
function _xsalsaStream(len, nonce24, key32) {
  const sub = _salsaCore(nonce24.subarray(0, 16), key32, true);
  const out = new Uint8Array(len);
  let done = 0, counter = 0n;
  while (done < len) {
    const inp = new Uint8Array(16);
    inp.set(nonce24.subarray(16, 24), 0);
    inp.set(_bigToLe(counter, 8), 8);
    const block = _salsaCore(inp, sub, false);
    const take = Math.min(64, len - done);
    out.set(block.subarray(0, take), done);
    done += take; counter += 1n;
  }
  return out;
}
function _poly1305(msg, key32) {
  const p = (1n << 130n) - 5n;
  const r = _leToBig(key32.subarray(0, 16)) & 0x0ffffffc0ffffffc0ffffffc0fffffffn;
  const s = _leToBig(key32.subarray(16, 32));
  let acc = 0n;
  for (let i = 0; i < msg.length; i += 16) {
    const block = msg.subarray(i, Math.min(i + 16, msg.length));
    acc = ((acc + _leToBig(block) + (1n << BigInt(8 * block.length))) * r) % p;
  }
  return _bigToLe((acc + s) & ((1n << 128n) - 1n), 16);
}
function _secretbox(msg, nonce24, key32) {
  const padded = new Uint8Array(msg.length + 32);
  padded.set(msg, 32);
  const stream = _xsalsaStream(padded.length, nonce24, key32);
  const c = new Uint8Array(padded.length);
  for (let i = 0; i < padded.length; i++) c[i] = padded[i] ^ stream[i];
  const tag = _poly1305(c.subarray(32), c.subarray(0, 32));
  const out = new Uint8Array(msg.length + 16);
  out.set(tag, 0);
  out.set(c.subarray(32), 16);
  return out;
}
function sealedBoxEncrypt(msgBytes, recipientPkBytes) {
  const esk = crypto.getRandomValues(new Uint8Array(32));
  const epk = x25519(esk, _bigToLe(9n, 32));
  const nonceInput = new Uint8Array(64);
  nonceInput.set(epk, 0); nonceInput.set(recipientPkBytes, 32);
  const nonce = blake2b(nonceInput, 24);
  const shared = x25519(esk, recipientPkBytes);
  const boxKey = _salsaCore(new Uint8Array(16), shared, true);
  const boxed = _secretbox(msgBytes, nonce, boxKey);
  const out = new Uint8Array(32 + boxed.length);
  out.set(epk, 0); out.set(boxed, 32);
  return out;
}
function _b64ToBytes(b64) { const bin = atob(b64); const out = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i); return out; }

async function getSecretMeta(name) {
  try { return await gh(repoPath(`/actions/secrets/${name}`)); } catch (e) { return null; }
}
async function putSecret(name, value) {
  if (!token()) throw new Error("Connect your GitHub token in Settings first.");
  const pk = await gh(repoPath("/actions/secrets/public-key"));
  const sealed = sealedBoxEncrypt(new TextEncoder().encode(value), _b64ToBytes(pk.key));
  await gh(repoPath(`/actions/secrets/${name}`), { method: "PUT", body: JSON.stringify({ encrypted_value: bufferToBase64(sealed.buffer), key_id: pk.key_id }) });
}
async function deleteSecret(name) {
  if (!token()) throw new Error("Connect your GitHub token in Settings first.");
  await gh(repoPath(`/actions/secrets/${name}`), { method: "DELETE" });
}
function generatePassphrase() {
  const words = ["amber","harbour","velvet","cinder","meadow","quartz","willow","ember","saffron","cobalt","juniper","marble","onyx","prairie","sable","tundra","violet","walnut","zephyr","bramble","cedar","dune","flint","garnet","hazel","indigo","jasper","kestrel","linden","mosaic","nettle","orchid"];
  const pick = () => words[crypto.getRandomValues(new Uint8Array(1))[0] % words.length];
  const num = 100 + (crypto.getRandomValues(new Uint16Array(1))[0] % 900);
  return `${pick()}-${pick()}-${pick()}-${pick()}-${num}`;
}

async function provisionStudio(tokenValue, repoName, passphrase, onStep) {
  const step = m => { if (onStep) onStep(m); };
  const H = { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", Authorization: "Bearer " + tokenValue };
  const call = async (path, opts = {}) => {
    const res = await fetch(API + path, { ...opts, headers: { ...H, ...(opts.headers || {}) } });
    if (!res.ok) { let msg = res.status + " " + res.statusText; try { const j = await res.json(); if (j.message) msg = j.message; } catch (e) {} throw new Error(msg); }
    return res.status === 204 ? null : res.json();
  };
  step("Reading your GitHub account…");
  const me = await call("/user");
  const owner = me.login;
  step("Creating your repository " + owner + "/" + repoName + "…");
  try { await call("/user/repos", { method: "POST", body: JSON.stringify({ name: repoName, private: false, auto_init: false, description: "SingCover — my voice studio" }) }); }
  catch (e) { if (!/already exists/i.test(e.message)) throw new Error("Repository creation failed: " + e.message + " — your token needs permission to create repositories (classic token with repo scope, or create an empty repository named " + repoName + " yourself and run this again)."); }
  step("Downloading the studio bundle…");
  const zres = await fetch("template.zip");
  if (!zres.ok) throw new Error("Studio bundle unavailable on this site yet. Try again in a minute.");
  const entries = await unzipEntries(await zres.arrayBuffer());
  const files = entries.filter(e => e.name && !e.name.endsWith("/"));
  step("Installing " + files.length + " studio files into your repository…");
  const tree = [];
  for (const f of files) {
    let bin = ""; const u8 = new Uint8Array(f.data);
    for (let i = 0; i < u8.length; i += 0x8000) bin += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
    const blob = await call(`/repos/${owner}/${repoName}/git/blobs`, { method: "POST", body: JSON.stringify({ content: btoa(bin), encoding: "base64" }) });
    tree.push({ path: f.name, mode: "100644", type: "blob", sha: blob.sha });
  }
  const treeObj = await call(`/repos/${owner}/${repoName}/git/trees`, { method: "POST", body: JSON.stringify({ tree }) });
  let parents = [];
  try { const ref = await call(`/repos/${owner}/${repoName}/git/ref/heads/main`); parents = [ref.object.sha]; } catch (e) {}
  const commit = await call(`/repos/${owner}/${repoName}/git/commits`, { method: "POST", body: JSON.stringify({ message: "SingCover studio installed", tree: treeObj.sha, parents }) });
  try { await call(`/repos/${owner}/${repoName}/git/refs`, { method: "POST", body: JSON.stringify({ ref: "refs/heads/main", sha: commit.sha }) }); }
  catch (e) { await call(`/repos/${owner}/${repoName}/git/refs/heads/main`, { method: "PATCH", body: JSON.stringify({ sha: commit.sha, force: true }) }); }
  step("Switching on Actions and your website…");
  try { await call(`/repos/${owner}/${repoName}/actions/permissions`, { method: "PUT", body: JSON.stringify({ enabled: true, allowed_actions: "all" }) }); } catch (e) {}
  try { await call(`/repos/${owner}/${repoName}/pages`, { method: "POST", body: JSON.stringify({ build_type: "workflow" }) }); } catch (e) {}
  if (passphrase) {
    step("Sealing your passphrase into your repository secret…");
    const pk = await call(`/repos/${owner}/${repoName}/actions/secrets/public-key`);
    const enc = await sealedBoxEncrypt(passphrase, pk.key);
    await call(`/repos/${owner}/${repoName}/actions/secrets/VOICE_PASSPHRASE`, { method: "PUT", body: JSON.stringify({ encrypted_value: enc, key_id: pk.key_id }) });
  }
  step("Your studio is ready.");
  setToken(tokenValue);
  localStorage.setItem("svs_repo", JSON.stringify({ owner, name: repoName, branch: "main" }));
  return { owner, name: repoName };
}

Object.assign(window, { REPO, DEMO_REPO, isOwnWorkspace, setRepoConfig, clearRepoConfig, checkWorkspace, WORKFLOWS, token, setToken, gh, repoPath, getVoices, getRuns, getRunArtifacts, getSecretNames, dispatch, uploadFileToRepo, downloadArtifact, toast, runPill, ago, elapsed, refreshModeAvailability, selectMode, modeValue, initModeToggle, paintConn, initDrop, initReveals, initHeroWave, encryptOpenSSL, bufferToBase64, uploadBytesToRepo, encodeWav, mergeRecordings, runRow, watchLatestRun, testConnection, ensureToken, idbSaveSession, idbLoadSession, idbClearSession, initFx, rerunRun, cancelRun, decryptOpenSSL, getSecretMeta, putSecret, deleteSecret, generatePassphrase, sealedBoxEncrypt, unzipEntries, fetchResultAudio, renderResultPlayer, voiceDemoUrl, demoPlayerHtml, computeRunProgress, getRunProgress, progressHtml, initProgressSlots, provisionStudio });

/* ---------- Custom dropdowns ---------- */
function initSelects() {
  document.querySelectorAll("select:not(.dd-native)").forEach(sel => {
    sel.classList.add("dd-native");
    const wrap = document.createElement("div"); wrap.className = "dd";
    sel.parentNode.insertBefore(wrap, sel);
    const btn = document.createElement("button"); btn.type = "button"; btn.className = "dd-btn";
    btn.setAttribute("aria-haspopup", "listbox"); btn.setAttribute("aria-expanded", "false");
    btn.innerHTML = '<span class="dd-val"></span><svg class="chev" width="14" height="9" viewBox="0 0 14 9"><path d="M1 1l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
    const list = document.createElement("div"); list.className = "dd-list"; list.setAttribute("role", "listbox");
    wrap.appendChild(btn); wrap.appendChild(list);
    sel.style.display = "none"; wrap.appendChild(sel);
    let focusIdx = -1;
    const opts = () => [...sel.options];
    function paint() {
      const cur = sel.options[sel.selectedIndex];
      btn.querySelector(".dd-val").textContent = cur ? cur.textContent : "Select";
      list.innerHTML = opts().map((o, i) =>
        `<button type="button" role="option" class="dd-opt ${i === sel.selectedIndex ? "sel" : ""} ${i === focusIdx ? "focus" : ""}" data-i="${i}" ${o.disabled ? "disabled" : ""}>${o.textContent}</button>`).join("");
      list.querySelectorAll(".dd-opt").forEach(b => b.addEventListener("click", () => pick(+b.dataset.i)));
    }
    function pick(i) {
      if (sel.options[i] && sel.options[i].disabled) return;
      sel.selectedIndex = i; paint(); close();
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    }
    function open() {
      document.querySelectorAll(".dd.open").forEach(d => { if (d !== wrap) { d.classList.remove("open"); const c = d.closest(".card"); if (c) c.classList.remove("dd-open"); } });
      wrap.classList.add("open"); btn.setAttribute("aria-expanded", "true"); focusIdx = sel.selectedIndex; paint();
      // Let the list escape the card's overflow clipping while open
      const card = wrap.closest(".card"); if (card) card.classList.add("dd-open");
      // Flip upward when the list would run past the viewport bottom (clear of the mobile bottom nav)
      const r = btn.getBoundingClientRect();
      const listH = Math.min(264, list.scrollHeight || 264);
      const below = innerHeight - r.bottom - 96;
      wrap.classList.toggle("up", listH > below && r.top > below);
    }
    function close() { wrap.classList.remove("open"); const card = wrap.closest(".card"); if (card && !card.querySelector(".dd.open")) card.classList.remove("dd-open"); btn.setAttribute("aria-expanded", "false"); }
    btn.addEventListener("click", () => wrap.classList.contains("open") ? close() : open());
    btn.addEventListener("keydown", e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); if (!wrap.classList.contains("open")) open();
        focusIdx = Math.max(0, Math.min(opts().length - 1, focusIdx + (e.key === "ArrowDown" ? 1 : -1))); paint();
      } else if (e.key === "Enter" && wrap.classList.contains("open")) { e.preventDefault(); pick(focusIdx); }
      else if (e.key === "Escape") close();
    });
    document.addEventListener("click", e => { if (!wrap.contains(e.target)) close(); });
    new MutationObserver(paint).observe(sel, { childList: true });
    sel.addEventListener("change", paint);
    paint();
  });
}
/* One sound at a time: starting any player (demo or result) immediately
   pauses every other audio element on the page. */
function initSinglePlayback() {
  document.addEventListener("play", (e) => {
    const el = e.target;
    if (!el || el.tagName !== "AUDIO") return;
    document.querySelectorAll("audio").forEach((a) => {
      if (a !== el && !a.paused) a.pause();
    });
  }, true);
}
window.initSinglePlayback = initSinglePlayback;

document.addEventListener("DOMContentLoaded", () => {
  initSinglePlayback(); try { initSelects(); } catch (e) {} });
window.initSelects = initSelects;
