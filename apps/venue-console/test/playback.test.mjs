import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:http";
import { setTimeout as delay } from "node:timers/promises";
import { test } from "node:test";
import { createConsoleServer } from "../dist/app.js";
import { sessionSeconds } from "../dist/session.js";

const id = "12345678-1234-1234-1234-123456789abc";
const sessionPath = "/api/v1/console/session";
const content = `/api/v1/console/recordings/${id}/content`;
const upstreamPath = `/v1/local/recordings/${id}/content`;
const operator = randomBytes(32).toString("hex");
const token = randomBytes(32).toString("hex");
const payload = Buffer.from("synthetic fixture bytes for byte-range comparison");
const sha = (data) => createHash("sha256").update(data).digest("hex");

async function listen(server, t) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => new Promise((resolve) => {
    server.close(resolve);
    server.closeAllConnections();
  }));
  return server.address().port;
}

async function fixture(t, respond, now) {
  const seen = [];
  const provider = createServer((req, res) => {
    seen.push({ path: req.url, authorization: req.headers.authorization, range: req.headers.range, cookie: req.headers.cookie });
    respond(req, res);
  });
  const edgePort = await listen(provider, t);
  const origin = `http://127.0.0.1:${await listen(createConsoleServer(operator, now, edgePort, token), t)}`;
  async function login() {
    const response = await fetch(origin + sessionPath, {
      method: "POST", headers: { Origin: origin, "Content-Type": "application/json" }, body: JSON.stringify({ key: operator }),
    });
    assert.equal(response.status, 204);
    return response.headers.get("set-cookie").split(";", 1)[0];
  }
  const cookie = await login();
  return { provider, origin, login, cookie, seen, read: (headers = {}, signal) => fetch(origin + content, { headers: { Cookie: cookie, ...headers }, signal }) };
}

function mp4(res, status, data, range, size = data.length) {
  const headers = { "Content-Type": "video/mp4", "Content-Length": size, "Accept-Ranges": "bytes" };
  if (range) headers["Content-Range"] = range;
  res.writeHead(status, headers);
}

for (const event of ["logout", "replacement", "expiration"]) {
  test(`revokes an active media response and releases Edge on session ${event}`, { timeout: 5_000 }, async (t) => {
    let now = 0;
    if (event === "expiration") t.mock.timers.enable({ apis: ["setTimeout"] });
    let upstream;
    let closed;
    const complete = Buffer.concat([payload, payload]);
    const { origin, cookie, login, read, seen } = await fixture(t, (_req, res) => {
      upstream = res;
      closed = once(res, "close");
      mp4(res, 200, complete);
      res.write(payload);
    }, () => now);

    if (event === "expiration") {
      now = sessionSeconds * 1_000 - 500;
      t.mock.timers.tick(now);
    }
    const response = await read();
    assert.equal(response.status, 200);
    const interrupted = assert.rejects(response.arrayBuffer());
    const released = closed;
    const logout = (session) => fetch(origin + sessionPath, { method: "DELETE", headers: { Origin: origin, Cookie: session } });
    let replacement;
    if (event === "replacement") {
      replacement = await login();
    } else if (event === "logout") {
      assert.equal((await logout(cookie)).status, 204);
    } else {
      now += 500;
      t.mock.timers.tick(500);
    }

    await Promise.all([interrupted, released]);
    assert.equal((await read()).status, 401);
    assert.equal(seen.length, 1);
    if (replacement) {
      const current = await read({ Cookie: replacement });
      assert.equal(current.status, 200);
      assert.equal((await logout(cookie)).status, 401);
      upstream.end(payload);
      assert.deepEqual(Buffer.from(await current.arrayBuffer()), complete);
    }
  });
}

