import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { once } from "node:events";
import { readFile, readdir } from "node:fs/promises";
import { createServer } from "node:http";
import { networkInterfaces } from "node:os";
import { createInterface } from "node:readline";
import { test } from "node:test";

const api = "/api/v1/console";

function excludes(text, secrets) {
  for (const secret of secrets) assert.equal(text.includes(secret), false, "发现凭据或会话标识");
}

function startConsole(env) {
  return spawn(process.execPath, ["dist/server.js"], {
    env: { ...process.env, VENUE_CONSOLE_PORT: "0", ...env },
    stdio: ["ignore", "pipe", "pipe"],
  });
}

test("独立进程仅在回环监听，Mock 登录和退出通过，凭据及会话标识未进入非授权输出", { timeout: 15_000 }, async (t) => {
  const key = randomBytes(32).toString("hex");
  const edgeToken = randomBytes(32).toString("hex");
  const secrets = [key, edgeToken];

  const child = startConsole({
    VENUE_CONSOLE_OPERATOR_KEY: key,
    VENUE_CONSOLE_EDGE_PORT: undefined,
    EDGE_LOCAL_MEDIA_TOKEN: edgeToken,
  });
  const closed = once(child, "close");
  let log = "";
  child.stdout.setEncoding("utf8").on("data", (chunk) => { log += chunk; });
  child.stderr.setEncoding("utf8").on("data", (chunk) => { log += chunk; });
  t.after(async () => {
    child.kill();
    await closed;
    excludes(log, secrets);
  });

  const lines = createInterface({ input: child.stdout });
  t.after(() => lines.close());
  const origin = await Promise.race([
    once(lines, "line").then(([line]) => line.replace("Venue Console Mock: ", "")),
    closed.then(([code, signal]) => { throw new Error(`服务退出：${code ?? signal}`); }),
  ]);
  assert.equal(new URL(origin).hostname, "127.0.0.1");
  excludes(origin, secrets);
  excludes(child.spawnargs.join(" "), secrets);
  if (process.platform === "linux") excludes(await readFile(`/proc/${child.pid}/cmdline`, "utf8"), secrets);
  for (const artifact of await readdir("dist")) excludes(await readFile(`dist/${artifact}`, "utf8"), secrets);

  async function checked(path, options, expected) {
    const response = await fetch(origin + path, options);
    assert.equal(response.status, expected);
    excludes(response.url, secrets);
    for (const [header, value] of response.headers) {
      excludes(value, header === "set-cookie" ? [key, edgeToken] : secrets);
    }
    const body = await response.text();
    excludes(body, secrets);
    return { body, headers: response.headers };
  }

  const unauthenticated = await checked("/", {}, 200);
  assert.match(unauthenticated.body, /<html lang="zh-CN">[\s\S]+id="login"/);
  const browser = await checked("/console.js", {}, 200);
  assert.match(browser.body, /\/api\/v1\/console\/session/);
  const denied = await checked(`${api}/mock-status`, {}, 401);
  assert.deepEqual(JSON.parse(denied.body), { error: "session_required" });
  await checked(`${api}/session`, {
    method: "POST", headers: { Origin: origin, "Content-Type": "application/json" },
    body: JSON.stringify({ key: edgeToken }),
  }, 401);

  const accepted = await checked(`${api}/session`, {
    method: "POST", headers: { Origin: origin, "Content-Type": "application/json" },
    body: JSON.stringify({ key }),
  }, 204);
  const cookie = accepted.headers.get("set-cookie")?.split(";", 1)[0];
  assert.ok(cookie?.startsWith("venue_session="));
  secrets.push(cookie.slice("venue_session=".length));
  const headers = { Cookie: cookie };
  assert.match((await checked("/", { headers }, 200)).body, /Mock 模式 · 本机只读/);
  await checked(`${api}/mock-status`, { headers }, 200);
  await checked(`${api}/status`, { headers }, 200);
  await checked(`${api}/recordings/mock/content`, { headers: { ...headers, "Sec-Fetch-Site": "cross-site" } }, 403);
  await checked(`${api}/recordings`, { headers }, 503);
  await checked(`${api}/session`, { method: "DELETE", headers: { ...headers, Origin: origin } }, 204);
  await checked(`${api}/mock-status`, { headers }, 401);

  const externalV4 = Object.values(networkInterfaces()).flat().filter((entry) => entry.family === "IPv4" && !entry.internal);
  for (const { address } of externalV4) {
    await assert.rejects(fetch(`http://${address}:${new URL(origin).port}`, { signal: AbortSignal.timeout(1_000) }));
  }
});

