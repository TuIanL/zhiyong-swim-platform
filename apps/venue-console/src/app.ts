import { readFileSync } from "node:fs";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { loopbackHost } from "./config.js";
import { LocalSessions, readSessionCookie, sessionCookie } from "./session.js";

const api = "/api/v1/console/";
const sessionPath = `${api}session`;
const mockStatus = { alive: true, ready: true, state: "ready", sync: "paused" };
const bodyLimit = 1024;
const browserJs = readFileSync(new URL("./browser.js", import.meta.url));

function homepage(authorized: boolean): string {
  const content = authorized ? `
    <p>Mock 模式 · 本机只读</p>
    <dl>
      <dt>运行状态</dt><dd>运行中</dd>
      <dt>本地账本</dt><dd>就绪</dd>
      <dt>云同步</dt><dd>已暂停</dd>
    </dl>
    <button id="logout" type="button">退出</button>` : `
    <form id="login" method="post" action="${sessionPath}">
      <label for="key">本机操作密钥</label>
      <input id="key" name="key" type="password" required maxlength="128" autocomplete="current-password">
      <button type="submit">登录</button>
    </form>`;
  return `<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>场馆控制台</title>
<script src="/console.js" type="module"></script>
<main>
  <h1>场馆控制台</h1>
  ${content}
  <p id="message" role="status"></p>
</main>
</html>`;
}

function error(response: ServerResponse, status: number, code: string): void {
  response.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  response.end(JSON.stringify({ error: code }));
}

function limited(response: ServerResponse, seconds: number): void {
  response.setHeader("Retry-After", seconds);
  response.setHeader("Connection", "close");
  error(response, 429, "login_rate_limited");
}

async function readKey(request: IncomingMessage): Promise<string | undefined> {
  const chunks: Buffer[] = [];
  for await (const chunk of request) chunks.push(chunk);
  try {
    const value: unknown = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    if (value && typeof value === "object" && "key" in value && typeof value.key === "string") {
      return value.key;
    }
  } catch {
    // 无效 JSON 使用固定错误响应。
  }
  return undefined;
}

async function login(request: IncomingMessage, response: ServerResponse, sessions: LocalSessions): Promise<void> {
  const retryAfter = sessions.retryAfter();
  if (retryAfter) return limited(response, retryAfter);
  const contentType = request.headers["content-type"]?.split(";", 1)[0]?.trim().toLowerCase();
  if (contentType !== "application/json") {
    response.setHeader("Connection", "close");
    return error(response, 415, "json_required");
  }
  // 只接收已知长度的 JSON。由 HTTP 解析器执行消息边界，读取前限制上限。
  const length = Number(request.headers["content-length"]);
  if (!Number.isSafeInteger(length) || length < 1 || length > bodyLimit) {
    response.setHeader("Connection", "close");
    return error(response, length > bodyLimit ? 413 : 400, "invalid_login_body");
  }
  const key = await readKey(request);
  if (key === undefined) return error(response, 400, "invalid_login_body");
  const result = sessions.login(key);
  if (result.kind === "limited") return limited(response, result.retryAfter);
  if (result.kind === "invalid") return error(response, 401, "invalid_credentials");
  response.writeHead(204, { "Set-Cookie": sessionCookie(result.id) }).end();
}

export function createConsoleServer(key: string, now?: () => number) {
  const sessions = new LocalSessions(key, now);
  const server = createServer({ headersTimeout: 5_000, requestTimeout: 10_000, connectionsCheckingInterval: 1_000 });
  server.on("request", (request, response) => {
    response.setHeader("Cache-Control", "no-store");
    response.setHeader("Content-Security-Policy", "default-src 'none'; script-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'");
    response.setHeader("Cross-Origin-Resource-Policy", "same-origin");
    response.setHeader("X-Content-Type-Options", "nosniff");

    const address = server.address();
    if (!address || typeof address === "string") return error(response, 400, "invalid_host");
    const canonical = new URL(`http://${loopbackHost}:${address.port}`);
    const [host, extraHost] = request.headersDistinct.host ?? [];
    if (host !== canonical.host || extraHost) return error(response, 400, "invalid_host");

    const path = request.url?.split("?", 1)[0];
    const [origin, extraOrigin] = request.headersDistinct.origin ?? [];
    const [fetchSite, extraFetchSite] = request.headersDistinct["sec-fetch-site"] ?? [];
    const sameOrigin = origin === canonical.origin && !extraOrigin;
    const crossOrigin = (origin !== undefined && !sameOrigin) || extraFetchSite !== undefined
      || (fetchSite !== undefined && fetchSite !== "same-origin" && fetchSite !== "none");
    const authorized = sessions.authorized(readSessionCookie(request.headers.cookie));

    if (request.method === "GET" && path === "/") {
      response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" }).end(homepage(authorized && !crossOrigin));
      return;
    }
    if (request.method === "GET" && path === "/console.js") {
      response.writeHead(200, { "Content-Type": "text/javascript; charset=utf-8" }).end(browserJs);
      return;
    }
    if (!path?.startsWith(api)) return error(response, 404, "not_found");
    if (crossOrigin) return error(response, 403, "invalid_origin");
    if (path === sessionPath && (request.method === "POST" || request.method === "DELETE")) {
      if (!sameOrigin) return error(response, 403, "invalid_origin");
      if (request.method === "POST") {
        void login(request, response, sessions).catch(() => {
          if (!response.headersSent && !response.destroyed) error(response, 400, "invalid_login_body");
        });
        return;
      }
      if (!authorized) return error(response, 401, "session_required");
      sessions.logout();
      response.writeHead(204, { "Set-Cookie": sessionCookie() }).end();
      return;
    }
    if (!authorized) return error(response, 401, "session_required");
    if (request.method === "GET" && path === `${api}mock-status`) {
      response.writeHead(200, { "Content-Type": "application/json; charset=utf-8" }).end(JSON.stringify(mockStatus));
      return;
    }
    error(response, 404, "not_found");
  });
  return server;
}
