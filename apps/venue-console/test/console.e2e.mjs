import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { once } from "node:events";
import { readFile, readdir } from "node:fs/promises";
import { createServer } from "node:net";
import { networkInterfaces } from "node:os";
import { createInterface } from "node:readline";
import { test } from "node:test";

const api = "/api/v1/console";

function excludes(text, secrets) {
  for (const secret of secrets) assert.equal(text.includes(secret), false, "发现凭据或会话标识");
}

test("独立进程仅在回环监听，Mock 登录和退出通过，凭据及会话标识未进入非授权输出", { timeout: 15_000 }, async (t) => {
  const key = randomBytes(32).toString("hex");
  const edgeToken = randomBytes(32).toString("hex");
  const secrets = [key, edgeToken];
  let edgeConnections = 0;
  const edge = createServer((socket) => { edgeConnections++; socket.destroy(); });
  edge.listen(0, "127.0.0.1");
  t.after(() => new Promise((resolve) => edge.close(resolve)));
  await once(edge, "listening");

  const child = spawn(process.execPath, ["dist/server.js"], {
    env: {
      ...process.env,
      VENUE_CONSOLE_PORT: "0",
      VENUE_CONSOLE_OPERATOR_KEY: key,
      VENUE_CONSOLE_EDGE_PORT: String(edge.address().port),
      EDGE_LOCAL_MEDIA_TOKEN: edgeToken,
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const closed = once(child, "close");
  let log = "";
  child.stdout.setEncoding("utf8").on("data", (chunk) => { log += chunk; });
  child.stderr.setEncoding("utf8").on("data", (chunk) => { log += chunk; });
  t.after(async () => {
    child.kill();
    await closed;
    excludes(log, secrets);
    assert.equal(edgeConnections, 0);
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
  await checked(`${api}/recordings/mock/content`, { headers: { ...headers, "Sec-Fetch-Site": "cross-site" } }, 403);
  await checked(`${api}/recordings`, { headers }, 404);
  await checked(`${api}/session`, { method: "DELETE", headers: { ...headers, Origin: origin } }, 204);
  await checked(`${api}/mock-status`, { headers }, 401);

  const externalV4 = Object.values(networkInterfaces()).flat().filter((entry) => entry.family === "IPv4" && !entry.internal);
  for (const { address } of externalV4) {
    await assert.rejects(fetch(`http://${address}:${new URL(origin).port}`, { signal: AbortSignal.timeout(1_000) }));
  }
});
