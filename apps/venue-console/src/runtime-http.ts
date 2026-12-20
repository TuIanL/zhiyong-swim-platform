import { get, type IncomingMessage } from "node:http";
import { loopbackHost } from "./config.js";

type RuntimePath = "/healthz" | "/readyz" | `/v1/local/recordings?${string}`
  | `/v1/local/recordings/${string}/content`;

interface RuntimeRequest {
  port: number;
  path: RuntimePath;
  signal: AbortSignal;
  maxBytes: number;
  bodyStatuses: readonly number[];
  bearer?: string;
}

export class InvalidRuntimeResponse extends Error {}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function mediaUnavailableCode(body: unknown): "media_busy" | "runtime_not_ready" {
  return isRecord(body) && (body.error === "media_busy" || body.error === "server_busy")
    ? "media_busy"
    : "runtime_not_ready";
}

export function openRuntime(
  port: number, path: RuntimePath, signal: AbortSignal, headers: Record<string, string | string[]>,
): Promise<IncomingMessage> {
  return new Promise((resolve, reject) => {
    const request = get({ hostname: loopbackHost, port, path, signal, agent: false, headers }, resolve);
    request.once("error", reject);
  });
}

export async function readRuntimeBody(response: IncomingMessage, maxBytes: number): Promise<unknown> {
  const type = response.headers["content-type"]?.split(";", 1)[0]?.trim().toLowerCase();
  if (type !== "application/json" || Number(response.headers["content-length"]) > maxBytes) {
    throw new InvalidRuntimeResponse();
  }
  const chunks: Buffer[] = [];
  let bytes = 0;
  try {
    for await (const chunk of response) {
      bytes += chunk.length;
      if (bytes > maxBytes) throw new InvalidRuntimeResponse();
      chunks.push(chunk);
    }
    return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(Buffer.concat(chunks)));
  } catch {
    throw new InvalidRuntimeResponse();
  }
}

export async function readRuntimeJson({ port, path, signal, maxBytes, bodyStatuses, bearer }: RuntimeRequest) {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (bearer !== undefined) headers.Authorization = `Bearer ${bearer}`;
  const response = await openRuntime(port, path, signal, headers);
  try {
    const status = response.statusCode;
    if (status === undefined) throw new InvalidRuntimeResponse();
    if (!bodyStatuses.includes(status)) return { status, body: undefined };
    return { status, body: await readRuntimeBody(response, maxBytes) };
  } finally {
    response.destroy();
  }
}
