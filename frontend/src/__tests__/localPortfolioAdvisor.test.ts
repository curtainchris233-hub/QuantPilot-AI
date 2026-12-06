import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST } from "../app/api/mastra/portfolio/route";

const dependencies = vi.hoisted(() => ({
  generate: vi.fn(),
  getDb: vi.fn(),
  getServerSession: vi.fn(),
  isLlmConfigured: vi.fn(),
}));

vi.mock("@mastra/core/agent", () => ({
  Agent: class {
    generate = dependencies.generate;
  },
}));
vi.mock("@mastra/core/tools", () => ({ createTool: (definition: unknown) => definition }));
vi.mock("@/mastra/agents/research-agents", () => ({
  createResearchModel: vi.fn(),
  estimateStageCostUsd: () => ({ estimated_usd: null, pricing_known: false }),
  getLlmConfig: () => ({ modelId: "test-model" }),
  isLlmConfigured: dependencies.isLlmConfigured,
}));
vi.mock("@/db", () => ({ getDb: dependencies.getDb }));
vi.mock("@/db/schema", () => ({ adminAuditLogs: {} }));
vi.mock("@/lib/auth", () => ({
  getServerSession: dependencies.getServerSession,
  isAdminSession: (session: { user: { role: string } } | null) => session?.user.role === "admin",
}));
vi.mock("@/lib/redis", () => ({ checkDailyBudget: () => ({ allowed: true }) }));

const webAuthority = "127.0.0.1:3101";
const webOrigin = `http://${webAuthority}`;
const engineOrigin = "http://127.0.0.1:8102";
const testSessionToken = "local-browser-session-test-".repeat(2);
const fetchEngine = vi.fn<typeof fetch>();

