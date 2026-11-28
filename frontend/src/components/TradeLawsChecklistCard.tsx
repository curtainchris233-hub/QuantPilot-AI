"use client";

import { useState } from "react";
import clsx from "clsx";
import { CheckCircle2, Scale, ShieldAlert, Sparkles, XCircle } from "lucide-react";
import {
  evaluateTradeLaws,
  type TradeLawCheckItem,
  type TradeLawsEvaluationResponse,
} from "@/lib/api";
import { Collapsible, InfoTip } from "@/components/motion";
import { Badge, Button, Card, CardHeader, Pill, type PillTone } from "@/components/ui";

function verdictTone(verdict?: string): PillTone {
  if (verdict === "GO") return "positive";
  if (verdict === "GO_SMALLER") return "caution";
  return "negative";
}

function statusTone(st: TradeLawCheckItem["status"]): PillTone {
  if (st === "pass") return "positive";
  if (st === "cut") return "caution";
  return "negative";
}

const INPUT_CLS =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none transition-colors focus:border-accent";

export function TradeLawsChecklistCard({
  symbol,
  side,
  accountId,
  quantity,
  entryPrice,
  stopLossPrice,
  takeProfitPrice,
  enforceOnSubmit,
  onToggleEnforce,
  latestEvaluation,
  onEvaluated,
}: {
  symbol: string;
  side: "BUY" | "SELL";
  accountId?: number;
  quantity: number;
  entryPrice: number | null;
  stopLossPrice: number | null;
  takeProfitPrice: number | null;
  enforceOnSubmit: boolean;
  onToggleEnforce: (val: boolean) => void;
  latestEvaluation: TradeLawsEvaluationResponse | null;
  onEvaluated: (res: TradeLawsEvaluationResponse | null) => void;
}) {
  const [pWin, setPWin] = useState("0.58");
  const [target2, setTarget2] = useState("");
  const [thesis, setThesis] = useState("多周期中枢上移，回踩静态支撑确认企稳后顺势做多。");
  const [edge, setEdge] = useState(
    "入场贴近静态筹码支撑，盈亏比高于 2:1。已扣除双边费率与 ATR 滑点仍具正期望。",
  );
  const [otherSide, setOtherSide] = useState(
    "短线破位止损盘与日内做市被动流动性提供对手盘。",
  );
  const [invalidation, setInvalidation] = useState("日线有效跌破结构止损防守位立即离场。");
  const [committeeDir, setCommitteeDir] = useState<"long" | "neutral" | "short">("long");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [running, setRunning] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const handleRunCheck = async () => {
    const cleanSym = symbol.trim().toUpperCase();
    if (!cleanSym) {
      setErrMsg("请先在上方委托单输入标的代码。");
      return;
    }
    setRunning(true);
    setErrMsg(null);
    try {
      const pw = Number(pWin);
      const t2 = target2.trim() ? Number(target2) : null;
      const res = await evaluateTradeLaws({
        symbol: cleanSym,
        side,
        account_id: accountId,
        quantity: quantity > 0 ? quantity : undefined,
        entry_price: entryPrice,
        stop_loss_price: stopLossPrice,
        target_1_price: takeProfitPrice,
        target_2_price: t2 && Number.isFinite(t2) ? t2 : null,
        p_win: Number.isFinite(pw) && pw > 0 ? pw : null,
        thesis,
        edge,
        other_side: otherSide,
        invalidation,
        committee_direction: committeeDir,
        has_bear_case: true,
        oos_end: "2026-11-01",
        backtest_recent_return: 0.08,
        backtest_older_return: 0.11,
        embargo_bars: 11,
        max_lookback_bars: 10,
        horizon_bars: 10,
      });
      onEvaluated(res);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "交易法则校验请求失败");
    } finally {
      setRunning(false);
    }
  };

  const nums = latestEvaluation?.numbers;

  return (
    <Card>
      <CardHeader
        title={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <Scale className="h-4 w-4 text-accent" aria-hidden />
            <span>交易台 18 条确定性法则闸门（Post-LLM Trade Laws）</span>
            <InfoTip text="在硬风控与黑天鹅否决之后运行的纯 Python 法则闸门：校验扣费滑点后期望值（EV）、公允价值、1/4 Kelly 封顶、不追高（≤1 ATR）、止损外 2 ATR 跳空压测、双重独立确认与 Brier 向下校准。只能把仓位收紧或否决，绝不放宽限额。" />
          </span>
        }
        description="复刻机构交易台前推纪律：多条「半仓保护」不叠乘（最低一次 0.50x），凯利/流动性/跳空压测严格按数学上限裁剪。"
        aside={
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-micro font-medium text-inkSoft">
              <input
                type="checkbox"
                checked={enforceOnSubmit}
                onChange={(e) => onToggleEnforce(e.target.checked)}
                className="h-3.5 w-3.5 accent-accent"
              />
              下单时强制串联法则闸门
            </label>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              onClick={() => setShowAdvanced((s) => !s)}
            >
              {showAdvanced ? "收起论据参数" : "编辑交易论据"}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="primary"
              loading={running}
              onClick={handleRunCheck}
              icon={<Sparkles className="h-3.5 w-3.5" aria-hidden />}
            >
              运行 18 条法则预检
            </Button>
          </div>
        }
      />

      <div className="space-y-3 border-t border-line px-3 py-3">
        <Collapsible open={showAdvanced}>
          <div className="grid gap-2.5 rounded-subcard border border-line/80 bg-panelAlt/65 p-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label className="mb-1 block text-nano font-medium text-inkSoft">
                主观/模型初始胜率 p_win (0.05 ~ 0.90)
              </label>
              <input
                type="number"
                step="0.01"
                min="0.05"
                max="0.95"
                value={pWin}
                onChange={(e) => setPWin(e.target.value)}
                className={clsx(INPUT_CLS, "num")}
              />
            </div>
            <div>
              <label className="mb-1 block text-nano font-medium text-inkSoft">
                第二止盈目标 T2（留空默认按 2.5R 测算）
              </label>
              <input
                type="number"
                step="any"
                value={target2}
                onChange={(e) => setTarget2(e.target.value)}
                placeholder="可选 T2 价格"
                className={clsx(INPUT_CLS, "num")}
              />
            </div>
            <div>
              <label className="mb-1 block text-nano font-medium text-inkSoft">
                多智能体委员会共识方向
              </label>
              <select
                value={committeeDir}
                onChange={(e) => setCommitteeDir(e.target.value as "long" | "neutral" | "short")}
                className={INPUT_CLS}
              >
                <option value="long">看多共振 (long)</option>
                <option value="neutral">分歧 / 中立 (neutral → 半仓)</option>
                <option value="short">看空反向 (short → 否决买入)</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-nano font-medium text-inkSoft">
                交易论点 Thesis（必填）
              </label>
              <input
                value={thesis}
                onChange={(e) => setThesis(e.target.value)}
                className={INPUT_CLS}
              />
            </div>
            <div>
              <label className="mb-1 block text-nano font-medium text-inkSoft">
                可验证优势 Edge（≤ 5 句）
              </label>
              <input value={edge} onChange={(e) => setEdge(e.target.value)} className={INPUT_CLS} />
            </div>
            <div>
              <label className="mb-1 block text-nano font-medium text-inkSoft">
                对手方审视 Other Side & 证伪条件
              </label>
              <div className="grid grid-cols-2 gap-1.5">
                <input
                  value={otherSide}
                  onChange={(e) => setOtherSide(e.target.value)}
                  placeholder="谁在接对手盘"
                  className={INPUT_CLS}
                />
                <input
                  value={invalidation}
                  onChange={(e) => setInvalidation(e.target.value)}
                  placeholder="失效离场条件"
                  className={INPUT_CLS}
                />
              </div>
            </div>
          </div>
        </Collapsible>

        {errMsg ? (
          <div className="rounded-control border border-negative/30 bg-negativeSoft/60 px-3 py-2 text-micro text-negative">
            {errMsg}
          </div>
        ) : null}

        {!latestEvaluation ? (
          <div className="rounded-control border border-dashed border-line bg-panelAlt/40 px-3 py-2.5 text-micro text-muted">
            填入上方委托标的、入场价、止损价与第一止盈目标价后，点击「运行 18 条法则预检」即可核验扣费滑点后 EV、公允价值、1/4 Kelly 与 2-ATR 跳空风险。
          </div>
        ) : (
          <div className="space-y-2.5">
            {/* Headline Verdict Strip */}
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/70 px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone={verdictTone(latestEvaluation.verdict)}>
                  {latestEvaluation.verdict} · 仓位系数 ×{latestEvaluation.size_factor.toFixed(2)}
                </Pill>
                <span className="text-micro font-medium text-ink">{latestEvaluation.summary}</span>
              </div>
              <div className="num flex items-center gap-2 text-nano text-muted">
                <span>通过 {latestEvaluation.passed_count}</span>
                <span>·</span>
                <span>缩仓 {latestEvaluation.cut_count}</span>
                <span>·</span>
                <span>否决 {latestEvaluation.failed_count}</span>
              </div>
            </div>

            {/* Key Quantitative Readouts */}
            {nums ? (
              <div className="num grid grid-cols-2 gap-2 text-micro sm:grid-cols-3 lg:grid-cols-6">
                <div className="rounded-control border border-line/70 bg-panelSolid px-2.5 py-1.5">
                  <div className="text-nano text-muted">净期望 EV (扣费滑点)</div>
                  <div
                    className={clsx(
                      "font-semibold",
                      (nums.ev_r ?? -1) > 0 ? "text-positive" : "text-negative",
                    )}
                  >
                    {nums.ev_r != null ? `${nums.ev_r >= 0 ? "+" : ""}${nums.ev_r.toFixed(2)}R` : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line/70 bg-panelSolid px-2.5 py-1.5">
                  <div className="text-nano text-muted">保守公允价值</div>
                  <div className="font-semibold text-ink">
                    {nums.fair_value != null ? nums.fair_value.toFixed(2) : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line/70 bg-panelSolid px-2.5 py-1.5">
                  <div className="text-nano text-muted">¼ Kelly 风险上限</div>
                  <div className="font-semibold text-ink">
                    {nums.kelly_quarter_risk_pct != null
                      ? `${nums.kelly_quarter_risk_pct.toFixed(2)}%`
                      : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line/70 bg-panelSolid px-2.5 py-1.5">
                  <div className="text-nano text-muted">偏离收盘 (ATR)</div>
                  <div className="font-semibold text-ink">
                    {nums.entry_vs_last_atr != null
                      ? `${nums.entry_vs_last_atr >= 0 ? "+" : ""}${nums.entry_vs_last_atr.toFixed(2)} ATR`
                      : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line/70 bg-panelSolid px-2.5 py-1.5">
                  <div className="text-nano text-muted">2-ATR 跳空最大亏损</div>
                  <div className="font-semibold text-ink">
                    {nums.gap_loss_pct != null ? `${nums.gap_loss_pct.toFixed(2)}%` : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line/70 bg-panelSolid px-2.5 py-1.5">
                  <div className="text-nano text-muted">建议折算数量</div>
                  <div className="font-semibold text-accentStrong">
                    {nums.recommended_quantity != null ? nums.recommended_quantity : "—"}
                  </div>
                </div>
              </div>
            ) : null}

            {/* 18-Law Grid */}
            <div className="grid grid-cols-1 gap-1.5 md:grid-cols-2">
              {latestEvaluation.results.map((item) => (
                <div
                  key={item.law}
                  className="flex items-start justify-between gap-2 rounded-control border border-line/70 bg-panelSolid px-2.5 py-2 text-nano"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-1.5 font-semibold text-ink">
                      {item.status === "pass" ? (
                        <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-positive" aria-hidden />
                      ) : item.status === "cut" ? (
                        <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
                      ) : (
                        <XCircle className="h-3.5 w-3.5 shrink-0 text-negative" aria-hidden />
                      )}
                      <span>{item.label_zh}</span>
                    </div>
                    <p className="leading-relaxed text-muted">{item.detail}</p>
                  </div>
                  <Badge tone={statusTone(item.status)}>
                    {item.status === "pass" ? "PASS" : item.status === "cut" ? "CUT" : "FAIL"}
                  </Badge>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}