test("31 字符媒体 Token 和与操作员密钥相同的 Token 均拒绝启动", { timeout: 10_000 }, async (t) => {
  const key = randomBytes(16).toString("hex");
  for (const runtimePort of [undefined, "8765"]) {
    for (const [token, expected] of [
      [key.slice(1), /EDGE_LOCAL_MEDIA_TOKEN.*32/],
      [key, /VENUE_CONSOLE_OPERATOR_KEY.*EDGE_LOCAL_MEDIA_TOKEN.*不同值/],
    ]) {
      const child = startConsole({
        VENUE_CONSOLE_OPERATOR_KEY: key,
        VENUE_CONSOLE_EDGE_PORT: runtimePort,
        EDGE_LOCAL_MEDIA_TOKEN: token,
      });
      t.after(() => { child.kill(); });
      let output = "";
      let errors = "";
      child.stdout.setEncoding("utf8").on("data", (chunk) => { output += chunk; });
      child.stderr.setEncoding("utf8").on("data", (chunk) => { errors += chunk; });
      assert.deepEqual(await once(child, "close"), [1, null]);
      assert.equal(output, "");
      excludes(errors, [key, token]);
      assert.match(errors, expected);
    }
  }
});

test("连接 Runtime 时可用 32 字符媒体 Token，缺省时仍可查看健康状态", { timeout: 15_000 }, async (t) => {
  const key = randomBytes(32).toString("hex");
  const token = randomBytes(16).toString("hex");
  const mediaRequests = [];
  const edge = createServer((req, res) => {
    res.setHeader("Content-Type", "application/json");
    if (req.url === "/healthz") return res.end(JSON.stringify({ alive: true }));
    if (req.url === "/readyz") return res.end(JSON.stringify({ ready: true, state: "ready", sync: "paused" }));
    mediaRequests.push(req.headers.authorization === `Bearer ${token}`);
    return res.end(JSON.stringify({ items: [], next_cursor: null }));
  });
  edge.listen(0, "127.0.0.1");
  t.after(() => new Promise((resolve) => edge.close(resolve)));
  await once(edge, "listening");

  for (const configured of [undefined, token]) {
    await t.test(configured ? "已配置 Token" : "缺少 Token", async (mode) => {
      const child = startConsole({
        VENUE_CONSOLE_OPERATOR_KEY: key,
        VENUE_CONSOLE_EDGE_PORT: String(edge.address().port),
        EDGE_LOCAL_MEDIA_TOKEN: configured,
      });
      const closed = once(child, "close");
      mode.after(async () => {
        child.kill();
        await closed;
      });
      const lines = createInterface({ input: child.stdout });
      mode.after(() => lines.close());
      const origin = await Promise.race([
        once(lines, "line").then(([line]) => line.replace("Venue Console: ", "")),
        closed.then(([code, signal]) => { throw new Error(`服务退出：${code ?? signal}`); }),
      ]);
      const login = await fetch(`${origin}${api}/session`, {
        method: "POST",
        headers: { Origin: origin, "Content-Type": "application/json" },
        body: JSON.stringify({ key }),
      });
      assert.equal(login.status, 204);
      const headers = { Cookie: login.headers.get("set-cookie").split(";", 1)[0] };
      const health = await fetch(`${origin}${api}/status`, { headers });
      assert.equal(health.status, 200);
      assert.deepEqual(await health.json(), { alive: true, ready: true, state: "ready", sync: "paused" });
      const directory = await fetch(`${origin}${api}/recordings`, { headers });
      if (configured) {
        assert.equal(directory.status, 200);
        assert.deepEqual(await directory.json(), { items: [], next_cursor: null });
        assert.deepEqual(mediaRequests, [true]);
      } else {
        const content = await fetch(`${origin}${api}/recordings/00000000-0000-4000-8000-000000000001/content`, { headers });
        for (const response of [directory, content]) {
          assert.equal(response.status, 503);
          assert.deepEqual(await response.json(), { error: "media_unavailable" });
        }
        assert.deepEqual(mediaRequests, []);
      }
    });
  }
});