function portfolioRequest(
  headers: Record<string, string> = { host: webAuthority, origin: webOrigin },
  body: Record<string, unknown> = {},
) {
  return new NextRequest(`${webOrigin}/api/mastra/portfolio`, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubEnv("NODE_ENV", "production");
  vi.stubEnv("RUNTIME_MODE", "local_research");
  vi.stubEnv("QP_LOCAL_WEB_PORT", "3101");
  vi.stubEnv("LOCAL_SESSION_TOKEN", testSessionToken);
  vi.stubEnv("BACKEND_URL", engineOrigin);
  vi.stubEnv("INTERNAL_SERVICE_SECRET", "");
  vi.stubGlobal("fetch", fetchEngine);
  dependencies.isLlmConfigured.mockReturnValue(true);
  fetchEngine.mockImplementation(async () => Response.json({ available: true, symbols: ["SPY", "GLD"] }));
  dependencies.generate.mockResolvedValue({
    object: {
      risk_posture: "ELEVATED_CROWDING",
      executive_summary: "示例结构化响应",
      crowding_diagnosis: ["示例诊断"],
      rebalance_priorities: ["示例优先项"],
      hedge_tradeoffs: ["示例取舍"],
      invalidation_conditions: ["示例证伪条件"],
    },
  });
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("portfolio advisor local research access", () => {
  it("uses the local owner and server session token without calling Better Auth or PostgreSQL", async () => {
    const response = await POST(portfolioRequest());
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({ verdict: { risk_posture: "ELEVATED_CROWDING" } });
    expect(fetchEngine).toHaveBeenCalledWith(
      `${engineOrigin}/api/trading/portfolio/diagnostics?base_currency=CNY`,
      expect.objectContaining({
        headers: {
          Accept: "application/json",
          "X-QuantPilot-User-Role": "local_owner",
          "X-QuantPilot-Local-Token": testSessionToken,
        },
        redirect: "error",
      }),
    );
    expect(dependencies.getServerSession).not.toHaveBeenCalled();
    expect(dependencies.getDb).not.toHaveBeenCalled();
  });

  it("authenticates custom basket diagnostics with the same server-owned local identity", async () => {
    const basket = {
      base_currency: "USD",
      items: [
        { symbol: "SPY", weight_pct: 60 },
        { symbol: "GLD", weight_pct: 40 },
      ],
    };
    const response = await POST(portfolioRequest(undefined, basket));
    expect(response.status).toBe(200);
    expect(fetchEngine).toHaveBeenCalledWith(
      `${engineOrigin}/api/trading/portfolio/diagnostics`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify(basket),
        headers: expect.objectContaining({ "X-QuantPilot-Local-Token": testSessionToken }),
        redirect: "error",
      }),
    );
  });

  it.each<[Record<string, string>, string]>([
    [{ host: "outside.example", origin: webOrigin }, "LOCAL_HOST_FORBIDDEN"],
    [{ host: webAuthority, origin: "https://outside.example" }, "ORIGIN_FORBIDDEN"],
    [{ host: webAuthority }, "ORIGIN_FORBIDDEN"],
  ])("rejects invalid local request headers before asking the engine", async (headers, code) => {
    const response = await POST(portfolioRequest(headers));
    expect(response.status).toBe(403);
    expect(await response.json()).toMatchObject({ code });
    expect(fetchEngine).not.toHaveBeenCalled();
  });

  it("rejects a request without an explicit Host header", async () => {
    const { localRequestError } = await import("@/lib/localRuntime");
    expect(localRequestError(new Headers({ origin: webOrigin }))).toBe("LOCAL_HOST_FORBIDDEN");
  });

  it("rejects an absent server token even when a client supplies a token header", async () => {
    vi.stubEnv("LOCAL_SESSION_TOKEN", "");
    const response = await POST(portfolioRequest({
      host: webAuthority,
      origin: webOrigin,
      "X-QuantPilot-Local-Token": testSessionToken,
    }));
    expect(response.status).toBe(401);
    expect(await response.json()).toMatchObject({ code: "LOCAL_SESSION_UNAUTHORIZED" });
    expect(fetchEngine).not.toHaveBeenCalled();
  });

  it("never forwards the server token to a non-loopback engine address", async () => {
    vi.stubEnv("BACKEND_URL", "https://outside.example");
    const response = await POST(portfolioRequest());
    expect(response.status).toBe(502);
    expect(fetchEngine).not.toHaveBeenCalled();
    expect(dependencies.generate).not.toHaveBeenCalled();
  });

  it("keeps the model optional and reports missing structured output as failure", async () => {
    dependencies.isLlmConfigured.mockReturnValueOnce(false);
    const unconfigured = await POST(portfolioRequest());
    expect(unconfigured.status).toBe(503);
    expect(await unconfigured.json()).toMatchObject({ code: "LLM_UNCONFIGURED" });
    expect(fetchEngine).not.toHaveBeenCalled();

    dependencies.generate.mockResolvedValueOnce({ text: "unstructured response" });
    const incomplete = await POST(portfolioRequest());
    expect(incomplete.status).toBe(502);
    expect(await incomplete.json()).toMatchObject({ code: "PORTFOLIO_ADVISOR_FAILED" });
  });

  it("does not ask the model to fill in missing deterministic diagnostics", async () => {
    fetchEngine.mockImplementationOnce(async () => Response.json({ available: false }));
    const response = await POST(portfolioRequest());
    expect(response.status).toBe(502);
    expect(dependencies.generate).not.toHaveBeenCalled();
  });

  it("preserves the cloud admin boundary even if a local token is configured", async () => {
    vi.stubEnv("RUNTIME_MODE", "cloud");
    dependencies.getServerSession.mockResolvedValue(null);
    expect((await POST(portfolioRequest())).status).toBe(401);
    dependencies.getServerSession.mockResolvedValue({ user: { role: "user" } });
    expect((await POST(portfolioRequest())).status).toBe(403);
    expect(fetchEngine).not.toHaveBeenCalled();
  });

  it("keeps the service-authenticated cloud admin workflow separate from the local path", async () => {
    vi.stubEnv("RUNTIME_MODE", "cloud");
    vi.stubEnv("INTERNAL_SERVICE_SECRET", "test-cloud-service-secret");
    dependencies.getServerSession.mockResolvedValue({ user: { id: "test-admin", role: "admin" } });

    expect((await POST(portfolioRequest())).status).toBe(200);
    expect(fetchEngine).toHaveBeenCalledWith(
      `${engineOrigin}/api/trading/portfolio/diagnostics?base_currency=CNY`,
      expect.objectContaining({
        headers: {
          Accept: "application/json",
          "X-QuantPilot-User-Role": "admin",
          "X-QuantPilot-Service-Secret": "test-cloud-service-secret",
        },
      }),
    );
    expect(dependencies.getDb).toHaveBeenCalledOnce();
  });
});
