import { readFileSync } from "node:fs";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { loopbackHost } from "./config.js";
import { healthErrorStatus, healthView } from "./health-view.js";
import { type HealthReading, mockHealth, readHealth } from "./health.js";
import { streamRecording } from "./playback.js";
import { playbackView, recordingsView } from "./recordings-view.js";
import { isRecordingId, readRecordings, recordingsApi, recordingsPage } from "./recordings.js";
import { LocalSessions, readSessionCookie, sessionCookie } from "./session.js";

const api = "/api/v1/console/";
const sessionPath = `${api}session`;
const bodyLimit = 1024;
const browserJs = readFileSync(new URL("./browser.js", import.meta.url));

function homepage(): string {
  return documentPage(`
    <form id="login" method="post" action="${sessionPath}">
      <label for="key">本机操作密钥</label>
      <input id="key" name="key" type="password" required maxlength="128" autocomplete="current-password">
      <button type="submit">登录</button>
    </form>`);
}

function documentPage(content: string): string {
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
  json(response, status, { error: code });
}

function json(response: ServerResponse, status: number, body: object): void {
  response.writeHead(status, { "Content-Type": "application/json; charset=utf-8" }).end(JSON.stringify(body));
}

function html(response: ServerResponse, body: string, status = 200): void {
  response.writeHead(status, { "Content-Type": "text/html; charset=utf-8" }).end(body);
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

export function createConsoleServer(key: string, now?: () => number, runtimePort?: number, token?: string) {
  const sessions = new LocalSessions(key, now);
  const server = createServer({ headersTimeout: 5_000, requestTimeout: 10_000, connectionsCheckingInterval: 1_000 });

  async function sendRead<T>(
    response: ServerResponse,
    sessionId: string | undefined,
    page: boolean,
    read: (signal: AbortSignal) => Promise<T>,
    render: (result: T) => void,
  ): Promise<void> {
    const controller = new AbortController();
    response.once("close", () => controller.abort());
    const reading = await read(controller.signal);
    if (response.destroyed) return;
    if (!sessions.authorized(sessionId)) {
      if (page) return html(response, homepage());
      return error(response, 401, "session_required");
    }
    render(reading);
  }

  function sendHealth(response: ServerResponse, sessionId: string | undefined, page: boolean): Promise<void> {
    return sendRead(response, sessionId, page, (signal) => readHealth(runtimePort, signal), (reading: HealthReading) => {
      if (page) return html(response, documentPage(healthView(reading, runtimePort === undefined)));
      json(response, "error" in reading ? healthErrorStatus[reading.error] : 200, reading);
    });
  }

  function sendDirectory(response: ServerResponse, sessionId: string | undefined, page: boolean, query: string): Promise<void> {
    return sendRead(response, sessionId, page, (signal) => readRecordings(runtimePort, token, query, signal), ({ result, limit }) => {
      if (page) return html(response, documentPage(recordingsView(result, limit)), result.status);
      json(response, result.status, result.body);
    });
  }

  async function sendPlayback(
    request: IncomingMessage, response: ServerResponse, sessionId: string | undefined, fileId: string,
  ): Promise<void> {
    const sessionSignal = sessions.mediaSignal(sessionId);
    if (!sessionSignal) return error(response, 401, "session_required");
    const failure = await streamRecording(request, response, runtimePort, token, fileId, sessionSignal,
      () => sessions.authorized(sessionId));
    if (!failure || response.destroyed) return;
    if (failure.range) response.setHeader("Content-Range", failure.range);
    error(response, failure.status, failure.code);
  }

  server.on("request", (request, response) => {
    response.setHeader("Cache-Control", "no-store");
    response.setHeader("Content-Security-Policy", "default-src 'none'; script-src 'self'; connect-src 'self'; media-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'");
    response.setHeader("Cross-Origin-Resource-Policy", "same-origin");
    response.setHeader("X-Content-Type-Options", "nosniff");

    const address = server.address();
    if (!address || typeof address === "string") return error(response, 400, "invalid_host");
    const canonical = new URL(`http://${loopbackHost}:${address.port}`);
    const [host, extraHost] = request.headersDistinct.host ?? [];
    if (host !== canonical.host || extraHost) return error(response, 400, "invalid_host");

    const target = request.url ?? "";
    const separator = target.indexOf("?");
    const path = separator < 0 ? target : target.slice(0, separator);
    const query = separator < 0 ? "" : target.slice(separator + 1);
    const [origin, extraOrigin] = request.headersDistinct.origin ?? [];
    const [fetchSite, extraFetchSite] = request.headersDistinct["sec-fetch-site"] ?? [];
    const sameOrigin = origin === canonical.origin && !extraOrigin;
    const crossOrigin = (origin !== undefined && !sameOrigin) || extraFetchSite !== undefined
      || (fetchSite !== undefined && fetchSite !== "same-origin" && fetchSite !== "none");
    const sessionId = readSessionCookie(request.headers.cookie);
    const authorized = sessions.authorized(sessionId);

    if (request.method === "GET" && path === "/") {
      if (authorized && !crossOrigin) void sendHealth(response, sessionId, true);
      else html(response, homepage());
      return;
    }
    if (request.method === "GET" && path === "/console.js") {
      response.writeHead(200, { "Content-Type": "text/javascript; charset=utf-8" }).end(browserJs);
      return;
    }
    if (request.method === "GET" && path === recordingsPage) {
      if (crossOrigin) return error(response, 403, "invalid_origin");
      if (authorized) void sendDirectory(response, sessionId, true, query);
      else html(response, homepage());
      return;
    }
    if (request.method === "GET" && path.startsWith(`${recordingsPage}/`)) {
      if (crossOrigin) return error(response, 403, "invalid_origin");
      if (!authorized) return html(response, homepage());
      const fileId = path.slice(recordingsPage.length + 1);
      if (!isRecordingId(fileId)) return error(response, 404, "recording_not_found");
      return html(response, documentPage(playbackView(fileId)));
    }
    if (!path.startsWith(api)) return error(response, 404, "not_found");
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
    if (request.method === "GET" && path === `${api}status`) {
      void sendHealth(response, sessionId, false);
      return;
    }
    if (request.method === "GET" && path === recordingsApi) {
      void sendDirectory(response, sessionId, false, query);
      return;
    }
    if (request.method === "GET" && path.startsWith(`${recordingsApi}/`) && path.endsWith("/content")) {
      const fileId = path.slice(recordingsApi.length + 1, -"/content".length);
      if (!isRecordingId(fileId)) return error(response, 404, "recording_not_found");
      if (query) return error(response, 400, "invalid_recording_query");
      void sendPlayback(request, response, sessionId, fileId);
      return;
    }
    if (request.method === "GET" && path === `${api}mock-status` && runtimePort === undefined) {
      json(response, 200, mockHealth);
      return;
    }
    error(response, 404, "not_found");
  });
  return server;
}
