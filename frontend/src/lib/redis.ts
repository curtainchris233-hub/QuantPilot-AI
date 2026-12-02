import { Ratelimit, type Duration } from "@upstash/ratelimit";
import { Redis } from "@upstash/redis";

type MemoryBucket = {
  count: number;
  resetAt: number;
};

const memoryRateBuckets = new Map<string, MemoryBucket>();
const memoryDailyCounters = new Map<string, { count: number; dateKey: string }>();

let cachedRedis: Redis | null | undefined;
const cachedLimiters = new Map<string, Ratelimit>();

export function isRedisConfigured(): boolean {
  const url = process.env.UPSTASH_REDIS_REST_URL?.trim();
  const token = process.env.UPSTASH_REDIS_REST_TOKEN?.trim();
  return Boolean(
    url &&
      token &&
      url.startsWith("https://") &&
      !url.includes("your_") &&
      !token.includes("your_"),
  );
}

export function getRedis(): Redis | null {
  if (cachedRedis !== undefined) return cachedRedis;
  if (!isRedisConfigured()) {
    cachedRedis = null;
    return null;
  }
  cachedRedis = new Redis({
    url: process.env.UPSTASH_REDIS_REST_URL!.trim(),
    token: process.env.UPSTASH_REDIS_REST_TOKEN!.trim(),
  });
  return cachedRedis;
}

function getLimiter(prefix: string, tokens: number, window: Duration): Ratelimit | null {
  const redis = getRedis();
  if (!redis) return null;
  const cacheKey = `${prefix}:${tokens}:${window}`;
  const existing = cachedLimiters.get(cacheKey);
  if (existing) return existing;
  const limiter = new Ratelimit({
    redis,
    limiter: Ratelimit.slidingWindow(tokens, window),
    prefix,
    analytics: false,
  });
  cachedLimiters.set(cacheKey, limiter);
  return limiter;
}

function parseWindowMs(window: Duration): number {
  const match = /^(\d+)\s*(ms|s|m|h|d)$/.exec(window.trim());
  if (!match) return 60_000;
  const n = Number(match[1]);
  const unit = match[2];
  if (unit === "ms") return n;
  if (unit === "s") return n * 1_000;
  if (unit === "m") return n * 60_000;
  if (unit === "h") return n * 3_600_000;
  return n * 86_400_000;
}

export type RateLimitResult = {
  success: boolean;
  limit: number;
  remaining: number;
  reset: number;
  backend: "upstash" | "memory-fallback" | "fail-closed";
};

export async function checkRateLimit(
  identifier: string,
  options?: { prefix?: string; limit?: number; window?: Duration; failClosed?: boolean },
): Promise<RateLimitResult> {
  const prefix = options?.prefix ?? "qp:rl";
  const limit = options?.limit ?? 60;
  const window = options?.window ?? "1 m";
  const failClosed = Boolean(options?.failClosed);

  const limiter = getLimiter(prefix, limit, window);
  if (limiter) {
    try {
      const res = await limiter.limit(identifier);
      return {
        success: res.success,
        limit: res.limit,
        remaining: res.remaining,
        reset: res.reset,
        backend: "upstash",
      };
    } catch {
      if (failClosed) {
        return {
          success: false,
          limit,
          remaining: 0,
          reset: Date.now() + parseWindowMs(window),
          backend: "fail-closed",
        };
      }
      // Degrade cleanly to local memory window for read routes if Upstash is transiently unreachable.
    }
  }

  const now = Date.now();
  const windowMs = parseWindowMs(window);
  const key = `${prefix}:${identifier}`;
  const cur = memoryRateBuckets.get(key);
  if (!cur || cur.resetAt <= now) {
    const resetAt = now + windowMs;
    memoryRateBuckets.set(key, { count: 1, resetAt });
    return {
      success: true,
      limit,
      remaining: Math.max(0, limit - 1),
      reset: resetAt,
      backend: "memory-fallback",
    };
  }

  cur.count += 1;
  const success = cur.count <= limit;
  return {
    success,
    limit,
    remaining: Math.max(0, limit - cur.count),
    reset: cur.resetAt,
    backend: "memory-fallback",
  };
}

export type DailyBudgetResult = {
  allowed: boolean;
  used: number;
  limit: number;
  remaining: number;
  backend: "upstash" | "memory-fallback" | "fail-closed";
};

export async function checkDailyBudget(
  scopeKey: string,
  maxPerDay = 20,
  options?: { failClosed?: boolean },
): Promise<DailyBudgetResult> {
  const today = new Date().toISOString().slice(0, 10);
  const fullKey = `qp:budget:${scopeKey}:${today}`;
  const redis = getRedis();
  const failClosed = Boolean(options?.failClosed);

  if (redis) {
    try {
      const used = await redis.incr(fullKey);
      if (used === 1) {
        await redis.expire(fullKey, 86_400);
      }
      return {
        allowed: used <= maxPerDay,
        used,
        limit: maxPerDay,
        remaining: Math.max(0, maxPerDay - used),
        backend: "upstash",
      };
    } catch {
      if (failClosed) {
        return {
          allowed: false,
          used: maxPerDay,
          limit: maxPerDay,
          remaining: 0,
          backend: "fail-closed",
        };
      }
      // Fallback to in-process daily counter if Redis temporarily errors.
    }
  }

  const cur = memoryDailyCounters.get(scopeKey);
  if (!cur || cur.dateKey !== today) {
    memoryDailyCounters.set(scopeKey, { count: 1, dateKey: today });
    return {
      allowed: 1 <= maxPerDay,
      used: 1,
      limit: maxPerDay,
      remaining: Math.max(0, maxPerDay - 1),
      backend: "memory-fallback",
    };
  }

  cur.count += 1;
  return {
    allowed: cur.count <= maxPerDay,
    used: cur.count,
    limit: maxPerDay,
    remaining: Math.max(0, maxPerDay - cur.count),
    backend: "memory-fallback",
  };
}
