import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("local browser API base", () => {
  it.each(["127.0.0.1", "localhost", "[::1]"])("uses the same-origin gateway on %s", async (hostname) => {
    vi.stubGlobal("window", { location: { hostname } });
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://hosted.example");
    const { API_BASE } = await import("@/lib/api/core");
    expect(API_BASE).toBe("");
  });

  it("preserves the explicit API base for an independent remote client", async () => {
    vi.stubGlobal("window", { location: { hostname: "workbench.example" } });
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://api.example/");
    const { API_BASE } = await import("@/lib/api/core");
    expect(API_BASE).toBe("https://api.example");
  });
});
