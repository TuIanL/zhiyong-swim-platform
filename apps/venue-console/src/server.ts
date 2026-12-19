import { createServer, type ServerResponse } from "node:http";
import { consolePort, loopbackHost } from "./config.js";

const mockStatus = { alive: true, ready: true, state: "ready", sync: "paused" };
const homepage = `<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>场馆控制台</title>
<main>
  <h1>场馆控制台</h1>
  <p>Mock 模式。当前展示合成状态。</p>
  <dl>
    <dt>运行状态</dt><dd>运行中</dd>
    <dt>本地账本</dt><dd>就绪</dd>
    <dt>云同步</dt><dd>已暂停</dd>
  </dl>
</main>
</html>`;

function json(response: ServerResponse, status: number, body: object): void {
  response.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  response.end(JSON.stringify(body));
}

const server = createServer((request, response) => {
  response.setHeader("Cache-Control", "no-store");
  response.setHeader("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'");
  response.setHeader("X-Content-Type-Options", "nosniff");

  const address = server.address();
  if (!address || typeof address === "string" || request.headers.host !== `${loopbackHost}:${address.port}`) {
    json(response, 400, { error: "invalid_host" });
    return;
  }

  if (request.method === "GET" && request.url === "/") {
    response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    response.end(homepage);
  } else if (request.method === "GET" && request.url === "/api/v1/console/mock-status") {
    json(response, 200, mockStatus);
  } else {
    json(response, 404, { error: "not_found" });
  }
});

try {
  server.listen(consolePort(process.env.VENUE_CONSOLE_PORT), loopbackHost, () => {
    const address = server.address();
    if (address && typeof address !== "string") {
      process.stdout.write(`Venue Console Mock: http://${address.address}:${address.port}\n`);
    }
  });
} catch (error) {
  process.stderr.write(`${error instanceof Error ? error.message : "启动场馆控制台失败"}\n`);
  process.exitCode = 1;
}
