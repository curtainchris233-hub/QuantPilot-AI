"use client";

import { useEffect, useMemo, useState } from "react";
import { RotateCcw, Save, SlidersHorizontal } from "lucide-react";
import {
  ApiError,
  updateConfig,
  type AppConfig,
} from "@/lib/api";
import { InfoTip, useToast } from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  formatDateTime,
} from "@/components/ui";

export type LocalScoringWeights = {
  trendWeight: number;      // 趋势/时机权重
  valuationWeight: number;  // 估值/投资价值权重
  momentumWeight: number;   // 动量与景气权重
  riskPenalty: number;      // 风险扣减系数
};

export const SCORING_WEIGHTS_STORAGE_KEY = "qp.scoringWeights.v1";

export const DEFAULT_SCORING_WEIGHTS: LocalScoringWeights = {
  trendWeight: 0.35,
  valuationWeight: 0.40,
  momentumWeight: 0.25,
  riskPenalty: 0.20,
};

const DEFAULT_ADMIN_THRESHOLDS: Record<string, string> = {
  l2_min_investment: "65",
  l2_min_timing: "60",
  l2_max_risk: "45",
  l1_max_risk_trigger: "75",
};

const THRESHOLD_LABEL: Record<string, string> = {
  l2_min_investment: "交易计划最低投资分",
  l2_min_timing: "交易计划最低时机分",
  l2_max_risk: "交易计划最高风险分",
  l1_max_risk_trigger: "风控退出触发红线",
};

const INPUT_CLS =
  "num w-24 rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1 text-right text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function readLocalScoringWeights(): LocalScoringWeights {
  if (typeof window === "undefined") return DEFAULT_SCORING_WEIGHTS;
  try {
    const raw = window.localStorage.getItem(SCORING_WEIGHTS_STORAGE_KEY);
    if (!raw) return DEFAULT_SCORING_WEIGHTS;
    const p = JSON.parse(raw) as Partial<LocalScoringWeights>;
    const numOr = (v: unknown, fallback: number) =>
      typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1 ? v : fallback;
    return {
      trendWeight: numOr(p.trendWeight, DEFAULT_SCORING_WEIGHTS.trendWeight),
      valuationWeight: numOr(p.valuationWeight, DEFAULT_SCORING_WEIGHTS.valuationWeight),
      momentumWeight: numOr(p.momentumWeight, DEFAULT_SCORING_WEIGHTS.momentumWeight),
      riskPenalty: numOr(p.riskPenalty, DEFAULT_SCORING_WEIGHTS.riskPenalty),
    };
  } catch {
    return DEFAULT_SCORING_WEIGHTS;
  }
}

export function saveLocalScoringWeights(weights: LocalScoringWeights): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(SCORING_WEIGHTS_STORAGE_KEY, JSON.stringify(weights));
  } catch {
    /* ignore */
  }
}

type ConfigState =
  | { state: "loading" }
  | { state: "ready"; data: AppConfig }
  | { state: "error"; error: string; code?: string };

