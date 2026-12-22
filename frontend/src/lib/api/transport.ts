export interface ApiResult<T> {
  readonly data: T;
  readonly fromCache: boolean;
  readonly cachedAtUtc?: string;
  readonly staleReason?: string;
}

export class ApiV2Error extends Error {
  readonly status: number;
  readonly code?: string;
  readonly detail?: unknown;

  constructor(message: string, status: number, code?: string, detail?: unknown) {
    super(message);
    this.name = "ApiV2Error";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

const CACHE_PREFIX = "qp_v2_api_cache:";
let cachedApiOriginPromise: Promise<string> | null = null;
let offlinePreference = false;

export function setOfflineRequestMode(enabled: boolean): void {
  offlinePreference = Boolean(enabled);
}

export function getOfflineRequestMode(): boolean {
  return offlinePreference;
}

export function resetApiOriginCache(): void {
  cachedApiOriginPromise = null;
}

/**
 * Resolves the FastAPI base origin:
 * - In Electron (`app://quantpilot.local`): reads `api_origin` from `window.quantpilotDesktop.getRuntimeInfo()`.
 * - In browser (`http://127.0.0.1:5173`): uses `""` (relative `/api/v2/*` via Vite dev proxy).
 */
export async function resolveApiOrigin(): Promise<string> {
  if (typeof window === "undefined") return "";
  if (cachedApiOriginPromise) return cachedApiOriginPromise;

  cachedApiOriginPromise = (async () => {
    try {
      const bridge = window.quantpilotDesktop;
      if (bridge && typeof bridge.getRuntimeInfo === "function") {
        const info = await bridge.getRuntimeInfo();
        const origin = typeof info?.api_origin === "string" ? info.api_origin.trim().replace(/\/+$/, "") : "";
        if (origin && /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/i.test(origin)) {
          return origin;
        }
      }
    } catch {
      // Fallback to relative origin
    }
    return "";
  })();

  return cachedApiOriginPromise;
}

interface StoredCacheEnvelope<T> {
  cachedAtUtc: string;
  data: T;
}

function readCachedResponse<T>(cacheKey: string): StoredCacheEnvelope<T> | null {
  if (typeof window === "undefined" || !window.localStorage) return null;
  try {
    const raw = window.localStorage.getItem(`${CACHE_PREFIX}${cacheKey}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredCacheEnvelope<T>;
    if (parsed && typeof parsed === "object" && "data" in parsed) {
      return parsed;
    }
  } catch {
    // Ignore corrupt cache entries
  }
  return null;
}

function writeCachedResponse<T>(cacheKey: string, data: T): void {
  if (typeof window === "undefined" || !window.localStorage) return;
  try {
    const envelope: StoredCacheEnvelope<T> = {
      cachedAtUtc: new Date().toISOString(),
      data,
    };
    window.localStorage.setItem(`${CACHE_PREFIX}${cacheKey}`, JSON.stringify(envelope));
  } catch {
    // Storage quota exceeded — ignore gracefully
  }
}

export interface RequestOptions<T> {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  cacheable?: boolean;
  cacheKey?: string;
  shouldPersist?: (data: T) => boolean;
  headers?: Record<string, string>;
  timeoutMs?: number;
}

export async function sendRequest<T>(path: string, options?: RequestOptions<T>): Promise<ApiResult<T>> {
  const method = options?.method ?? "GET";
  const cacheable = options?.cacheable ?? method === "GET";
  const cacheKey = options?.cacheKey ?? path;
  const origin = await resolveApiOrigin();
  const url = `${origin}${path}`;

  const timeout = options?.timeoutMs == null ? undefined : new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  if (timeout) {
    timer = setTimeout(() => timeout.abort(), options?.timeoutMs);
    const signal = options?.signal ? AbortSignal.any([options.signal, timeout.signal]) : timeout.signal;
    options = { ...options, signal };
  }

  try {
    const headers: Record<string, string> = {
      Accept: "application/json",
      ...options?.headers,
    };
    let serializedBody: string | undefined;
    if (options?.body !== undefined) {
      headers["Content-Type"] = "application/json";
      serializedBody = JSON.stringify(options.body);
    }

    const resp = await fetch(url, {
      method,
      headers,
      body: serializedBody,
      signal: options?.signal,
    });

    const text = await resp.text();
    let parsed: unknown = null;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = text;
      }
    }

    if (!resp.ok) {
      // Transient 5xx / gateway error on GET: degrade to local cache if present
      if (cacheable && resp.status >= 500) {
        const cached = readCachedResponse<T>(cacheKey);
        if (cached) {
          return {
            data: cached.data,
            fromCache: true,
            cachedAtUtc: cached.cachedAtUtc,
            staleReason: `HTTP ${resp.status}`,
          };
        }
      }
      const detailObj =
        parsed && typeof parsed === "object" && "detail" in parsed
          ? (parsed as { detail: unknown }).detail
          : parsed;
      const code =
        detailObj && typeof detailObj === "object" && "code" in detailObj
          ? String((detailObj as { code: unknown }).code)
          : undefined;
      const msg =
        detailObj && typeof detailObj === "object" && "message" in detailObj
          ? String((detailObj as { message: unknown }).message)
          : typeof detailObj === "string"
            ? detailObj
            : `请求失败 (${resp.status})`;
      throw new ApiV2Error(msg, resp.status, code, detailObj);
    }

    const data = parsed as T;
    if (cacheable && options?.shouldPersist?.(data) !== false) {
      writeCachedResponse(cacheKey, data);
    }
    return { data, fromCache: false };
  } catch (err) {
    if (err instanceof ApiV2Error) {
      throw err;
    }
    const timedOut = timeout?.signal.aborted;
    if (cacheable) {
      const cached = readCachedResponse<T>(cacheKey);
      if (cached) {
        return {
          data: cached.data,
          fromCache: true,
          cachedAtUtc: cached.cachedAtUtc,
          staleReason: timedOut ? "TIMEOUT" : offlinePreference ? "OFFLINE_MODE" : "BACKEND_UNREACHABLE",
        };
      }
    }
    if (timedOut) throw new ApiV2Error("请求超时", 0, "TIMEOUT");
    const reason = err instanceof Error ? err.message : "网络或本地服务暂不可达";
    throw new ApiV2Error(reason, 0, offlinePreference ? "OFFLINE_NO_CACHE" : "NETWORK_UNREACHABLE");
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}
