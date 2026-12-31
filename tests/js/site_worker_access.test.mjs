// Cloudflare Access RS256 verification and routing tests for root site_worker.js & wrangler.jsonc.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import worker from "../../site_worker.js";

const AUD = "aud-tag-of-the-application";
const RSA = { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" };
const pair = await crypto.subtle.generateKey(RSA, true, ["sign", "verify"]);
const stranger = await crypto.subtle.generateKey(RSA, true, ["sign", "verify"]);
const publicJwk = { ...(await crypto.subtle.exportKey("jwk", pair.publicKey)), kid: "k1" };

const encode = (value) => Buffer.from(value).toString("base64url");
const now = () => Math.floor(Date.now() / 1000);

async function token(team, claims = {}, { key = pair.privateKey, header = {} } = {}) {
  const head = encode(JSON.stringify({ alg: "RS256", kid: "k1", ...header }));
  const body = encode(JSON.stringify({ iss: `https://${team}`, aud: [AUD], exp: now() + 300, nbf: now() - 5, ...claims }));
  const signature = await crypto.subtle.sign(RSA.name, key, new TextEncoder().encode(`${head}.${body}`));
  return `${head}.${body}.${encode(new Uint8Array(signature))}`;
}

let teams = 0;
function setup({ certs = () => Response.json({ keys: [publicJwk] }) } = {}) {
  const team = `team${++teams}.cloudflareaccess.com`;
  const fetched = [];
  globalThis.fetch = async (input) => { fetched.push(String(input)); return certs(); };
  const served = [];
  const ASSETS = {
    async fetch(request) {
      const path = new URL(request.url).pathname;
      served.push(path);
      return ["/shell.html", "/web.json"].includes(path) ? new Response(`file ${path}`) : new Response("", { status: 404 });
    },
  };
  const env = { ASSETS, ACCESS_TEAM_DOMAIN: team, ACCESS_AUD: AUD };
  return { team, env, served, fetched };
}

function ask(env, path, jwt, method = "GET", origin = "https://studio.example") {
  const headers = jwt === undefined ? {} : { "Cf-Access-Jwt-Assertion": jwt };
  return worker.fetch(new Request(`${origin}${path}`, { method, headers }), env);
}

test("a valid token gets / -> /shell.html, assets, and English 404 on unknown routes/methods", async () => {
  const { team, env, served, fetched } = setup();
  const jwt = await token(team);
  assert.equal(await (await ask(env, "/", jwt)).text(), "file /shell.html");
  assert.equal(await (await ask(env, "/web.json", jwt)).text(), "file /web.json");
  const missing = await ask(env, "/none", jwt);
  assert.deepEqual([missing.status, await missing.text()], [404, "Not found"]);
  const postResp = await ask(env, "/web.json", jwt, "POST");
  assert.deepEqual([postResp.status, await postResp.text()], [404, "Not found"]);
  assert.deepEqual(served, ["/shell.html", "/web.json", "/none"]);
  assert.deepEqual(fetched, [`https://${team}/cdn-cgi/access/certs`]);
});

test("a single audience string claim is accepted", async () => {
  const { team, env } = setup();
  assert.equal((await ask(env, "/web.json", await token(team, { aud: AUD }))).status, 200);
});

const REFUSED = {
  "no token": async () => undefined,
  "not a token": async () => "abc",
  "wrong audience": (team) => token(team, { aud: ["another"] }),
  "no audience": (team) => token(team, { aud: undefined }),
  "wrong issuer": (team) => token(team, { iss: "https://other.cloudflareaccess.com" }),
  "expired": (team) => token(team, { exp: now() - 1 }),
  "no expiry": (team) => token(team, { exp: undefined }),
  "not yet valid": (team) => token(team, { nbf: now() + 600 }),
  "no not-before": (team) => token(team, { nbf: undefined }),
  "signed with another key": (team) => token(team, {}, { key: stranger.privateKey }),
  "unknown key id": (team) => token(team, {}, { header: { kid: "k2" } }),
  "other algorithm": (team) => token(team, {}, { header: { alg: "none" } }),
};

for (const [name, make] of Object.entries(REFUSED)) {
  test(`403 + Cache-Control: no-store for frame and files: ${name}`, async () => {
    const { team, env, served } = setup();
    const jwt = await make(team);
    for (const path of ["/", "/web.json", "/shell.html"]) {
      const resp = await ask(env, path, jwt);
      assert.equal(resp.status, 403);
      assert.equal(resp.headers.get("Cache-Control"), "no-store");
    }
    assert.deepEqual(served, []);
  });
}

const UNREACHABLE = {
  "no connection": () => { throw new TypeError("fetch failed"); },
  "an error status": () => new Response("no", { status: 500 }),
  "not JSON": () => new Response("<html>"),
  "no keys": () => Response.json({}),
};

for (const [name, certs] of Object.entries(UNREACHABLE)) {
  test(`403 when certs endpoint fails: ${name}`, async () => {
    const { team, env, served } = setup({ certs });
    const resp = await ask(env, "/web.json", await token(team));
    assert.equal(resp.status, 403);
    assert.equal(resp.headers.get("Cache-Control"), "no-store");
    assert.deepEqual(served, []);
  });
}

test("unknown key id triggers cert refetch at most once per 30 seconds", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: Date.now() });
  const { team, env, fetched } = setup();
  const good = await token(team);
  const unknown = await token(team, {}, { header: { kid: "k2" } });
  assert.equal((await ask(env, "/web.json", good)).status, 200);
  for (let i = 0; i < 5; i += 1) assert.equal((await ask(env, "/web.json", unknown)).status, 403);
  assert.equal(fetched.length, 1);
  t.mock.timers.tick(31_000);
  assert.equal((await ask(env, "/web.json", unknown)).status, 403);
  assert.equal(fetched.length, 2);
});

