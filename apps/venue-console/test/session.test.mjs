import assert from "node:assert/strict";
import { once } from "node:events";
import { request } from "node:http";
import { test } from "node:test";
import { createConsoleServer } from "../dist/app.js";
import { LocalSessions, operatorKey } from "../dist/session.js";

const key = "s".repeat(48);
const api = "/api/v1/console";
const statusPath = `${api}/mock-status`;
const sessionPath = `${api}/session`;

async function fixture(t) {
  let now = 0;
  const server = createConsoleServer(key, () => now);
  server.listen(0, "127.0.0.1");
  t.after(() => new Promise((resolve) => server.close(resolve)));
  await once(server, "listening");
  const origin = `http://127.0.0.1:${server.address().port}`;
  return {
    origin,
    advance: (ms) => { now += ms; },
    get: (path, headers = {}) => fetch(origin + path, { headers }),
    logout: (cookie, site = origin) => fetch(origin + sessionPath, { method: "DELETE", headers: { Cookie: cookie, Origin: site } }),
    login: (candidate, site = origin) => fetch(origin + sessionPath, {
      method: "POST",
      headers: { "Content-Type": "application/json", Origin: site },
      body: JSON.stringify({ key: candidate }),
    }),
  };
}

function cookieFrom(response) {
  const header = response.headers.get("set-cookie");
  assert.ok(header);
  return header.split(";", 1)[0];
}

test("配置缺失、过短或含空白时拒绝启动配置", () => {
  assert.equal(operatorKey(key), key);
  for (const input of [undefined, "", "s".repeat(31), `${key}\n`, ` ${key}`, "s".repeat(129)]) {
    assert.throws(() => operatorKey(input), /VENUE_CONSOLE_OPERATOR_KEY/);
  }
});

test("无会话与错误密钥被拒绝，成功后使用仅本机 Cookie 读取合成状态", async (t) => {
  const app = await fixture(t);
  assert.equal((await app.get(statusPath)).status, 401);
  assert.equal((await app.get(statusPath, { Cookie: "venue_session=invalid" })).status, 401);
  const page = await app.get("/");
  assert.match(await page.text(), /type="password"/);
  const denied = await app.login("invalid");
  assert.equal(denied.status, 401);
  assert.equal(denied.headers.has("set-cookie"), false);
  const signedIn = await app.login(key);
  assert.equal(signedIn.status, 204);
  const cookie = cookieFrom(signedIn);
  assert.ok(/^venue_session=[a-f0-9]{64}$/.test(cookie));
  const options = signedIn.headers.get("set-cookie").split("; ").slice(1);
  assert.deepEqual(options, ["Path=/", "HttpOnly", "SameSite=Strict", "Max-Age=1800"]);
  const status = await app.get(statusPath, { Cookie: cookie });
  assert.equal(status.status, 200);
  assert.equal(status.headers.get("cache-control"), "no-store");
  assert.deepEqual(await status.json(), { alive: true, ready: true, state: "ready", sync: "paused" });
  const forbiddenWrite = await fetch(app.origin + statusPath, { method: "PUT", headers: { Cookie: cookie } });
  assert.equal(forbiddenWrite.status, 404);
  assert.equal((await app.get(statusPath, { Cookie: `${cookie}; ${cookie}` })).status, 401);
});

test("会话绝对期限为 30 分钟，正常读取不会延长期限", async (t) => {
  const app = await fixture(t);
  const Cookie = cookieFrom(await app.login(key));
  app.advance(1_799_999);
  assert.equal((await app.get(statusPath, { Cookie })).status, 200);
  app.advance(1);
  assert.equal((await app.get(statusPath, { Cookie })).status, 401);
  assert.equal((await app.logout(Cookie)).status, 401);
  assert.match(await (await app.get("/", { Cookie })).text(), /id="login"/);
});

