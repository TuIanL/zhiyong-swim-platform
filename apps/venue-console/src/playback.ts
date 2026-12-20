import type { IncomingMessage, ServerResponse } from "node:http";
import { pipeline } from "node:stream/promises";
import { InvalidRuntimeResponse, isRecord, openRuntime, readRuntimeBody } from "./runtime-http.js";

const maxMediaBytes = 16 * 1024 * 1024;
const headerBudget = 5_000;
const streamBudget = 12_000;

type PlaybackError = { status: number; code: string; range?: string };

function mediaHeaders(upstream: IncomingMessage): Record<string, string> {
  const headers = upstream.headers;
  const length = headers["content-length"];
  if (headers["content-type"] !== "video/mp4" || headers["accept-ranges"] !== "bytes"
      || headers["content-encoding"] !== undefined || headers["transfer-encoding"] !== undefined
      || !length || !/^\d+$/.test(length) || Number(length) > maxMediaBytes) {
    throw new InvalidRuntimeResponse();
  }
  const result = { "Content-Type": "video/mp4", "Accept-Ranges": "bytes", "Content-Length": length };
  const range = headers["content-range"];
  if (upstream.statusCode === 200) {
    if (range !== undefined) throw new InvalidRuntimeResponse();
    return result;
  }
  const interval = range && /^bytes (\d+)-(\d+)\/(\d+)$/.exec(range);
  if (!range || !interval) throw new InvalidRuntimeResponse();
  const [first, last, total] = interval.slice(1).map(Number);
  if (total > maxMediaBytes || last >= total || first > last || last - first + 1 !== Number(length)) {
    throw new InvalidRuntimeResponse();
  }
  return { ...result, "Content-Range": range };
}

async function rejectedPlayback(upstream: IncomingMessage): Promise<PlaybackError> {
  switch (upstream.statusCode) {
    case 401: return { status: 502, code: "media_unavailable" };
    case 404: return { status: 404, code: "recording_not_found" };
    case 409: return { status: 409, code: "recording_unavailable" };
    case 416: {
      const range = upstream.headers["content-range"];
      const size = range && /^bytes \*\/(\d+)$/.exec(range);
      if (!range || !size || Number(size[1]) > maxMediaBytes) throw new InvalidRuntimeResponse();
      return { status: 416, code: "range_not_satisfiable", range };
    }
    case 503: {
      const body = await readRuntimeBody(upstream, 1024);
      const busy = isRecord(body) && (body.error === "media_busy" || body.error === "server_busy");
      return { status: 503, code: busy ? "media_busy" : "runtime_not_ready" };
    }
    default: return { status: 502, code: "media_unavailable" };
  }
}

export async function streamRecording(
  request: IncomingMessage, response: ServerResponse, port: number | undefined, token: string | undefined,
  fileId: string, authorized: () => boolean,
): Promise<PlaybackError | undefined> {
  if (port === undefined || token === undefined) return { status: 503, code: "media_unavailable" };

  const headers: Record<string, string | string[]> = { Accept: "video/mp4", Authorization: `Bearer ${token}` };
  if (request.headersDistinct.range) headers.Range = request.headersDistinct.range;
  if (request.headersDistinct["if-range"]) headers["If-Range"] = request.headersDistinct["if-range"];
  const controller = new AbortController();
  const cancel = () => controller.abort();
  const disconnect = () => { if (!response.writableFinished) cancel(); };
  response.once("close", disconnect);
  let timer = setTimeout(cancel, headerBudget);
  let upstream: IncomingMessage | undefined;

  try {
    upstream = await openRuntime(port, `/v1/local/recordings/${fileId}/content`, controller.signal, headers);
    clearTimeout(timer);
    timer = setTimeout(cancel, streamBudget);
    if (upstream.statusCode !== 200 && upstream.statusCode !== 206) {
      const failure = await rejectedPlayback(upstream);
      return authorized() ? failure : { status: 401, code: "session_required" };
    }
    const metadata = mediaHeaders(upstream);
    if (!authorized()) return { status: 401, code: "session_required" };
    response.writeHead(upstream.statusCode, metadata);
    response.flushHeaders();
    await pipeline(upstream, response, { signal: controller.signal });
  } catch (error) {
    if (response.headersSent || response.destroyed) {
      // 头部发出后，截断只能以连接失败结束。
      response.destroy();
    } else if (!authorized()) {
      return { status: 401, code: "session_required" };
    } else if (controller.signal.aborted) {
      return { status: 504, code: "media_unavailable" };
    } else {
      return { status: error instanceof InvalidRuntimeResponse ? 502 : 503, code: "media_unavailable" };
    }
  } finally {
    clearTimeout(timer);
    response.removeListener("close", disconnect);
    upstream?.destroy();
  }
}
