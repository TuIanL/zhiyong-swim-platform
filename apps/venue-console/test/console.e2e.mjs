import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { request } from "node:http";
import { networkInterfaces } from "node:os";
import { createInterface } from "node:readline";
import { test } from "node:test";

function requestWithHost(origin, host) {
  return new Promise((resolve, reject) => {
    const req = request(origin, { headers: { Host: host } }, (response) => {
      response.resume();
      resolve(response.statusCode);
    });
    req.on("error", reject);
    req.end();
  });
}

test("构建后的入口可在回环访问，且其他地址无法连接", { timeout: 10_000 }, async (t) => {
  const child = spawn(process.execPath, ["dist/server.js"], {
    env: { ...process.env, VENUE_CONSOLE_PORT: "0" },
    stdio: ["ignore", "pipe", "inherit"],
  });
  const closed = once(child, "close");
  t.after(async () => {
    child.kill();
    await closed;
  });

  const lines = createInterface({ input: child.stdout });
  t.after(() => lines.close());
  const origin = await Promise.race([
    once(lines, "line").then(([line]) => line.replace("Venue Console Mock: ", "")),
    closed.then(([code, signal]) => { throw new Error(`服务退出：${code ?? signal}`); }),
  ]);
  const { hostname, port } = new URL(origin);
  assert.equal(hostname, "127.0.0.1");

  const page = await fetch(origin);
  assert.equal(page.status, 200);
  assert.match(await page.text(), /<html lang="zh-CN">[\s\S]+Mock 模式/);
  const status = await fetch(`${origin}/api/v1/console/mock-status`);
  assert.equal(status.status, 200);
  assert.deepEqual(await status.json(), { alive: true, ready: true, state: "ready", sync: "paused" });
  assert.equal((await fetch(`${origin}/api/v1/console/recordings`)).status, 404);
  assert.equal(await requestWithHost(origin, `localhost:${port}`), 400);

  const externalV4 = Object.values(networkInterfaces()).flat().filter(
    (entry) => entry.family === "IPv4" && !entry.internal,
  );
  for (const { address } of externalV4) {
    await assert.rejects(fetch(`http://${address}:${port}`, { signal: AbortSignal.timeout(1_000) }));
  }
});
