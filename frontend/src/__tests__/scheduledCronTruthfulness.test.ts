import { describe, expect, it, vi } from "vitest";
import worker from "../../cloudflare-edge-worker.mjs";

/**
 * Q02: the Cloudflare cron entry is the declared production scheduler. If it cannot
 * reach the backend it must fail the invocation, never return quietly as if it ran.
 */
describe("cloudflare scheduled cron truthfulness", () => {
  it("throws when the backend URL or service secret is missing", async () => {
    await expect(
      worker.scheduled({ cron: "0 0 * * *", scheduledTime: Date.now() }, {}),
    ).rejects.toThrow("CRON_BACKEND_UNCONFIGURED");
  });

  it("throws when the backend rejects the tick", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(new Response("nope", { status: 503 }));
    const original = globalThis.fetch;
    globalThis.fetch = fetchImpl as unknown as typeof fetch;
    try {
      await expect(
        worker.scheduled(
          { cron: "0 0 * * *", scheduledTime: Date.now() },
          { BACKEND_URL: "https://backend.example.com", INTERNAL_SERVICE_SECRET: "secret" },
        ),
      ).rejects.toThrow("CRON_TICK_FAILED_503");
    } finally {
      globalThis.fetch = original;
    }
  });

  it("posts the mapped mode for a successful morning brief slot", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    const original = globalThis.fetch;
    globalThis.fetch = fetchImpl as unknown as typeof fetch;
    try {
      const result = await worker.scheduled(
        { cron: "0 0 * * *", scheduledTime: Date.UTC(2026, 11, 9, 0, 0, 0) },
        { BACKEND_URL: "https://backend.example.com", INTERNAL_SERVICE_SECRET: "secret" },
      );
      expect(result).toEqual({ ok: true, cron: "0 0 * * *", mode: "morning_brief" });
      const [url, init] = fetchImpl.mock.calls[0];
      expect(String(url)).toBe("https://backend.example.com/api/internal/cron/tick");
      expect(JSON.parse(String((init as RequestInit).body)).mode).toBe("morning_brief");
    } finally {
      globalThis.fetch = original;
    }
  });
});
