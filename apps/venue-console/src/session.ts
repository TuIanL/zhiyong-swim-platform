import { createHash, randomBytes, timingSafeEqual } from "node:crypto";

export const sessionSeconds = 30 * 60;
const failureLimit = 5;
const initialBackoff = 30_000;
const maximumBackoff = 300_000;
const failureReset = 15 * 60_000;
const cookieName = "venue_session";

function digest(value: string): Buffer {
  return createHash("sha256").update(value).digest();
}

export function operatorKey(value: string | undefined): string {
  if (!value || value.length < 32 || value.length > 128 || /[^\x21-\x7e]/.test(value)) {
    throw new Error("VENUE_CONSOLE_OPERATOR_KEY 须为 32 到 128 个可见 ASCII 字符");
  }
  return value;
}

export function sessionCookie(id = ""): string {
  return `${cookieName}=${id}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${id ? sessionSeconds : 0}`;
}

export function readSessionCookie(header: string | undefined): string | undefined {
  const matches = header?.split(";").map((value) => value.trim()).filter((value) => value.startsWith(`${cookieName}=`));
  if (matches?.length !== 1) return undefined;
  return matches[0].slice(cookieName.length + 1);
}

type LoginResult =
  | { kind: "ok"; id: string }
  | { kind: "invalid" }
  | { kind: "limited"; retryAfter: number };

export class LocalSessions {
  private readonly keyDigest: Buffer;
  private session?: { id: string; expiresAt: number; controller: AbortController; expiration: NodeJS.Timeout };
  private failures = 0;
  private lastFailure = -Infinity;
  private blockedUntil = 0;
  private backoff = initialBackoff;

  constructor(key: string, private readonly now = () => performance.now()) {
    this.keyDigest = digest(operatorKey(key));
  }

  retryAfter(): number {
    return Math.max(0, Math.ceil((this.blockedUntil - this.now()) / 1_000));
  }

  login(key: string): LoginResult {
    const retryAfter = this.retryAfter();
    if (retryAfter) return { kind: "limited", retryAfter };

    const now = this.now();
    if (now - this.lastFailure >= failureReset) this.resetFailures();
    if (!timingSafeEqual(this.keyDigest, digest(key))) {
      this.lastFailure = now;
      this.failures += 1;
      if (this.failures === failureLimit) {
        this.blockedUntil = now + this.backoff;
        this.backoff = Math.min(this.backoff * 2, maximumBackoff);
        this.failures = 0;
      }
      return { kind: "invalid" };
    }

    this.resetFailures();
    this.logout();
    const id = randomBytes(32).toString("hex");
    const lifetime = sessionSeconds * 1_000;
    const expiration = setTimeout(() => {
      if (this.session?.id === id) this.logout();
    }, lifetime);
    expiration.unref();
    this.session = { id, expiresAt: now + lifetime, controller: new AbortController(), expiration };
    return { kind: "ok", id };
  }

  authorized(id: string | undefined): boolean {
    const session = this.session;
    if (!session) return false;
    if (this.now() >= session.expiresAt) {
      this.logout();
      return false;
    }
    return session.id === id;
  }

  mediaSignal(id: string | undefined): AbortSignal | undefined {
    return this.authorized(id) ? this.session?.controller.signal : undefined;
  }

  logout(): void {
    const session = this.session;
    if (!session) return;
    this.session = undefined;
    clearTimeout(session.expiration);
    session.controller.abort();
  }

  private resetFailures(): void {
    this.failures = 0;
    this.lastFailure = -Infinity;
    this.blockedUntil = 0;
    this.backoff = initialBackoff;
  }
}
