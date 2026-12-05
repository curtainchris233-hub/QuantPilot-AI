import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../lib/api/core";
import { fetchHealth } from "../lib/api";

function jsonResponse(body: string): Response {
  return new Response(body, {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("fetchHealth rejects non-usable success payloads", () => {
  it("turns an empty JSON response into an explicit health-check failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse("")));

    await expect(fetchHealth()).rejects.toMatchObject({
      name: "ApiError",
      code: "INVALID_HEALTH_PAYLOAD",
    });
  });

  it("does not accept an empty object as a healthy snapshot", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse("{}")));

    const error = await fetchHealth().catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code: "INVALID_HEALTH_PAYLOAD" });
  });

  it("accepts a complete health snapshot", async () => {
    const snapshot = {
      app_name: "QuantPilot AI",
      version: "test",
      environment: "test",
      status: "HEALTHY",
      checked_at: "2026-12-05T00:00:00Z",
      database_connected: true,
      cache_type: "memory",
      subsystems_v2: { database: { status: "OK" } },
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(JSON.stringify(snapshot))));

    await expect(fetchHealth()).resolves.toMatchObject({
      app_name: "QuantPilot AI",
      status: "HEALTHY",
      database_connected: true,
    });
  });

  it("accepts an explicitly unverified database state without turning it into a failure", async () => {
    const snapshot = {
      app_name: "QuantPilot AI",
      version: "test",
      environment: "test",
      status: "UNKNOWN",
      checked_at: "2026-12-05T00:00:00Z",
      database_connected: null,
      cache_type: "unverified",
      subsystems_v2: { database: { status: "UNKNOWN" } },
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(JSON.stringify(snapshot))));

    await expect(fetchHealth()).resolves.toMatchObject({
      status: "UNKNOWN",
      database_connected: null,
    });
  });
});