test("streams the full representation and single ranges through the same-origin session", async (t) => {
  const range = `bytes 2-7/${payload.length}`;
  const { origin, cookie, read, seen } = await fixture(t, (req, res) => {
    const partial = req.headers.range && !req.headers["if-range"];
    const bytes = partial ? payload.subarray(2, 8) : payload;
    res.setHeader("Set-Cookie", "upstream-cookie=ignored");
    res.setHeader("X-Upstream-Private", token);
    mp4(res, partial ? 206 : 200, bytes, partial && range);
    res.end(bytes);
  });
  const player = await fetch(`${origin}/recordings/${id}`, { headers: { Cookie: cookie } });
  assert.match(player.headers.get("content-security-policy"), /media-src 'self'/);
  assert.match(await player.text(), new RegExp(`<video[^>]+controls[^>]+src="${content}"`));
  assert.equal((await fetch(origin + content)).status, 401);
  assert.equal((await read({ "Sec-Fetch-Site": "cross-site" })).status, 403);
  assert.equal((await fetch(`${origin}/api/v1/console/recordings/invalid/content`, { headers: { Cookie: cookie } })).status, 404);
  assert.equal(seen.length, 0);
  const complete = await read();
  assert.equal(complete.status, 200);
  assert.equal(complete.headers.get("content-type"), "video/mp4");
  assert.equal(complete.headers.get("accept-ranges"), "bytes");
  assert.equal(complete.headers.get("content-length"), String(payload.length));
  assert.equal(complete.headers.get("cross-origin-resource-policy"), "same-origin");
  assert.equal(complete.headers.get("set-cookie"), null);
  assert.equal(complete.headers.get("x-upstream-private"), null);
  assert.equal(sha(Buffer.from(await complete.arrayBuffer())), sha(payload));
  const partial = await read({ Range: "bytes=2-7" });
  assert.equal(partial.status, 206);
  assert.equal(partial.headers.get("content-range"), range);
  assert.equal(partial.headers.get("content-length"), "6");
  assert.deepEqual(Buffer.from(await partial.arrayBuffer()), payload.subarray(2, 8));
  const ifRange = await read({ Range: "bytes=2-7", "If-Range": '"old"' });
  assert.equal(ifRange.status, 200);
  await ifRange.arrayBuffer();
  assert.ok(seen.every(({ path, authorization, cookie }) => path === upstreamPath && authorization === `Bearer ${token}` && cookie === undefined));
  const logout = await fetch(origin + sessionPath, { method: "DELETE", headers: { Cookie: cookie, Origin: origin } });
  assert.equal(logout.status, 204);
  assert.equal((await read()).status, 401);
  assert.equal(seen.length, 3);
});

test("maps Edge errors without forwarding private bodies or expiring the session", async (t) => {
  const cases = [
    [401, 502, "media_unavailable", "unauthorized"],
    [503, 503, "runtime_not_ready", "recordings_unavailable"],
    [503, 503, "media_busy", "media_busy"],
    [503, 503, "media_busy", "server_busy"],
    [409, 409, "recording_unavailable", "digest_mismatch"],
    [404, 404, "recording_not_found", "not_found"],
    [416, 416, "range_not_satisfiable", "range_not_satisfiable"],
  ];
  let next = 0;
  const { provider, read } = await fixture(t, (_req, res) => {
    const [status, , , error] = cases[next++];
    if (status === 401) res.setHeader("WWW-Authenticate", "Bearer");
    if (status === 416) res.setHeader("Content-Range", `bytes */${payload.length}`);
    res.writeHead(status, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ error, private: token }));
  });
  for (const [, status, error] of cases) {
    const reply = await read();
    assert.equal(reply.status, status);
    assert.equal(reply.headers.get("www-authenticate"), null);
    assert.equal(reply.headers.get("content-range"), status === 416 ? `bytes */${payload.length}` : null);
    assert.deepEqual(await reply.json(), { error });
  }
  await new Promise((resolve) => provider.close(resolve));
  const offline = await read();
  assert.equal(offline.status, 503);
  assert.deepEqual(await offline.json(), { error: "media_unavailable" });
});

test("rejects invalid upstream media lengths and ranges before sending playback headers", async (t) => {
  let status = 200;
  const { read } = await fixture(t, (_req, res) => {
    if (status === 200) mp4(res, 200, payload, undefined, 16 * 1024 * 1024 + 1);
    else mp4(res, 206, payload, "bytes 2-7/49");
    res.end(payload);
  });
  for (status of [200, 206]) {
    const result = await read();
    assert.equal(result.status, 502);
    assert.deepEqual(await result.json(), { error: "media_unavailable" });
  }
});

test("a truncated upstream body aborts the downstream 200 and 206", { timeout: 5_000 }, async (t) => {
  let stream;
  const { read } = await fixture(t, (req, res) => {
    const partial = !!req.headers.range;
    mp4(res, partial ? 206 : 200, payload, partial ? "bytes 0-63/96" : undefined, partial ? 64 : 96);
    stream = res;
    res.write(payload);
  });
  for (const code of [200, 206]) {
    const result = await read(code === 206 ? { Range: "bytes=0-63" } : {});
    assert.equal(result.status, code);
    const body = result.arrayBuffer();
    stream.destroy();
    await assert.rejects(body);
  }
});

test("aborting the downstream closes an incomplete upstream request", { timeout: 5_000 }, async (t) => {
  let closed = false;
  const { read } = await fixture(t, (_req, res) => {
    res.once("close", () => { closed = true; });
    mp4(res, 200, payload, undefined, payload.length * 1024);
    res.write(payload);
  });
  const controller = new AbortController();
  const result = await read({}, controller.signal);
  assert.equal(result.status, 200);
  controller.abort();
  for (let attempt = 0; !closed && attempt < 100; attempt++) await delay(20);
  assert.ok(closed);
});
