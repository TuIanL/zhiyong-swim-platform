import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { test } from "node:test";
import { createConsoleServer } from "../dist/app.js";
import { edgePort } from "../dist/config.js";

const key = "h".repeat(48);
const statusPath = "/api/v1/console/status";
const sessionPath = "/api/v1/console/session";
const ready = { ready: true, state: "ready", sync: "available" };
const waiting = { ready: false, state: "recovering", sync: "paused" };
const paused = { ...ready, sync: "paused" };

function json(response, status, body) {
  response.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(body));
}

async function start(server, port = 0) {
  server.listen(port, "127.0.0.1");
  await once(server, "listening");
  return server.address().port;
}

function stop(server) {
  return new Promise((resolve) => server.close(resolve));
}

async function fixture(t) {
  const incoming = [];
  const edge = createServer((req, res) => {
    incoming.push({ method: req.method, path: req.url, headers: req.headers });
    if (req.url === "/healthz") return json(res, 200, { alive: true });
    respond(res);
  });
  let respond = (res) => json(res, 200, ready);
  const port = await start(edge);
  t.after(() => stop(edge));
  const console = createConsoleServer(key, undefined, port);
  const consolePort = await start(console);
  t.after(() => stop(console));
  const origin = `http://127.0.0.1:${consolePort}`;
  const signedIn = await fetch(origin + sessionPath, {
    method: "POST",
    headers: { Origin: origin, "Content-Type": "application/json" },
    body: JSON.stringify({ key }),
  });
  assert.equal(signedIn.status, 204);
  const cookie = signedIn.headers.get("set-cookie").split(";", 1)[0];
  return {
    incoming,
    edge,
    port,
    origin,
    setResponse: (handler) => { respond = handler; },
    get: (path = statusPath, headers = {}) => fetch(origin + path, { headers: { Cookie: cookie, ...headers } }),
  };
}

test("健康上游只接受管理员配置的固定回环端口", () => {
  assert.equal(edgePort(undefined), undefined);
  assert.equal(edgePort("1"), 1);
  assert.equal(edgePort("65535"), 65535);
  for (const input of ["", "0", "65536", " 8765", "http://127.0.0.1:8765", "8765/healthz", "1e3"]) {
    assert.throws(() => edgePort(input), /VENUE_CONSOLE_EDGE_PORT/);
  }
});

test("认证后仅读取指定的两个端点，投影四个字段，且不转发凭据", async (t) => {
  const app = await fixture(t);
  assert.equal((await fetch(app.origin + statusPath)).status, 401);
  assert.equal((await app.get(statusPath, { "Sec-Fetch-Site": "cross-site" })).status, 403);
  assert.equal((await app.get("/api/v1/console/mock-status")).status, 404);
  assert.equal((await app.get("/diagnostics")).status, 404);
  assert.equal(app.incoming.length, 0);

  app.setResponse((res) => json(res, 200, {
    ...ready, secret: "private_fixture", pending_flows: [{ assignment_id: "private_assignment" }],
  }));
  const response = await app.get(`${statusPath}?path=/diagnostics`, { Authorization: "Bearer browser_fixture" });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(await response.json(), { alive: true, ...ready });
  assert.deepEqual(app.incoming.map(({ method, path }) => [method, path]), [["GET", "/healthz"], ["GET", "/readyz"]]);
  for (const { headers } of app.incoming) {
    assert.equal(headers.authorization, undefined);
    assert.equal(headers.cookie, undefined);
  }
});

test("Runtime 存活但上游 readyz 为 503 时，同时呈现未就绪和同步暂停", async (t) => {
  const app = await fixture(t);
  app.setResponse((res) => json(res, 503, { ...waiting, reason: "private_fixture" }));
  const response = await app.get();
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { alive: true, ...waiting });
  const page = await (await app.get("/")).text();
  assert.match(page, /id="edge-alive">存活/);
  assert.match(page, /id="edge-ready">未就绪/);
  assert.match(page, /id="edge-sync">已暂停/);
  assert.doesNotMatch(page, /private_fixture/);
});

test("无效 JSON、字段、条件、重定向及过大响应统一脱敏为 502", async (t) => {
  const app = await fixture(t);
  const cases = [
    (res) => res.writeHead(200, { "Content-Type": "text/html" }).end("private_fixture"),
    (res) => res.writeHead(200, { "Content-Type": "application/json" }).end("{private_fixture"),
    (res) => json(res, 200, { ...ready, state: "private_fixture" }),
    (res) => json(res, 503, ready),
    (res) => res.writeHead(307, { Location: "/diagnostics" }).end(),
    (res) => json(res, 200, { ...ready, extra: "z".repeat(40 * 1024) }),
  ];
  for (const handler of cases) {
    app.setResponse(handler);
    const response = await app.get();
    assert.equal(response.status, 502);
    assert.deepEqual(await response.json(), { error: "runtime_invalid_response" });
  }
  assert.ok(app.incoming.every(({ path }) => path === "/healthz" || path === "/readyz"));
  assert.match(await (await app.get("/")).text(), /Edge Runtime 返回的健康状态无效/);
});

test("超时返回受控 504 并释放上游读取", { timeout: 5_000 }, async (t) => {
  const app = await fixture(t);
  const closed = new Promise((resolve) => {
    app.setResponse((res) => {
      res.once("close", resolve);
      res.writeHead(200, { "Content-Type": "application/json" });
      res.write("{");
    });
  });
  const response = await app.get();
  assert.equal(response.status, 504);
  assert.deepEqual(await response.json(), { error: "runtime_timeout" });
  await closed;
});

test("Edge 停止后清除旧状态，同一端口恢复后通过重新检查表单获取就绪和同步暂停", async (t) => {
  const app = await fixture(t);
  const first = await (await app.get("/")).text();
  assert.match(first, /id="edge-ready">就绪/);
  assert.match(first, /id="edge-sync">可用/);
  await stop(app.edge);
  const unavailable = await app.get();
  assert.equal(unavailable.status, 503);
  assert.deepEqual(await unavailable.json(), { error: "runtime_unavailable" });

  const offline = await (await app.get("/")).text();
  assert.match(offline, /无法连接 Edge Runtime/);
  assert.match(offline, /id="edge-ready">未确认/);
  assert.match(offline, /id="edge-sync">未确认/);
  const retry = offline.match(/<form method="get" action="([^"]+)">\s*<button type="submit">重新检查<\/button>/);
  assert.ok(retry);
  app.setResponse((res) => json(res, 200, paused));
  await start(app.edge, app.port);
  const refreshed = await (await app.get(retry[1])).text();
  assert.match(refreshed, /id="edge-alive">存活/);
  assert.match(refreshed, /id="edge-ready">就绪/);
  assert.match(refreshed, /id="edge-sync">已暂停/);
  assert.doesNotMatch(refreshed, /无法连接 Edge Runtime/);
  assert.deepEqual(await (await app.get()).json(), { alive: true, ...paused });
});
