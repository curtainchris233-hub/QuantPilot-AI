"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { ArrowRight, CheckCircle2, Compass, FlaskConical, TrendingUp, X } from "lucide-react";
import { Button, Pill } from "@/components/ui";

export const ONBOARDING_DISMISSED_KEY = "qp.onboardingDismissed.v45";
const LEGACY_QUICK_START_KEY = "qp.quickStartDismissed";

const ONBOARDING_STEPS = [
  {
    step: 1,
    title: "免登录上手 · 看盘与模拟交易",
    summary: "不用注册登录，直接查看美股、港股、A 股与加密现货行情，并跟踪内置多策略模拟盘的买卖机会与收益表现。",
    href: "/screener",
    cta: "打开选股雷达",
    icon: Compass,
  },
  {
    step: 2,
    title: "K 线趋势、五维体检与 AI 研报",
    summary: "用多周期 K 线和防泄密历史复盘验证走势结构，再结合五维量化体检与可追溯证据研报，快速判断值不值得关注。",
    href: "/trend?symbol=NVDA",
    cta: "打开 K 线趋势",
    icon: TrendingUp,
  },
  {
    step: 3,
    title: "写策略先回测，再进模拟盘验证",
    summary: "用自然语言写下交易想法，系统扣除真实手续费与滑点完成历史检验；访客可在本地沙箱试跑，管理员可部署共享模拟盘。",
    href: "/strategy",
    cta: "前往策略中心",
    icon: FlaskConical,
  },
] as const;

export function OnboardingGuide() {
  const [visible, setVisible] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [activeStep, setActiveStep] = useState(0);

  useEffect(() => {
    try {
      const dismissedV45 = window.localStorage.getItem(ONBOARDING_DISMISSED_KEY) === "1";
      const dismissedLegacy = window.localStorage.getItem(LEGACY_QUICK_START_KEY) === "1";
      if (!dismissedV45 && !dismissedLegacy) {
        setVisible(true);
      }
    } catch {
      setVisible(true);
    }
  }, []);

  const skipOnboarding = () => {
    setVisible(false);
    try {
      window.localStorage.setItem(ONBOARDING_DISMISSED_KEY, "1");
      window.localStorage.setItem(LEGACY_QUICK_START_KEY, "1");
    } catch {
      /* ignore */
    }
  };

  if (!visible) return null;

  const current = ONBOARDING_STEPS[activeStep] || ONBOARDING_STEPS[0];
  const Icon = current.icon;

  return (
    <section
      aria-label="三步新手引导"
      data-testid="onboarding-guide"
      className="glass-card border-accent/25 bg-panelSolid/90 px-3.5 py-2 text-micro"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Pill tone="accent">新手引导</Pill>
          <span className="font-semibold text-ink">三步用好 QuantPilot AI：</span>
          <span className="text-inkSoft">
            {current.step}. {current.title}
          </span>
          <div className="flex items-center gap-1">
            {ONBOARDING_STEPS.map((s, idx) => (
              <button
                key={s.step}
                type="button"
                onClick={() => {
                  setActiveStep(idx);
                  setExpanded(true);
                }}
                aria-current={idx === activeStep ? "step" : undefined}
                className={clsx(
                  "num pressable rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors",
                  idx === activeStep
                    ? "border-accent bg-accent text-onAccent"
                    : "border-line bg-panelAlt text-muted hover:text-ink",
                )}
              >
                {s.step}/3
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            aria-expanded={expanded}
            className="pressable rounded-pill border border-line bg-panelSolid px-2.5 py-0.5 text-nano font-medium text-accentStrong hover:border-accent/45"
          >
            {expanded ? "收起说明" : "展开步骤"}
          </button>
          <button
            type="button"
            onClick={skipOnboarding}
            className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelAlt px-2.5 py-0.5 text-nano font-medium text-muted hover:text-ink"
          >
            <span>跳过新手引导</span>
            <X className="h-3 w-3" aria-hidden />
          </button>
        </div>
      </div>

      {expanded ? (
        <div className="mt-2.5 flex flex-col gap-2.5 border-t border-line/70 pt-2.5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control bg-accentSoft text-accentStrong">
              <Icon className="h-4 w-4" aria-hidden />
            </span>
            <div>
              <div className="text-label font-semibold text-ink">
                步骤 {current.step}：{current.title}
              </div>
              <p className="mt-0.5 text-micro text-inkSoft">{current.summary}</p>
            </div>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            <Link
              href={current.href}
              className="pressable inline-flex items-center gap-1 rounded-pill border border-accent/40 bg-accentSoft px-3 py-1 text-nano font-semibold text-accentStrong hover:bg-accent hover:text-onAccent"
            >
              {current.cta}
              <ArrowRight className="h-3 w-3" aria-hidden />
            </Link>
            {activeStep < ONBOARDING_STEPS.length - 1 ? (
              <Button size="sm" variant="secondary" onClick={() => setActiveStep((s) => s + 1)}>
                下一步
              </Button>
            ) : (
              <Button
                size="sm"
                variant="primary"
                onClick={skipOnboarding}
                icon={<CheckCircle2 className="h-3.5 w-3.5" aria-hidden />}
              >
                完成引导
              </Button>
            )}
          </div>
        </div>
      ) : null}
    </section>
  );
}
