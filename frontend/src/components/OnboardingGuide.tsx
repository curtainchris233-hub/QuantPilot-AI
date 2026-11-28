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
    title: "打开就能用 · 先看热门主线与个股",
    summary: "不用注册账号，直接看美股（NVDA）、港股（0700.HK）、A 股（600519.SH）与加密现货（BTC-USDT）的最新行情、主线强弱与官方公告。",
    href: "/stock/NVDA",
    cta: "先看看 NVDA 详情",
    icon: Compass,
  },
  {
    step: 2,
    title: "盯住放量异动与 K 线趋势复盘",
    summary: "支持日线、4 小时、1 小时同步看图和历史回放，还能把你当下的看涨/看跌判断记下来，满 12 根 K 线后自动检验准不准。",
    href: "/trend?symbol=NVDA",
    cta: "打开 K 线趋势与复盘本",
    icon: TrendingUp,
  },
  {
    step: 3,
    title: "先在后台模拟验证，靠谱再做决定",
    summary: "所有策略先扣除手续费和滑点跑历史测试，在后台任务中心排队运行，绝不直接替你动真钱；想备份自选随时按需同步云端。",
    href: "/strategy?tab=single",
    cta: "去策略中心测一测",
    icon: FlaskConical,
  },
] as const;

export function OnboardingGuide() {
  const [visible, setVisible] = useState(false);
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
      aria-label="三步新手引导（免注册直接上手）"
      data-testid="onboarding-guide"
      className="glass-card border-accent/25 bg-panelSolid/90 px-4 py-3 text-micro"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Pill tone="accent">新手引导 · 免注册起步</Pill>
          <span className="font-semibold text-ink">三步轻松上手 QuantPilot AI v4.6</span>
          <div className="flex items-center gap-1">
            {ONBOARDING_STEPS.map((s, idx) => (
              <button
                key={s.step}
                type="button"
                onClick={() => setActiveStep(idx)}
                aria-current={idx === activeStep ? "step" : undefined}
                className={clsx(
                  "num pressable rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors",
                  idx === activeStep
                    ? "border-accent bg-accent text-white"
                    : "border-line bg-panelAlt text-muted hover:text-ink",
                )}
              >
                {s.step}/3
              </button>
            ))}
          </div>
        </div>

        <button
          type="button"
          onClick={skipOnboarding}
          aria-label="跳过新手引导"
          className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelAlt px-2.5 py-0.5 text-nano font-medium text-muted hover:text-ink"
        >
          <span>跳过引导</span>
          <X className="h-3 w-3" aria-hidden />
        </button>
      </div>

      <div className="mt-2.5 flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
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
            className="pressable inline-flex items-center gap-1 rounded-pill border border-accent/40 bg-accentSoft px-3 py-1 text-nano font-semibold text-accentStrong hover:bg-accent hover:text-white"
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
    </section>
  );
}
