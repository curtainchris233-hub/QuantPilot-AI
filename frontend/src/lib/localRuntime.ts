type ServerRuntimeMode = "local_research" | "cloud" | "development";

const MIN_LOCAL_SESSION_TOKEN_LENGTH = 32;
const LOOPBACK_AUTHORITY = /^(127\.0\.0\.1|localhost)(?::([1-9]\d{0,4}))?$/;

export function isValidLocalSessionToken(token: string | undefined): token is string {
  return Boolean(token && token === token.trim() && token.length >= MIN_LOCAL_SESSION_TOKEN_LENGTH);
}

export function resolveServerRuntimeMode(): ServerRuntimeMode {
  const mode = (process.env.RUNTIME_MODE || "").trim().toLowerCase().replace(/-/g, "_");
  if (mode === "local_research") return "local_research";
  if (mode === "cloud" || mode === "production" || mode === "prod") return "cloud";
  if (mode === "development" || mode === "dev" || mode === "local_dev") return "development";

  const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  if (!serviceSecret && isValidLocalSessionToken(process.env.LOCAL_SESSION_TOKEN)) return "local_research";
  if (serviceSecret || process.env.NODE_ENV === "production") return "cloud";
  return "development";
}

function loopbackAuthority(value: string): string | null {
  if (value !== value.trim()) return null;
  const match = LOOPBACK_AUTHORITY.exec(value);
  if (!match || Number(match[2] ?? "80") > 65535) return null;
  return `${match[1]}:${match[2] ?? "80"}`;
}

export function localRequestError(headers: Headers): "LOCAL_HOST_FORBIDDEN" | "ORIGIN_FORBIDDEN" | null {
  const origin = headers.get("origin");
  const originAuthority = origin?.startsWith("http://") ? loopbackAuthority(origin.slice(7)) : null;
  if (origin !== null && originAuthority === null) return "ORIGIN_FORBIDDEN";

  const host = headers.get("host");
  if (host === null) return "LOCAL_HOST_FORBIDDEN";
  const authority = loopbackAuthority(host);
  const webPort = process.env.QP_LOCAL_WEB_PORT;
  if (authority === null) return "LOCAL_HOST_FORBIDDEN";
  if (webPort && !authority?.endsWith(`:${webPort}`)) return "LOCAL_HOST_FORBIDDEN";
  if (webPort && originAuthority !== null && originAuthority !== authority) return "ORIGIN_FORBIDDEN";
  return null;
}
