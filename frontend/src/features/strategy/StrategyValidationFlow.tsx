"use client";

import clsx from "clsx";
import { AlertTriangle, CheckCircle2, CirclePlay, ChevronRight, ListChecks, ShieldCheck, TrendingUp } from "lucide-react";
import { Pill, type PillTone } from "@/components/ui";

/**
 * 策略验证流程（回测视图顶端）
 *
 * 设计基准：docs/design/approved/reference/04-strategy.png 顶部「创建规则 → 历史回测 → 样本外验证 → 模拟交易」。
 * 真实性约束：每一步的状态只能由真实数据推出，不允许出现「看起来做过了」的假勾。
 * 四种任务状态（未运行 / 执行中 / 已完成 / 失败）在这里与回测结果页脚使用同一套文案。
 */
export type ValidationStepStatus = "pending" | "running" | "active" | "paused" | "done" | "failed";

export type ValidationStep = {
  key: string;
  label: string;
  status: ValidationStepStatus;
  /** 状态的补充说明，例如「执行中 45%」「失败：行情不足」。 */
  detail?: string;
  onSelect?: () => void;
};

const STEP_ICONS: Record<string, typeof ListChecks> = {
  rules: ListChecks,
  backtest: TrendingUp,
  oos: ShieldCheck,
  paper: CirclePlay,
};

const STATUS_META: Record<ValidationStepStatus, { label: string; tone: PillTone }> = {
  pending: { label: "未运行", tone: "neutral" },
  running: { label: "执行中", tone: "accent" },
  active: { label: "运行中", tone: "positive" },
  paused: { label: "已暂停", tone: "caution" },
  done: { label: "已完成", tone: "positive" },
  failed: { label: "失败", tone: "negative" },
};

export function validationStatusLabel(status: ValidationStepStatus): string {
  return STATUS_META[status].label;
}

export function StrategyValidationFlow({
  steps,
  className,
}: {
  steps: ValidationStep[];
  className?: string;
}) {
  return (
    <section
      aria-label="验证流程"
      title="验证流程：创建规则 → 历史回测 → 样本外验证 → 模拟交易（点任意步骤直达对应工作区）"
      className={clsx("glass-card flex min-w-0 items-center px-2 py-1.5 sm:px-3", className)}
    >
      <ol className="grid min-w-0 flex-1 grid-cols-2 gap-1.5 sm:grid-cols-4 lg:flex lg:flex-nowrap lg:items-center">
        {steps.map((step, index) => {
          const Icon = STEP_ICONS[step.key] || ListChecks;
          const meta = STATUS_META[step.status];
          const active = step.status === "running" || step.status === "active";
          return (
            <li key={step.key} className="flex min-w-0 items-center gap-1.5 lg:flex-1 lg:gap-2">
              <button
                type="button"
                onClick={step.onSelect}
                disabled={!step.onSelect}
                aria-current={active ? "step" : undefined}
                title={step.detail ? `${step.label} · ${meta.label} · ${step.detail}` : `${step.label} · ${meta.label}`}
                className={clsx(
                  "pressable group flex min-w-0 items-center gap-2 rounded-pill px-1 py-0.5 text-left",
                  step.onSelect ? "hover:bg-accent/8" : "cursor-default",
                )}
              >
                <span className="relative inline-flex shrink-0">
                  <span
                    className={clsx(
                      "inline-flex h-11 w-11 items-center justify-center rounded-full border transition-colors duration-fast",
                      active
                        ? "border-accent bg-accentSoft/70 text-accentStrong ring-2 ring-accent/35"
                        : step.status === "done" || step.status === "active"
                          ? "border-accent/25 bg-accentSoft/60 text-accentStrong"
                          : step.status === "paused"
                            ? "border-caution/35 bg-cautionSoft/40 text-caution"
                          : step.status === "failed"
                            ? "border-negative/40 bg-negativeSoft text-negative"
                            : "border-line bg-panelAlt text-muted",
                    )}
                  >
                    <Icon className="h-[19px] w-[19px]" aria-hidden />
                  </span>
                  {step.status === "done" ? (
                    <CheckCircle2
                      className="absolute -bottom-0.5 -right-0.5 h-[15px] w-[15px] rounded-full bg-panelSolid text-positive"
                      aria-hidden
                    />
                  ) : null}
                  {step.status === "failed" ? (
                    <AlertTriangle
                      className="absolute -bottom-0.5 -right-0.5 h-[15px] w-[15px] rounded-full bg-panelSolid text-negative"
                      aria-hidden
                    />
                  ) : null}
                </span>

                <span className="min-w-0">
                  <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                    <span
                      className={clsx(
                        "whitespace-normal break-words text-micro font-semibold leading-snug sm:text-label",
                        step.status === "pending" ? "text-inkSoft" : "text-ink",
                      )}
                    >
                      {step.label}
                    </span>
                    <Pill tone={meta.tone} className="shrink-0">
                      {meta.label}
                    </Pill>
                  </span>
                  {step.detail ? (
                    <span className="mt-0.5 block whitespace-normal break-words text-nano leading-snug text-muted">
                      {step.detail}
                    </span>
                  ) : null}
                </span>
              </button>

              {index < steps.length - 1 ? (
                <ChevronRight className="hidden h-4 w-4 shrink-0 text-accent/35 lg:block" aria-hidden />
              ) : null}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