test("新登录替换旧会话，退出销毁当前会话，另一个服务实例无法复用旧 Cookie", async (t) => {
  const app = await fixture(t);
  const previous = cookieFrom(await app.login(key));
  const current = cookieFrom(await app.login(key));
  assert.ok(previous !== current);
  assert.equal((await app.get(statusPath, { Cookie: previous })).status, 401);
  const restarted = await fixture(t);
  assert.equal((await restarted.get(statusPath, { Cookie: current })).status, 401);
  const logout = await app.logout(current);
  assert.equal(logout.status, 204);
  assert.equal(logout.headers.get("set-cookie"), "venue_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0");
  assert.equal((await app.get(statusPath, { Cookie: current })).status, 401);
});

test("错误 Host、缺失和跨源 Origin、跨源媒体请求均被拒绝", async (t) => {
  const app = await fixture(t);
  const localhost = `localhost:${new URL(app.origin).port}`;
  const invalidHost = await new Promise((resolve, reject) => {
    const req = request(app.origin + statusPath, { headers: { Host: localhost } }, (response) => {
      response.resume();
      resolve(response.statusCode);
    });
    req.on("error", reject);
    req.end();
  });
  assert.equal(invalidHost, 400);
  assert.equal((await app.login(key, "http://127.0.0.1:1")).status, 403);
  assert.equal((await app.login(key, "null")).status, 403);
  assert.equal((await fetch(app.origin + sessionPath, { method: "POST", body: "{}" })).status, 403);

  const Cookie = cookieFrom(await app.login(key));
  const foreign = "http://127.0.0.1:1";
  assert.equal((await app.logout(Cookie, foreign)).status, 403);
  assert.equal((await fetch(app.origin + sessionPath, { method: "DELETE", headers: { Cookie } })).status, 403);
  for (const site of ["same-site", "cross-site"]) {
    const media = await app.get(`${api}/recordings/mock/content?range=sample`, { Cookie, "Sec-Fetch-Site": site });
    assert.equal(media.status, 403);
    assert.equal(media.headers.get("cross-origin-resource-policy"), "same-origin");
    assert.match(media.headers.get("content-security-policy"), /frame-ancestors 'none'/);
  }
  assert.equal((await app.get(statusPath, { Cookie, Origin: foreign })).status, 403);
  assert.equal((await app.get(statusPath, { Cookie })).status, 200);
});

test("登录失败 5 次触发 429，30 秒后解封，下一组退避 60 秒，成功后重置", async (t) => {
  const app = await fixture(t);
  for (const wait of [30, 60]) {
    for (let attempt = 0; attempt < 5; attempt++) assert.equal((await app.login("invalid")).status, 401);
    const blocked = await app.login(key);
    assert.equal(blocked.status, 429);
    assert.equal(blocked.headers.get("retry-after"), String(wait));
    assert.equal(blocked.headers.has("set-cookie"), false);
    app.advance(wait * 1_000 - 1);
    assert.equal((await app.login(key)).headers.get("retry-after"), "1");
    app.advance(1);
  }
  assert.equal((await app.login(key)).status, 204);
  for (let attempt = 0; attempt < 5; attempt++) assert.equal((await app.login("invalid")).status, 401);
  assert.equal((await app.login(key)).headers.get("retry-after"), "30");
});

test("退避上限为 300 秒，15 分钟无失败后恢复初始计数", () => {
  let now = 0;
  const sessions = new LocalSessions(key, () => now);
  for (const delay of [30, 60, 120, 240, 300, 300]) {
    for (let attempt = 0; attempt < 5; attempt++) assert.equal(sessions.login("invalid").kind, "invalid");
    assert.equal(sessions.retryAfter(), delay);
    now += delay * 1_000;
  }
  now += 15 * 60_000;
  for (let attempt = 0; attempt < 5; attempt++) assert.equal(sessions.login("invalid").kind, "invalid");
  assert.equal(sessions.retryAfter(), 30);
});

test("畸形、超长和非 JSON 请求只得到固定错误", async (t) => {
  const app = await fixture(t);
  for (const [body, type, expected] of [["{", "application/json", 400], [key.repeat(30), "application/json", 413], [key, "text/plain", 415]]) {
    const response = await fetch(app.origin + sessionPath, {
      method: "POST", headers: { "Content-Type": type, Origin: app.origin }, body,
    });
    assert.equal(response.status, expected);
    assert.equal((await response.text()).includes(key), false);
  }
  assert.equal((await app.login(key)).status, 204);
});
