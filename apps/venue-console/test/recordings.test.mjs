import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { test } from "node:test";
import { createConsoleServer } from "../dist/app.js";
import { mediaToken } from "../dist/recordings.js";

const key = "m".repeat(48);
const token = "local-directory-test-token-0123456789";
const api = "/api/v1/console/recordings";
const provider = "/v1/local/recordings";
const id = (number) => `00000000-0000-4000-8000-${String(number).padStart(12, "0")}`;
const records = [3, 2, 1].map((number) => ({
  file_id: id(number), device_id: id(70), occurred_at: "2026-12-19T08:00:00.250000Z",
  expected_size_bytes: 1200 + number, capture_id: id(200 + number), expected_sha256: "private-digest",
  content_url: "https://foreign.example/private", verification_url: "/diagnostics",
}));
const cursorFor = (entry) => `${entry.occurred_at}|${entry.file_id}`;

function respond(response, status, body, headers = {}) {
  response.writeHead(status, { "Content-Type": "application/json", ...headers }).end(JSON.stringify(body));
}

async function listen(server, t) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => new Promise((resolve) => server.close(resolve)));
  return server.address().port;
}

async function fixture(t, credential = token) {
  const requests = [];
  let handler = (_req, res) => respond(res, 200, { items: [], next_cursor: null });
  const edge = createServer((req, res) => {
    requests.push({ method: req.method, url: req.url, headers: req.headers });
    if (req.url === "/healthz") return respond(res, 200, { alive: true });
    if (req.url === "/readyz") return respond(res, 200, { ready: true, state: "ready", sync: "paused" });
    return handler(req, res);
  });
  const edgePort = await listen(edge, t);
  const app = createConsoleServer(key, undefined, edgePort, credential || undefined);
  const origin = `http://127.0.0.1:${await listen(app, t)}`;
  const auth = await fetch(`${origin}/api/v1/console/session`, {
    method: "POST", headers: { "Content-Type": "application/json", Origin: origin }, body: JSON.stringify({ key }),
  });
  assert.equal(auth.status, 204);
  const cookie = auth.headers.get("set-cookie").split(";", 1)[0];
  return {
    origin, requests, edge,
    setHandler: (value) => { handler = value; },
    get: (path = api, headers = {}) => fetch(origin + path, { headers: { Cookie: cookie, ...headers } }),
  };
}

test("录像目录保护会话、本机 Host 和同源边界，拒绝时没有上游访问", async (t) => {
  const app = await fixture(t);
  assert.equal((await fetch(app.origin + api)).status, 401);
  assert.match(await (await fetch(`${app.origin}/recordings`)).text(), /id="login"/);
  assert.equal((await app.get(api, { "Sec-Fetch-Site": "cross-site" })).status, 403);
  assert.equal((await app.get("/recordings", { Origin: "http://127.0.0.1:9" })).status, 403);
  assert.equal(app.requests.length, 0);
});

test("依照 Edge 顺序与不透明游标分页，末页无重复并使用 file_id 构造同源路径", async (t) => {
  const app = await fixture(t);
  app.setHandler((req, res) => {
    const url = new URL(req.url, app.origin);
    const cursor = url.searchParams.get("cursor");
    const start = cursor === null ? 0 : records.findIndex((item) => cursorFor(item) === cursor) + 1;
    const count = Number(url.searchParams.get("limit"));
    const items = records.slice(start, start + count);
    const next_cursor = start + count < records.length ? cursorFor(items.at(-1)) : null;
    respond(res, 200, { items, next_cursor, extra: "private-fixture" });
  });

  const collected = [];
  let cursor = null;
  for (let index = 0; index < records.length; index++) {
    const query = new URLSearchParams({ limit: "1" });
    if (cursor) query.set("cursor", cursor);
    const page = await app.get(`${api}?${query}`, { Authorization: "Bearer browser-credential" });
    assert.equal(page.status, 200);
    assert.equal(page.headers.get("cache-control"), "no-store");
    const { items, next_cursor } = await page.json();
    assert.equal(items.length, 1);
    const [item] = items;
    const source = records[index];
    assert.deepEqual(item, {
      file_id: source.file_id, device_id: source.device_id, occurred_at: source.occurred_at,
      expected_size_bytes: source.expected_size_bytes, content_url: `${api}/${source.file_id}/content`,
    });
    assert.equal(new URL(item.content_url, app.origin).origin, app.origin);
    collected.push(item.file_id);
    cursor = next_cursor;
  }
  assert.deepEqual(collected, records.map(({ file_id }) => file_id));
  assert.equal(new Set(collected).size, 3);
  assert.equal(cursor, null);
  for (const request of app.requests) {
    assert.equal(request.method, "GET");
    assert.ok(request.url.startsWith(`${provider}?`));
    assert.equal(request.headers.authorization, `Bearer ${token}`);
    assert.equal(request.headers.cookie, undefined);
  }

  const first = await (await app.get("/recordings?limit=2")).text();
  assert.match(first, /预期大小/);
  assert.match(first, /1,203 字节/);
  assert.ok(first.indexOf(records[0].file_id) < first.indexOf(records[1].file_id));
  const next = first.match(/rel="next" href="([^"]+)"/)[1].replaceAll("&amp;", "&");
  const last = await (await app.get(next)).text();
  assert.ok(last.includes(records[2].file_id));
  assert.doesNotMatch(last, /rel="next"|foreign\.example|private-digest/);
});

