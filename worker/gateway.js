// SingCover hosted-studio gateway (Cloudflare Worker).
//
// Visitors sign in with their own GitHub account and use the studio
// without ever receiving the engine code or repository access. This
// Worker holds the owner's dispatch credential server-side, maps each
// signed-in visitor to an isolated tenant namespace, and proxies only
// the studio's own operations. Visitor voices and results are sealed
// with the visitor's passphrase before they leave the browser.
//
// Secrets (set in Cloudflare, never in code):
//   GH_DISPATCH_TOKEN  owner's fine-grained token (Actions+Contents on the studio repo)
//   GH_CLIENT_ID       GitHub OAuth app client id
//   GH_CLIENT_SECRET   GitHub OAuth app client secret
//   SESSION_SECRET     random string for session signing
// Bindings: KV namespace TENANTS.

const OWNER_REPO = "rdxsiam717-bot/SingCover";
const WORKFLOWS = new Set(["convert-song.yml", "add-voice.yml", "manage-voices.yml", "narrate.yml", "train-rvc.yml"]);
const RATE_LIMIT = 30; // dispatches per tenant per day

const enc = new TextEncoder();
const b64url = buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64url = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));

async function hmac(secret, data) {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return b64url(await crypto.subtle.sign("HMAC", key, enc.encode(data)));
}

async function makeSession(env, login) {
  const payload = b64url(enc.encode(JSON.stringify({ login, exp: Date.now() + 7 * 86400e3 })));
  return payload + "." + await hmac(env.SESSION_SECRET, payload);
}

async function readSession(env, req) {
  const cookie = (req.headers.get("Cookie") || "").match(/sc_session=([^;]+)/)?.[1];
  if (!cookie) return null;
  const [payload, sig] = cookie.split(".");
  if (!payload || sig !== await hmac(env.SESSION_SECRET, payload)) return null;
  try {
    const data = JSON.parse(new TextDecoder().decode(unb64url(payload)));
    return data.exp > Date.now() ? data : null;
  } catch { return null; }
}

async function tenantId(login) {
  const digest = await crypto.subtle.digest("SHA-256", enc.encode("singcover-tenant:" + login.toLowerCase()));
  return "t-" + [...new Uint8Array(digest)].slice(0, 8).map(b => b.toString(16).padStart(2, "0")).join("");
}

async function gh(env, path, opts = {}) {
  const res = await fetch("https://api.github.com" + path, {
    ...opts,
    headers: { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", Authorization: "Bearer " + env.GH_DISPATCH_TOKEN, ...(opts.headers || {}) },
  });
  if (!res.ok) throw new Error("GitHub " + res.status);
  return res.status === 204 ? null : res.json();
}

function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json", ...extra } });
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const path = url.pathname;

    if (path === "/auth/login") {
      const state = crypto.randomUUID();
      const to = "https://github.com/login/oauth/authorize?client_id=" + env.GH_CLIENT_ID + "&scope=read:user&state=" + state;
      return new Response(null, { status: 302, headers: { Location: to, "Set-Cookie": `sc_state=${state}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=600` } });
    }

    if (path === "/auth/callback") {
      const code = url.searchParams.get("code");
      const state = url.searchParams.get("state");
      const cookieState = (req.headers.get("Cookie") || "").match(/sc_state=([^;]+)/)?.[1];
      if (!code || state !== cookieState) return json({ error: "Bad OAuth state" }, 400);
      const tokRes = await fetch("https://github.com/login/oauth/access_token", {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/json" },
        body: JSON.stringify({ client_id: env.GH_CLIENT_ID, client_secret: env.GH_CLIENT_SECRET, code }),
      });
      const tok = await tokRes.json();
      if (!tok.access_token) return json({ error: "OAuth failed" }, 400);
      const userRes = await fetch("https://api.github.com/user", { headers: { Authorization: "Bearer " + tok.access_token, Accept: "application/vnd.github+json" } });
      const user = await userRes.json();
      const session = await makeSession(env, user.login);
      const tid = await tenantId(user.login);
      await env.TENANTS.put("tenant:" + tid, JSON.stringify({ login: user.login, created: new Date().toISOString() }));
      return new Response(null, { status: 302, headers: { Location: "/settings.html", "Set-Cookie": `sc_session=${session}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${7 * 86400}` } });
    }

    if (path === "/auth/logout") {
      return new Response(null, { status: 302, headers: { Location: "/", "Set-Cookie": "sc_session=; Path=/; HttpOnly; Secure; Max-Age=0" } });
    }

    if (path === "/api/me") {
      const s = await readSession(env, req);
      if (!s) return json({ signedIn: false });
      return json({ signedIn: true, login: s.login, tenant: await tenantId(s.login) });
    }

    if (path === "/api/dispatch" && req.method === "POST") {
      const s = await readSession(env, req);
      if (!s) return json({ error: "Sign in first" }, 401);
      const tid = await tenantId(s.login);
      const dayKey = `rate:${tid}:${new Date().toISOString().slice(0, 10)}`;
      const used = parseInt(await env.TENANTS.get(dayKey) || "0", 10);
      if (used >= RATE_LIMIT) return json({ error: "Daily limit reached" }, 429);
      const { workflow, inputs } = await req.json();
      if (!WORKFLOWS.has(workflow)) return json({ error: "Unknown workflow" }, 400);
      const safe = { ...(inputs || {}), tenant_id: tid, tenant_mode: "hosted" };
      // Hosted tenants are encryption-only: their material is sealed with
      // their own passphrase before upload and stays sealed at rest.
      if ("storage_mode" in safe) safe.storage_mode = "encrypted";
      if ("output_mode" in safe) safe.output_mode = "encrypted";
      await gh(env, `/repos/${OWNER_REPO}/actions/workflows/${workflow}/dispatches`, {
        method: "POST",
        body: JSON.stringify({ ref: "main", inputs: safe }),
      });
      await env.TENANTS.put(dayKey, String(used + 1), { expirationTtl: 90000 });
      return json({ ok: true, tenant: tid });
    }

    if (path === "/api/voices") {
      const s = await readSession(env, req);
      if (!s) return json({ error: "Sign in first" }, 401);
      const tid = await tenantId(s.login);
      try {
        const f = await gh(env, `/repos/${OWNER_REPO}/contents/tenants/${tid}/index.json?ref=main`);
        return json(JSON.parse(atob(f.content.replace(/\n/g, ""))));
      } catch { return json([]); }
    }

    if (path === "/api/runs") {
      const s = await readSession(env, req);
      if (!s) return json({ error: "Sign in first" }, 401);
      const tid = await tenantId(s.login);
      const runs = await gh(env, `/repos/${OWNER_REPO}/actions/runs?per_page=40`);
      const mine = (runs.workflow_runs || []).filter(r => (r.display_title || "").includes(tid) || (r.name || "").includes(tid));
      return json(mine);
    }

    return json({ error: "Not found" }, 404);
  },
};
