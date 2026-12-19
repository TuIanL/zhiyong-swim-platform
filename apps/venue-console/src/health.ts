import { get, type IncomingMessage } from "node:http";
import { loopbackHost } from "./config.js";

const states = ["uninitialized", "recovering", "recovery_required", "identity_mismatch", "not_ready", "ready"] as const;
type RuntimeState = typeof states[number];

export type RuntimeHealth = {
  alive: true;
  ready: boolean;
  state: RuntimeState;
  sync: "available" | "paused";
};

export type RuntimeHealthError = "runtime_unavailable" | "runtime_invalid_response" | "runtime_timeout";
export type HealthReading = RuntimeHealth | { error: RuntimeHealthError };

export const mockHealth: Readonly<RuntimeHealth> = { alive: true, ready: true, state: "ready", sync: "paused" };

const maxHealthBytes = 32 * 1024;
const budgetMs = 1_000;
class InvalidHealthResponse extends Error {}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isState(value: unknown): value is RuntimeState {
  return states.some((state) => state === value);
}

async function probe(port: number, path: "/healthz" | "/readyz", signal: AbortSignal) {
  const response = await new Promise<IncomingMessage>((resolve, reject) => {
    const request = get({ hostname: loopbackHost, port, path, signal, agent: false, headers: { Accept: "application/json" } }, resolve);
    request.once("error", reject);
  });

  try {
    const status = response.statusCode;
    const contentType = response.headers["content-type"]?.split(";", 1)[0]?.trim().toLowerCase();
    if ((status !== 200 && (path !== "/readyz" || status !== 503)) || contentType !== "application/json"
        || Number(response.headers["content-length"]) > maxHealthBytes) {
      throw new InvalidHealthResponse();
    }

    const chunks: Buffer[] = [];
    let bytes = 0;
    for await (const chunk of response) {
      bytes += chunk.length;
      if (bytes > maxHealthBytes) throw new InvalidHealthResponse();
      chunks.push(chunk);
    }
    const body: unknown = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(Buffer.concat(chunks)));
    return { status, body };
  } catch {
    throw new InvalidHealthResponse();
  } finally {
    response.destroy();
  }
}

export async function readHealth(port: number | undefined, cancellation: AbortSignal): Promise<HealthReading> {
  if (port === undefined) return mockHealth;
  const deadline = AbortSignal.timeout(budgetMs);
  const signal = AbortSignal.any([deadline, cancellation]);
  try {
    const live = await probe(port, "/healthz", signal);
    if (!isRecord(live.body) || live.body.alive !== true) throw new InvalidHealthResponse();

    const { status, body } = await probe(port, "/readyz", signal);
    if (!isRecord(body) || typeof body.ready !== "boolean" || !isState(body.state)
        || (body.sync !== "available" && body.sync !== "paused")
        || body.ready !== (status === 200) || body.ready !== (body.state === "ready")
        || (!body.ready && body.sync !== "paused")) {
      throw new InvalidHealthResponse();
    }
    return { alive: true, ready: body.ready, state: body.state, sync: body.sync };
  } catch (error) {
    if (deadline.aborted) return { error: "runtime_timeout" };
    return { error: error instanceof InvalidHealthResponse ? "runtime_invalid_response" : "runtime_unavailable" };
  }
}
