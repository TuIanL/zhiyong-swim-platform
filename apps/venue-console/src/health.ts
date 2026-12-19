import { InvalidRuntimeResponse, isRecord, readRuntimeJson } from "./runtime-http.js";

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
function isState(value: unknown): value is RuntimeState {
  return states.some((state) => state === value);
}

export async function readHealth(port: number | undefined, cancellation: AbortSignal): Promise<HealthReading> {
  if (port === undefined) return mockHealth;
  const deadline = AbortSignal.timeout(budgetMs);
  const signal = AbortSignal.any([deadline, cancellation]);
  try {
    const read = { port, signal, maxBytes: maxHealthBytes };
    const live = await readRuntimeJson({ ...read, path: "/healthz", bodyStatuses: [200] });
    if (!isRecord(live.body) || live.body.alive !== true) throw new InvalidRuntimeResponse();

    const { status, body } = await readRuntimeJson({ ...read, path: "/readyz", bodyStatuses: [200, 503] });
    if (!isRecord(body) || typeof body.ready !== "boolean" || !isState(body.state)
        || (body.sync !== "available" && body.sync !== "paused")
        || body.ready !== (status === 200) || body.ready !== (body.state === "ready")
        || (!body.ready && body.sync !== "paused")) {
      throw new InvalidRuntimeResponse();
    }
    return { alive: true, ready: body.ready, state: body.state, sync: body.sync };
  } catch (error) {
    if (deadline.aborted) return { error: "runtime_timeout" };
    return { error: error instanceof InvalidRuntimeResponse ? "runtime_invalid_response" : "runtime_unavailable" };
  }
}