test("空列表为成功空态，使用默认 limit=20 并保留末页标记", async (t) => {
  const app = await fixture(t);
  const empty = await app.get();
  assert.equal(empty.status, 200);
  assert.deepEqual(await empty.json(), { items: [], next_cursor: null });
  assert.equal(app.requests[0].url, `${provider}?limit=20`);
  const page = await app.get("/recordings");
  assert.equal(page.status, 200);
  assert.match(await page.text(), /暂无已发布录像/);
});

test("非法、重复及未知分页参数在上游前拒绝，opaque 游标校验结果可映射", async (t) => {
  const app = await fixture(t);
  for (const query of ["limit=0", "limit=51", "limit=1&limit=2", "limit=%2b1", "limit=1&", "cursor=bad", "cursor=%ZZ", "external=x"]) {
    const response = await app.get(`${api}?${query}`);
    assert.equal(response.status, 400);
    assert.deepEqual(await response.json(), { error: "invalid_recording_query" });
  }
  assert.equal(app.requests.length, 0);
  app.setHandler((_req, res) => respond(res, 400, { error: "private-upstream-detail" }));
  const invalid = await app.get(`${api}?cursor=${"x".repeat(64)}`);
  assert.equal(invalid.status, 400);
  assert.deepEqual(await invalid.json(), { error: "invalid_recording_query" });
});

test("媒体关闭、Token 失配和未就绪均脱敏，控制台登录仍有效", async (t) => {
  const app = await fixture(t);
  for (const [edge, status, error] of [[404, 503, "media_unavailable"], [401, 502, "media_unavailable"], [503, 503, "runtime_not_ready"]]) {
    app.setHandler((_req, res) => respond(res, edge, { error: `private-${token}` }, { "WWW-Authenticate": "Bearer" }));
    const response = await app.get();
    assert.equal(response.status, status);
    assert.equal(response.headers.has("www-authenticate"), false);
    assert.deepEqual(await response.json(), { error });
    const page = await app.get("/recordings");
    assert.equal(page.status, status);
    assert.doesNotMatch(await page.text(), /private-|暂无已发布录像|id="login"/);
    assert.equal((await app.get("/api/v1/console/status")).status, 200);
  }
});

test("录像目录区分媒体繁忙和 Runtime 未就绪，恢复后可用原会话重试", async (t) => {
  const app = await fixture(t);
  const cases = [
    ["media_busy", "media_busy", "媒体服务繁忙，请稍后重试。"],
    ["server_busy", "media_busy", "媒体服务繁忙，请稍后重试。"],
    ["recordings_unavailable", "runtime_not_ready", "Edge Runtime 未就绪。"],
  ];
  for (const [edgeError, consoleError, message] of cases) {
    app.setHandler((_req, res) => respond(res, 503, { error: edgeError, detail: "private-fixture" }));
    const response = await app.get();
    assert.equal(response.status, 503);
    assert.deepEqual(await response.json(), { error: consoleError });

    const page = await app.get("/recordings");
    assert.equal(page.status, 503);
    const text = await page.text();
    assert.ok(text.includes(message));
    assert.match(text, /重新打开目录/);
    assert.doesNotMatch(text, /private-fixture|暂无已发布录像|id="login"/);
    if (consoleError === "media_busy") {
      assert.doesNotMatch(text, /未就绪/);
      const health = await app.get("/api/v1/console/status");
      assert.equal(health.status, 200);
      assert.equal((await health.json()).ready, true);
    } else {
      assert.doesNotMatch(text, /媒体服务繁忙/);
    }
  }

  app.setHandler((_req, res) => respond(res, 200, { items: [], next_cursor: null }));
  const recovered = await app.get();
  assert.equal(recovered.status, 200);
  assert.deepEqual(await recovered.json(), { items: [], next_cursor: null });
});

test("缺少配置直接显示媒体不可用，关闭上游时区分连接错误", async (t) => {
  const missing = await fixture(t, "");
  assert.equal((await missing.get()).status, 503);
  assert.equal(missing.requests.length, 0);
  const stopped = await fixture(t);
  await new Promise((resolve) => stopped.edge.close(resolve));
  const response = await stopped.get();
  assert.equal(response.status, 503);
  assert.deepEqual(await response.json(), { error: "media_unavailable" });
});

test("错误上游 JSON、重复标识和无效 id 不会生成链接或泄露内部数据", async (t) => {
  const app = await fixture(t);
  for (const items of [[{ ...records[0], file_id: "../diagnostics" }], [records[0], records[0]]]) {
    app.setHandler((_req, res) => respond(res, 200, { items, next_cursor: null }));
    const response = await app.get();
    assert.equal(response.status, 502);
    assert.deepEqual(await response.json(), { error: "invalid_recording_response" });
  }
});

test("媒体 Token 可缺省，配置时须符合 32 字符下限和 Bearer 格式", () => {
  const minimum = "t".repeat(32);
  assert.equal(mediaToken(undefined), undefined);
  assert.equal(mediaToken(""), undefined);
  assert.throws(() => mediaToken("t".repeat(31)), /EDGE_LOCAL_MEDIA_TOKEN.*32/);
  assert.equal(mediaToken(minimum), minimum);
  assert.equal(mediaToken(token), token);
  assert.throws(() => mediaToken(`${minimum}\n`), (error) => error.message === "EDGE_LOCAL_MEDIA_TOKEN 格式无效");
});
