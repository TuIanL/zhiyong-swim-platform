import { InvalidRuntimeResponse, isRecord, mediaUnavailableCode, readRuntimeJson } from "./runtime-http.js";

export const recordingsApi = "/api/v1/console/recordings";
export const recordingsPage = "/recordings";
const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const recordedTime = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/;
const maxPageBytes = 64 * 1024;
const defaultLimit = 20;
const maxLimit = 50;

export function isRecordingId(value: string): boolean {
  return value.length === 36 && uuid.test(value);
}

export function recordingContentUrl(fileId: string): string {
  return `${recordingsApi}/${fileId}/content`;
}

export type RecordingEntry = {
  file_id: string;
  device_id: string;
  occurred_at: string;
  expected_size_bytes: number;
  content_url: string;
};

export type RecordingPage = { items: RecordingEntry[]; next_cursor: string | null };
type RecordingError = "invalid_recording_query" | "media_unavailable" | "media_busy" | "runtime_not_ready" | "invalid_recording_response";
export type DirectoryResult = { status: 200; body: RecordingPage } | {
  status: 400 | 502 | 503 | 504;
  body: { error: RecordingError };
};

type Query = { limit: number; cursor: string | null };

function isCursor(value: unknown): value is string {
  // ES-04 owns the cursor contents and ordering. Only check its envelope here.
  return typeof value === "string" && value.length === 64 && !/[^\x21-\x7e]/.test(value);
}

function parseQuery(raw: string): Query | undefined {
  if (raw.length > 256 || raw.startsWith("?") || /%(?![0-9a-f]{2})/i.test(raw)
      || (raw !== "" && raw.split("&").some((field) => field.indexOf("=") < 1))) return undefined;
  const params = new URLSearchParams(raw);
  const names = [...params.keys()];
  if (names.some((name) => name !== "limit" && name !== "cursor") || new Set(names).size !== names.length) return undefined;
  const limit = params.get("limit");
  if (limit !== null && !/^[0-9]{1,2}$/.test(limit)) return undefined;
  const count = limit === null ? defaultLimit : Number(limit);
  const cursor = params.get("cursor");
  if (count < 1 || count > maxLimit || (cursor !== null && !isCursor(cursor))) return undefined;
  return { limit: count, cursor };
}

export function recordingQuery(limit: number, cursor: string | null): string {
  const result = new URLSearchParams({ limit: String(limit) });
  if (cursor !== null) result.set("cursor", cursor);
  return result.toString();
}

function projectPage(value: unknown, query: Query): RecordingPage {
  if (!isRecord(value) || !Array.isArray(value.items) || value.items.length > query.limit
      || (value.next_cursor !== null && (!isCursor(value.next_cursor) || value.items.length === 0 || value.next_cursor === query.cursor))) {
    throw new InvalidRuntimeResponse();
  }
  const seen = new Set<string>();
  const items = value.items.map((entry: unknown): RecordingEntry => {
    if (!isRecord(entry) || typeof entry.file_id !== "string" || !isRecordingId(entry.file_id) || seen.has(entry.file_id)
        || typeof entry.device_id !== "string" || !uuid.test(entry.device_id)
        || typeof entry.occurred_at !== "string" || !recordedTime.test(entry.occurred_at) || !Number.isFinite(Date.parse(entry.occurred_at))
        || typeof entry.expected_size_bytes !== "number" || !Number.isSafeInteger(entry.expected_size_bytes) || entry.expected_size_bytes < 0) {
      throw new InvalidRuntimeResponse();
    }
    seen.add(entry.file_id);
    return {
      file_id: entry.file_id,
      device_id: entry.device_id,
      occurred_at: entry.occurred_at,
      expected_size_bytes: entry.expected_size_bytes,
      content_url: recordingContentUrl(entry.file_id),
    };
  });
  return { items, next_cursor: value.next_cursor };
}

export function mediaToken(value: string | undefined): string | undefined {
  if (value === undefined || value === "") return undefined;
  // Apply the same minimum length and Bearer format as Edge Runtime.
  if (value.length < 32) throw new Error("EDGE_LOCAL_MEDIA_TOKEN 至少需要 32 个字符");
  if (!/^[A-Za-z0-9._~+/-]+=*$/.test(value) || /\s/.test(value)) throw new Error("EDGE_LOCAL_MEDIA_TOKEN 格式无效");
  return value;
}

export async function readRecordings(port: number | undefined, token: string | undefined, rawQuery: string, cancellation: AbortSignal): Promise<{ result: DirectoryResult; limit: number }> {
  const query = parseQuery(rawQuery);
  const limit = query?.limit ?? defaultLimit;
  const result = await readPage(port, token, query, cancellation);
  return { result, limit };
}

async function readPage(port: number | undefined, token: string | undefined, query: Query | undefined, cancellation: AbortSignal): Promise<DirectoryResult> {
  if (!query) return { status: 400, body: { error: "invalid_recording_query" } };
  if (port === undefined || token === undefined) return { status: 503, body: { error: "media_unavailable" } };
  const deadline = AbortSignal.timeout(2_000);
  try {
    const { status, body } = await readRuntimeJson({
      port,
      bearer: token,
      path: `/v1/local/recordings?${recordingQuery(query.limit, query.cursor)}`,
      signal: AbortSignal.any([deadline, cancellation]),
      maxBytes: maxPageBytes,
      bodyStatuses: [200, 503],
    });
    switch (status) {
      case 200: return { status: 200, body: projectPage(body, query) };
      case 400: return { status: 400, body: { error: "invalid_recording_query" } };
      case 401: return { status: 502, body: { error: "media_unavailable" } };
      case 404: return { status: 503, body: { error: "media_unavailable" } };
      case 503: return { status: 503, body: { error: mediaUnavailableCode(body) } };
      default: return { status: 502, body: { error: "invalid_recording_response" } };
    }
  } catch (error) {
    if (deadline.aborted) return { status: 504, body: { error: "media_unavailable" } };
    if (error instanceof InvalidRuntimeResponse) return { status: 502, body: { error: "invalid_recording_response" } };
    return { status: 503, body: { error: "media_unavailable" } };
  }
}
