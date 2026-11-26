import { desc, eq } from "drizzle-orm";
import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { getDb, isDbConfigured } from "@/db";
import { adminAuditLogs, researchReports } from "@/db/schema";
import { getServerSession, isAdminSession } from "@/lib/auth";
import { uploadR2Json } from "@/lib/r2";
import { checkDailyBudget } from "@/lib/redis";
import { isLlmConfigured, runMultiAgentResearch } from "@/mastra";

export const dynamic = "force-dynamic";

const AnalyzePayloadSchema = z.object({
  symbol: z
    .string()
    .trim()
    .min(1, "请输入股票代码")
    .max(20, "股票代码过长")
    .regex(/^[A-Za-z0-9.^-]+$/, "股票代码格式无效"),
});

export async function GET(req: NextRequest) {
  const dbConfigured = isDbConfigured();
  const llmConfigured = isLlmConfigured();
  if (!isAdminSession(await getServerSession(req.headers))) {
    return NextResponse.json({ dbConfigured, llmConfigured, reports: [] });
  }
  const symbol = req.nextUrl.searchParams.get("symbol")?.trim().toUpperCase();

  const db = getDb();
  if (!db) {
    return NextResponse.json({
      dbConfigured,
      llmConfigured,
      reports: [],
      message: "未配置 DATABASE_URL，暂无法读取历史 AI 投研归档。",
    });
  }

  try {
    const rows = symbol
      ? await db
          .select()
          .from(researchReports)
          .where(eq(researchReports.symbol, symbol))
          .orderBy(desc(researchReports.createdAt))
          .limit(10)
      : await db
          .select()
          .from(researchReports)
          .orderBy(desc(researchReports.createdAt))
          .limit(12);

    return NextResponse.json({
      dbConfigured,
      llmConfigured,
      reports: rows.map((r) => ({
        id: r.id,
        symbol: r.symbol,
        market: r.market,
        stance: r.stance,
        confidence: r.confidence,
        facts: r.factsJson,
        interpretations: r.interpretationsJson,
        risks: r.risksJson,
        bull_thesis: r.bullThesis,
        bear_thesis: r.bearThesis,
        risk_verdict: r.riskVerdict,
        synthesis_markdown: r.synthesisMarkdown,
        r2_object_key: r.r2ObjectKey,
        model_name: r.modelName,
        created_by: r.createdBy,
        created_at: r.createdAt.toISOString(),
      })),
    });
  } catch (err) {
    return NextResponse.json(
      {
        dbConfigured,
        llmConfigured,
        reports: [],
        error: err instanceof Error ? err.message : "Failed to query research reports",
      },
      { status: 500 },
    );
  }
}

export async function POST(req: NextRequest) {
  const session = await getServerSession(req.headers);
  if (!session) {
    return NextResponse.json(
      {
        code: "UNAUTHORIZED",
        message: "请先登录管理员账号后再触发 Mastra 多视角 AI 投研。",
      },
      { status: 401 },
    );
  }
  if (!isAdminSession(session)) {
    return NextResponse.json(
      {
        code: "FORBIDDEN",
        message: "仅管理员账号可执行 AI 投研生成，当前账号为只读权限。",
      },
      { status: 403 },
    );
  }

  let jsonBody: unknown;
  try {
    jsonBody = await req.json();
  } catch {
    return NextResponse.json(
      { code: "INVALID_JSON", message: "请求体必须为合法 JSON。" },
      { status: 400 },
    );
  }

  const parsed = AnalyzePayloadSchema.safeParse(jsonBody);
  if (!parsed.success) {
    return NextResponse.json(
      {
        code: "VALIDATION_ERROR",
        message: parsed.error.issues[0]?.message || "请求参数校验失败。",
      },
      { status: 400 },
    );
  }

  if (!isLlmConfigured()) {
    return NextResponse.json(
      {
        code: "LLM_UNCONFIGURED",
        message:
          "未检测到有效的 LLM_API_KEY，无法运行 Mastra 多视角 AI 投研（系统不会编造 AI 结论）。请在环境变量中配置 LLM_API_KEY、LLM_BASE_URL 与 LLM_MODEL。",
        requiredEnv: ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"],
      },
      { status: 503 },
    );
  }

  const maxDailyRuns = Number(process.env.AI_RESEARCH_DAILY_BUDGET || "20") || 20;
  const budget = await checkDailyBudget("ai-research", maxDailyRuns);
  if (!budget.allowed) {
    return NextResponse.json(
      {
        code: "DAILY_BUDGET_EXCEEDED",
        message: `今日 AI 投研调用次数已达预算上限（${budget.limit} 次/日），请明日再试。`,
        budget,
      },
      { status: 429 },
    );
  }

  const symbol = parsed.data.symbol.toUpperCase();

  try {
    const result = await runMultiAgentResearch(symbol);
    const createdAt = new Date();
    const r2Key = `research/${symbol}/${createdAt.toISOString().replace(/[:.]/g, "-")}.json`;

    const r2Res = await uploadR2Json(r2Key, {
      ...result,
      created_by: session.user.email,
      created_at: createdAt.toISOString(),
    });

    const db = getDb();
    let persisted = false;
    let insertedId: number | undefined;

    if (db) {
      const [inserted] = await db
        .insert(researchReports)
        .values({
          symbol: result.symbol,
          market: result.market,
          stance: result.stance,
          confidence: result.confidence,
          factsJson: result.facts,
          interpretationsJson: result.interpretations,
          risksJson: result.risks,
          bullThesis: result.bull_thesis,
          bearThesis: result.bear_thesis,
          riskVerdict: result.risk_verdict,
          synthesisMarkdown: result.synthesis_markdown,
          r2ObjectKey: r2Res.ok ? r2Res.key : null,
          modelName: result.model_name,
          createdBy: session.user.email,
          createdAt,
        })
        .returning({ id: researchReports.id });

      insertedId = inserted?.id;
      persisted = Boolean(insertedId);

      await db.insert(adminAuditLogs).values({
        actorUserId: session.user.id,
        actorEmail: session.user.email,
        action: "MASTRA_RESEARCH_ANALYZE",
        target: result.symbol,
        status: "OK",
        detailsJson: {
          market: result.market,
          stance: result.stance,
          model: result.model_name,
          r2Archived: r2Res.ok,
        },
      });
    }

    return NextResponse.json({
      report: {
        id: insertedId,
        ...result,
        r2_object_key: r2Res.ok ? r2Res.key : null,
        created_by: session.user.email,
        created_at: createdAt.toISOString(),
      },
      persisted,
      r2Archived: r2Res.ok,
    });
  } catch (err) {
    return NextResponse.json(
      {
        code: "MASTRA_EXECUTION_FAILED",
        message:
          err instanceof Error
            ? `Mastra AI 投研执行失败：${err.message}`
            : "Mastra AI 投研执行异常，请检查 LLM 配置或后端连接。",
      },
      { status: 502 },
    );
  }
}