export function ScoringWeightsCard({
  canAccessPrivate,
  configState,
  persisted,
  persistenceHealthy,
  onConfigUpdated,
  onRetryLoad,
}: {
  canAccessPrivate: boolean;
  configState: ConfigState;
  persisted: boolean | null;
  persistenceHealthy: boolean | null;
  onConfigUpdated: (res: { config: AppConfig; persisted: boolean }) => void;
  onRetryLoad: () => void;
}) {
  const { toast } = useToast();

  const [trend, setTrend] = useState(String(DEFAULT_SCORING_WEIGHTS.trendWeight));
  const [valuation, setValuation] = useState(String(DEFAULT_SCORING_WEIGHTS.valuationWeight));
  const [momentum, setMomentum] = useState(String(DEFAULT_SCORING_WEIGHTS.momentumWeight));
  const [riskPenalty, setRiskPenalty] = useState(String(DEFAULT_SCORING_WEIGHTS.riskPenalty));

  const [thresholds, setThresholds] = useState<Record<string, string>>(DEFAULT_ADMIN_THRESHOLDS);
  const [saving, setSaving] = useState(false);
  const [savedTick, setSavedTick] = useState(false);

  // 初始化本地偏好；管理员加载到后端配置后同步权重与阈值
  useEffect(() => {
    const local = readLocalScoringWeights();
    setTrend(String(local.trendWeight));
    setValuation(String(local.valuationWeight));
    setMomentum(String(local.momentumWeight));
    setRiskPenalty(String(local.riskPenalty));
  }, []);

  useEffect(() => {
    if (!canAccessPrivate || configState.state !== "ready") return;
    const sw = configState.data.scoring_weights || {};
    const inv = typeof sw.investment_weight === "number" ? sw.investment_weight : DEFAULT_SCORING_WEIGHTS.valuationWeight;
    const tim = typeof sw.timing_weight === "number" ? sw.timing_weight : DEFAULT_SCORING_WEIGHTS.trendWeight;
    const rp = typeof sw.risk_penalty === "number" ? sw.risk_penalty : DEFAULT_SCORING_WEIGHTS.riskPenalty;
    const mom = Math.max(0, Number((1 - inv - tim).toFixed(2)));
    setValuation(String(inv));
    setTrend(String(tim));
    setMomentum(String(mom));
    setRiskPenalty(String(rp));

    const nextT: Record<string, string> = {};
    for (const [k, v] of Object.entries(configState.data.decision_thresholds || {})) {
      nextT[k] = String(v);
    }
    if (Object.keys(nextT).length > 0) {
      setThresholds(nextT);
    }
  }, [canAccessPrivate, configState]);

  const parsedSum = useMemo(() => {
    const t = Number(trend) || 0;
    const v = Number(valuation) || 0;
    const m = Number(momentum) || 0;
    return Number((t + v + m).toFixed(2));
  }, [trend, valuation, momentum]);

  const sumBalanced = Math.abs(parsedSum - 1) <= 0.01;

  const handleReset = () => {
    setTrend(String(DEFAULT_SCORING_WEIGHTS.trendWeight));
    setValuation(String(DEFAULT_SCORING_WEIGHTS.valuationWeight));
    setMomentum(String(DEFAULT_SCORING_WEIGHTS.momentumWeight));
    setRiskPenalty(String(DEFAULT_SCORING_WEIGHTS.riskPenalty));
    setThresholds(DEFAULT_ADMIN_THRESHOLDS);
    saveLocalScoringWeights(DEFAULT_SCORING_WEIGHTS);
    toast({
      tone: "info",
      title: "已重置为默认 3D 评分权重",
      description: canAccessPrivate
        ? "本地权重已恢复默认，点击「保存权重偏好」可同步至服务端。"
        : "已恢复默认权重（估值 0.40 · 趋势 0.35 · 动量 0.25 · 风控扣减 0.20）。",
    });
  };

  const handleSave = async () => {
    const t = Number(trend);
    const v = Number(valuation);
    const m = Number(momentum);
    const rp = Number(riskPenalty);

    if (
      !Number.isFinite(t) ||
      !Number.isFinite(v) ||
      !Number.isFinite(m) ||
      !Number.isFinite(rp) ||
      t < 0 ||
      v < 0 ||
      m < 0 ||
      rp < 0 ||
      t > 1 ||
      v > 1 ||
      m > 1 ||
      rp > 1
    ) {
      toast({ tone: "danger", title: "请输入 0 到 1 之间的有效数值" });
      return;
    }

    const nextLocal: LocalScoringWeights = {
      trendWeight: Number(t.toFixed(2)),
      valuationWeight: Number(v.toFixed(2)),
      momentumWeight: Number(m.toFixed(2)),
      riskPenalty: Number(rp.toFixed(2)),
    };
    saveLocalScoringWeights(nextLocal);

    if (!canAccessPrivate) {
      setSavedTick(true);
      window.setTimeout(() => setSavedTick(false), 1400);
      // 评分由服务端计算，本机权重不会被任何页面读取；这里只能说"存了草稿"，不能说"已应用"。
      toast({
        tone: "info",
        title: "已保存本机草稿（不改变评分）",
        description:
          "综合评分由服务端计算；游客保存的权重仅作本机记录用于自测对照，不会改变选股雷达或个股研究的任何评分。",
      });
      return;
    }

    setSaving(true);
    try {
      const numericThresholds: Record<string, number> = {};
      for (const [k, rawVal] of Object.entries(thresholds)) {
        const num = Number(rawVal);
        if (Number.isFinite(num)) numericThresholds[k] = num;
      }
      const res = await updateConfig({
        scoring_weights: {
          investment_weight: nextLocal.valuationWeight,
          timing_weight: nextLocal.trendWeight,
          risk_penalty: nextLocal.riskPenalty,
        },
        decision_thresholds: numericThresholds,
      });
      onConfigUpdated({ config: res.config, persisted: res.persisted });
      setSavedTick(true);
      window.setTimeout(() => setSavedTick(false), 1400);
      // 只有后端确认写入持久化存储才说"生效"；否则如实告知重启会丢，避免乐观提示。
      const stored = res.persisted === true;
      toast({
        tone: stored ? "success" : "warn",
        title: stored ? "3D 综合评分权重与阈值已保存生效" : "权重已提交，但服务端未持久化",
        description: stored
          ? res.message || "已同步更新服务端评分融合权重与决策红线。"
          : "后端报告未能写入持久化存储：本次仅在当前进程内生效，重启后会恢复旧值。请检查后端写盘/数据库状态。",
      });
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: "服务端权重保存失败",
        description: `${err.message || "请检查后端配置状态"}（本机偏好已保存）`,
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card data-testid="scoring-weights-card">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <SlidersHorizontal className="h-4 w-4 text-accent" aria-hidden />
            <span>3D 综合评分权重偏好</span>
            <Pill tone={sumBalanced ? "positive" : "caution"}>
              三维合计 {parsedSum.toFixed(2)}
            </Pill>
            {canAccessPrivate && configState.state === "ready" && persistenceHealthy !== false ? (
              <Pill tone="accent">
                {persisted ? "已云端持久化" : "服务端默认"}
              </Pill>
            ) : (
              <Pill tone="neutral">本机草稿 · 不参与评分</Pill>
            )}
            <InfoTip text="用于控制选股雷达与个股研究中的三维综合评分融合：估值（投资价值）、趋势（交易时机）、动量（景气与量价）三项权重建议合计为 1.00，风险扣减系数用于惩罚高波动或高回撤标的。" />
          </span>
        }
        description="管理员：写入服务端评分融合权重与决策红线；游客：仅保存本机草稿用于对照，评分始终由服务端计算。"
        aside={
          <div className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant="ghost"
              disabled={saving}
              icon={<RotateCcw className="h-3.5 w-3.5" aria-hidden />}
              onClick={handleReset}
            >
              重置默认
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={saving}
              success={savedTick}
              icon={<Save className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => void handleSave()}
            >
              保存权重偏好
            </Button>
          </div>
        }
      />

      <div className="space-y-3 border-t border-line p-4">
        {canAccessPrivate && configState.state === "loading" ? (
          <LoadingBlock label="正在读取服务端评分权重与阈值…" rows={3} />
        ) : canAccessPrivate && configState.state === "error" ? (
          <ErrorBlock
            title="服务端评分权重读取失败"
            message={`${configState.error}。当前可继续修改并保存本机权重偏好。`}
            onRetry={onRetryLoad}
          />
        ) : null}

        {canAccessPrivate && configState.state === "ready" && persistenceHealthy === false ? (
          <Notice tone="warn" title="数据库连接受限：当前修改仅对本次运行有效">
            <span className="text-micro">请先在「账户与安全」中检查数据库连接状态。</span>
          </Notice>
        ) : null}

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="space-y-2.5">
            <div className="flex items-center justify-between text-label font-medium text-inkSoft">
              <span>三维评分融合权重</span>
              <span className="text-nano text-muted">估值 + 趋势 + 动量建议合计 1.00</span>
            </div>

            <div className="space-y-2">
              <label className="flex items-center justify-between gap-2 text-micro">
                <span className="text-inkSoft">估值 / 投资价值权重</span>
                <input
                  type="number"
                  min={0}
                  max={1}
                  step="0.05"
                  aria-label="估值权重"
                  value={valuation}
                  onChange={(e) => setValuation(e.target.value)}
                  className={INPUT_CLS}
                />
              </label>

              <label className="flex items-center justify-between gap-2 text-micro">
                <span className="text-inkSoft">趋势 / 交易时机权重</span>
                <input
                  type="number"
                  min={0}
                  max={1}
                  step="0.05"
                  aria-label="趋势权重"
                  value={trend}
                  onChange={(e) => setTrend(e.target.value)}
                  className={INPUT_CLS}
                />
              </label>

              <label className="flex items-center justify-between gap-2 text-micro">
                <span className="text-inkSoft">动量 / 景气强度权重</span>
                <input
                  type="number"
                  min={0}
                  max={1}
                  step="0.05"
                  aria-label="动量权重"
                  value={momentum}
                  onChange={(e) => setMomentum(e.target.value)}
                  className={INPUT_CLS}
                />
              </label>

              <label className="flex items-center justify-between gap-2 border-t border-line/60 pt-2 text-micro">
                <span className="text-inkSoft">风险扣减系数</span>
                <input
                  type="number"
                  min={0}
                  max={1}
                  step="0.05"
                  aria-label="风险扣减系数"
                  value={riskPenalty}
                  onChange={(e) => setRiskPenalty(e.target.value)}
                  className={INPUT_CLS}
                />
              </label>
            </div>
          </div>

          {canAccessPrivate && configState.state === "ready" ? (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between text-label font-medium text-inkSoft">
                <span>全局信号决策阈值（管理员）</span>
                <span className="text-nano text-muted">0–100 分制</span>
              </div>
              <div className="space-y-2">
                {Object.entries(thresholds).map(([k, v]) => (
                  <label key={k} className="flex items-center justify-between gap-2 text-micro">
                    <span className="text-inkSoft">{THRESHOLD_LABEL[k] || k}</span>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      step="1"
                      value={v}
                      onChange={(e) =>
                        setThresholds((prev) => ({ ...prev, [k]: e.target.value }))
                      }
                      className={INPUT_CLS}
                    />
                  </label>
                ))}
              </div>
            </div>
          ) : (
            <div className="flex flex-col justify-between rounded-subcard border border-line bg-panelAlt/45 p-3.5 text-micro">
              <div className="space-y-1.5">
                <div className="font-semibold text-ink">偏好作用范围说明</div>
                <p className="text-nano leading-relaxed text-inkSoft">
                  公开模式下，您在此调整的 3D 评分权重会保存在当前浏览器，用于个人研究排序与参考；云端共享策略信号仍严格执行服务端统一风控红线。
                </p>
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-1.5 text-nano text-muted">
                <span>默认推荐配比：估值 0.40 · 趋势 0.35 · 动量 0.25 · 风险扣减 0.20</span>
              </div>
            </div>
          )}
        </div>

        {canAccessPrivate && configState.state === "ready" ? (
          <div className="border-t border-line/60 pt-2 text-nano text-muted">
            默认股票池 <span className="num text-inkSoft">{configState.data.default_universe.length}</span> 只 · 基准{" "}
            <span className="num text-inkSoft">{configState.data.benchmark}</span> ·
            {configState.data.updated_at
              ? ` 最近保存 ${formatDateTime(configState.data.updated_at)}`
              : " 标准默认配置"}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