test("only one of ACCESS_TEAM_DOMAIN / ACCESS_AUD fails closed with 403", async () => {
  for (const missing of ["ACCESS_TEAM_DOMAIN", "ACCESS_AUD"]) {
    const { team, env, served } = setup();
    delete env[missing];
    const resp = await ask(env, "/web.json", await token(team));
    assert.equal(resp.status, 403);
    assert.equal(resp.headers.get("Cache-Control"), "no-store");
    assert.deepEqual(served, []);
  }
});

test("without Access env vars nothing is served on a public address", async () => {
  const { team, env, served, fetched } = setup();
  delete env.ACCESS_TEAM_DOMAIN;
  delete env.ACCESS_AUD;
  for (const jwt of [undefined, await token(team)]) {
    for (const path of ["/", "/web.json", "/none"]) {
      const resp = await ask(env, path, jwt);
      assert.equal(resp.status, 403);
      assert.equal(resp.headers.get("Cache-Control"), "no-store");
      assert.match(await resp.text(), /ACCESS_TEAM_DOMAIN and ACCESS_AUD/);
    }
  }
  assert.deepEqual([served, fetched], [[], []]);
});

test("without Access env vars, wrangler dev on this computer serves the site", async () => {
  const { env, served, fetched } = setup();
  delete env.ACCESS_TEAM_DOMAIN;
  delete env.ACCESS_AUD;
  const local = (path) => ask(env, path, undefined, "GET", "http://localhost:8787");
  assert.equal((await local("/")).status, 200);
  assert.equal((await local("/web.json")).status, 200);
  const unknown = await local("/none");
  assert.deepEqual([unknown.status, await unknown.text()], [404, "Not found"]);
  assert.deepEqual(served, ["/shell.html", "/web.json", "/none"]);
  assert.deepEqual(fetched, []);
});

test("wrangler.jsonc enforces owner-build-studio, run_worker_first, one address, kept variables, repository build", async () => {
  const raw = await readFile(new URL("../../wrangler.jsonc", import.meta.url), "utf8");
  const cfg = JSON.parse(raw.replace(/^\s*\/\/.*$/gm, ""));
  assert.equal(cfg.name, "owner-build-studio");
  assert.equal(cfg.main, "site_worker.js");
  assert.equal(cfg.compatibility_date, "2026-12-31");
  assert.equal(cfg.workers_dev, true);
  // A deploy without keep_vars deletes the two Access variables set in the dashboard.
  assert.equal(cfg.keep_vars, true);
  assert.equal(cfg.build.command, "bash scripts/build_cloudflare.sh");
  assert.equal(cfg.preview_urls, false);
  assert.equal(cfg.assets.directory, "./dist-web");
  assert.equal(cfg.assets.binding, "ASSETS");
  assert.equal(cfg.assets.run_worker_first, true);
});
