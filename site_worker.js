// Static assets are served by Cloudflare Workers Assets, with every request passing through this
// Worker first (assets.run_worker_first): "/" loads /shell.html, valid GET/HEAD assets pass
// through, everything else returns 404. Cloudflare Access sits in front of the site, and the RS256
// Cf-Access-Jwt-Assertion header is verified here as well (403 + Cache-Control: no-store). Without
// ACCESS_TEAM_DOMAIN and ACCESS_AUD nothing is served, except to this computer (wrangler dev).
const CERTS_MAX_AGE_MS = 10 * 60 * 1000;
// An unknown key id must not trigger a fetch per request: at most one refetch in this window.
const CERTS_MIN_REFETCH_MS = 30 * 1000;
const NOT_BEFORE_LEEWAY_S = 60;
const RSA = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" };
const certsByUrl = new Map();

function bytes(part) {
  return Uint8Array.from(atob(part.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
}

const decoded = (part) => JSON.parse(new TextDecoder().decode(bytes(part)));

async function signingKey(url, kid) {
  let entry = certsByUrl.get(url);
  const age = entry ? Date.now() - entry.at : Infinity;
  const known = entry?.keys.some((key) => key.kid === kid);
  if (age > CERTS_MAX_AGE_MS || (!known && age > CERTS_MIN_REFETCH_MS)) {
    const response = await fetch(url);
    if (!response.ok) return undefined;
    const { keys } = await response.json();
    if (!Array.isArray(keys)) return undefined;
    entry = { keys, at: Date.now() };
    certsByUrl.set(url, entry);
  }
  return entry.keys.find((key) => key.kid === kid);
}

// True only for a valid, current RS256 Access JWT for this team domain and application audience.
async function signedIn(token, domain, audience) {
  try {
    const issuer = `https://${domain.replace(/^https:\/\//, "").replace(/\/+$/, "")}`;
    const parts = token.split(".");
    if (parts.length !== 3) return false;
    const header = decoded(parts[0]);
    const claims = decoded(parts[1]);
    if (header.alg !== "RS256" || typeof header.kid !== "string") return false;
    const now = Date.now() / 1000;
    if (claims.iss !== issuer || ![claims.aud].flat().includes(audience)) return false;
    if (typeof claims.exp !== "number" || claims.exp <= now) return false;
    if (typeof claims.nbf !== "number" || claims.nbf > now + NOT_BEFORE_LEEWAY_S) return false;
    const jwk = await signingKey(`${issuer}/cdn-cgi/access/certs`, header.kid);
    if (!jwk) return false;
    const key = await crypto.subtle.importKey("jwk", jwk, RSA, false, ["verify"]);
    const signed = new TextEncoder().encode(`${parts[0]}.${parts[1]}`);
    return await crypto.subtle.verify(RSA.name, key, bytes(parts[2]), signed);
  } catch {
    return false;
  }
}

// Populated by scripts/build_web.py --zip if packaging as Cloudflare Pages _worker.js.
const HEADER_RULES = [];

function withHeaders(response, pathname) {
  const rules = HEADER_RULES.filter(({ path }) => (path.endsWith("*") ? pathname.startsWith(path.slice(0, -1)) : pathname === path));
  if (!rules.length) return response;
  const answer = new Response(response.body, response);
  for (const { set, drop } of rules) {
    for (const name of drop) answer.headers.delete(name);
    for (const [name, value] of set) answer.headers.set(name, value);
  }
  return answer;
}

async function asset(env, url, request) {
  const response = await env.ASSETS.fetch(new Request(url, request));
  const next = [301, 302, 307, 308].includes(response.status) && response.headers.get("Location");
  return next ? env.ASSETS.fetch(new Request(new URL(next, url), request)) : response;
}

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
const refused = (text) => new Response(text, { status: 403, headers: { "Cache-Control": "no-store" } });
const notFound = () => new Response("Not found", { status: 404 });

export default {
  async fetch(request, env) {
    const { ACCESS_TEAM_DOMAIN: domain, ACCESS_AUD: audience } = env;
    if (!domain || !audience) {
      if (domain || audience || !LOCAL_HOSTS.has(new URL(request.url).hostname)) {
        return refused("Sign-in check is not set up: ACCESS_TEAM_DOMAIN and ACCESS_AUD are needed (docs/WEB.md).");
      }
    } else {
      const token = request.headers.get("Cf-Access-Jwt-Assertion");
      if (!token || !(await signedIn(token, domain, audience))) return refused("Forbidden");
    }
    if (!["GET", "HEAD"].includes(request.method)) return notFound();
    const url = new URL(request.url);
    const response = await asset(env, url.pathname === "/" ? new URL("/shell.html", url) : url, request);
    return response.status === 404 ? notFound() : withHeaders(response, url.pathname);
  },
};
