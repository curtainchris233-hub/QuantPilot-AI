import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { getDb } from "@/db";
import { adminAuditLogs } from "@/db/schema";
import { getServerSession, isAdminSession } from "@/lib/auth";
import {
  isValidLocalSessionToken,
  localRequestError,
  resolveServerRuntimeMode,
} from "@/lib/localRuntime";
import { checkDailyBudget } from "@/lib/redis";
import { isLlmConfigured } from "@/mastra/agents/research-agents";
import { runPortfolioAdvisorWorkflow } from "@/mastra/portfolio";

export const dynamic = "force-dynamic";

const PortfolioAdvisorRequestSchema = z.object({
  base_currency: z.enum(["CNY", "USD", "HKD"]).optional().default("CNY"),
  items: z
    .array(
      z.object({
        symbol: z
          .string()
          .trim()
          .min(1)
          .max(20)
          .regex(/^[A-Za-z0-9.^-]+$/),
        weight_pct: z.number().positive().max(100),
      }),
    )
    .min(2)
    .max(12)
    .optional(),
});

export async function POST(req: NextRequest) {
  const isLocalResearch = resolveServerRuntimeMode() === "local_research";
  let localSessionToken: string | undefined;
  if (isLocalResearch) {
    const requestError = localRequestError(req.headers)
      ?? (req.headers.has("origin") ? null : "ORIGIN_FORBIDDEN");
    if (requestError) {
      return NextResponse.json({ detail: requestError, code: requestError }, { status: 403 });
    }
    const configuredToken = process.env.LOCAL_SESSION_TOKEN;
    if (!isValidLocalSessionToken(configuredToken)) {
      return NextResponse.json(
        { code: "LOCAL_SESSION_UNAUTHORIZED", message: "请通过本机启动入口打开 QuantPilot。" },
        { status: 401 },
      );
    }
    localSessionToken = configuredToken;
  }

  const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  const isDevLocal =
    (process.env.NODE_ENV || "development") === "development" && !serviceSecret;
  const session = isLocalResearch ? null : await getServerSession(req.headers);

  if (!isLocalResearch && !isDevLocal) {
    if (!session) {
      return NextResponse.json(
        {
          code: "UNAUTHORIZED",
          message: "请先登录管理员账号后再触发 Mastra 跨标的组合 AI 诊断（确定性相关性与情景压测无需登录即可直接使用）。",
        },
        { status: 401 },
      );
    }
    if (!isAdminSession(session)) {
      return NextResponse.json(
        {
          code: "FORBIDDEN",
          message: "仅管理员账号可调用跨标的 AI 顾问。",
        },
        { status: 403 },
      );
    }
  }

  let bodyRaw: unknown = {};
  try {
    bodyRaw = await req.json();
  } catch {
    bodyRaw = {};
  }

  const parsed = PortfolioAdvisorRequestSchema.safeParse(bodyRaw);
  if (!parsed.success) {
    return NextResponse.json(
      {
        code: "VALIDATION_ERROR",
        message: parsed.error.issues[0]?.message || "组合顾问请求参数校验失败。",
      },
      { status: 400 },
    );
  }

  if (!isLlmConfigured()) {
    return NextResponse.json(
      {
        code: "LLM_UNCONFIGURED",
        message:
          "未配置 LLM_API_KEY，暂不生成 AI 文本点评（系统绝不伪造 AI 结论）。上方 Ledoit-Wolf 相关性矩阵、极端情景冲击与 skfolio 调仓配权已全部确定性可用。",
      },
      { status: 503 },
    );
  }

  const dailyMax = Math.max(1, Number(process.env.MASTRA_DAILY_MAX_CALLS || 25));
  const actorId = isLocalResearch ? "local_owner" : session?.user?.id || "local_dev";
  const budget = await checkDailyBudget(`mastra:portfolio:${actorId}`, dailyMax);
  if (!budget.allowed) {
    return NextResponse.json(
      {
        code: "DAILY_QUOTA_EXCEEDED",
        message: `今日跨标的 AI 诊断调用次数已达上限（${dailyMax} 次/日），请明日再试。`,
      },
      { status: 429 },
    );
  }

  try {
    const result = await runPortfolioAdvisorWorkflow(
      { base_currency: parsed.data.base_currency, items: parsed.data.items },
      localSessionToken,
    );

    const db = session?.user ? getDb() : null;
    if (db && session?.user) {
      try {
        await db.insert(adminAuditLogs).values({
          actorUserId: session.user.id,
          actorEmail: session.user.email,
          action: "MASTRA_PORTFOLIO_ADVISOR",
          target: result.symbols.join(",").slice(0, 120),
          status: "SUCCESS",
        });
      } catch {
        // Non-blocking audit log in cloud mode
      }
    }

    return NextResponse.json(result);
  } catch (err) {
    return NextResponse.json(
      {
        code: "PORTFOLIO_ADVISOR_FAILED",
        message: err instanceof Error ? err.message : "跨标的组合 AI 诊断执行失败。",
      },
      { status: 502 },
    );
  }
}
