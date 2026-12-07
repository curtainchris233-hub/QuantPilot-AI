"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowRight,
  Coins,
  Grid3X3,
  Lock,
  ShieldCheck,
  Trophy,
  Wallet,
} from "lucide-react";
import { ShadowAutopilotCockpit } from "@/components/ShadowAutopilotCockpit";
import { ShadowAlphaArenaPanel } from "@/components/ShadowAlphaArenaPanel";
import { InfoTip, MotionPanel } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  LoadingBlock,
  PageHead,
  Pill,
  SegmentedTabs,
  type PillTone,
} from "@/components/ui";
import { useViewer } from "@/lib/viewer";

const PortfolioRiskRadarPanel = dynamic(() => import("@/components/PortfolioRiskRadarPanel"), {
  ssr: false,
  loading: () => <LoadingBlock label="正在加载组合风控与相关性压测…" rows={5} />,
});
const OnchainSpotRiskPanel = dynamic(() => import("@/components/OnchainSpotRiskPanel"), {
  ssr: false,
  loading: () => <LoadingBlock label="正在加载链上与执行风控模拟器…" rows={5} />,
});

export type VisitorTradingTab = "overview" | "arena" | "portfolio_risk" | "onchain";

export const TRADING_MODE_META: Record<
  string,
  { label: string; short: string; tone: PillTone; desc: string }
> = {
  READ_ONLY_PAPER: {
    label: "档位 1 · 模拟与测试环境（默认）",
    short: "只读 + 模拟盘",
    tone: "accent",
    desc: "真实账户仅允许同步持仓；策略与试单仅允许路由至本地模拟盘或券商测试环境，代码层硬拦截任何真实资金下单。",
  },
  SEMI_AUTO: {
    label: "档位 2 · 半自动人工确认",
    short: "半自动确认",
    tone: "caution",
    desc: "所有通过硬风控的委托先进入「待人工确认」队列，必须核对价位、止损与风险敞口后手动批准才可路由。",
  },
  LIVE_AUTO: {
    label: "档位 3 · 受控全自动实盘",
    short: "实盘默认锁定",
    tone: "negative",
    desc: "需通过显式确认短语解锁并持有单策略独立实盘授权书；当前网页端固定关闭且不提供任何实盘下单入口。",
  },
};

export function ExecutionSafetySummaryCard() {
  return (
    <Card data-testid="execution-safety-summary-card">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
            <span>三级执行安全边界摘要</span>
            <Badge tone="neutral">实盘通道默认锁定</Badge>
            <InfoTip text="触发全局急停后立即拦截一切新开仓、撤销未成交挂单并暂停策略机器人，但绝不自动市价倾泻已有持仓；单策略实盘必须经过独立历史回测、虚拟影子盘观察与人工授权。" />
          </span>
        }
        description="本页不展示演示委托或模拟样例；管理员角色不等于实盘许可，本前端始终不提供真实资金下单入口。"
        aside={
          <Button
            size="sm"
            variant="secondary"
            href="/settings?tab=security"
            icon={<ArrowRight className="h-3.5 w-3.5" aria-hidden />}
          >
            查看完整权限与安全矩阵
          </Button>
        }
      />
      <div
        role="list"
        aria-label="三级执行安全边界"
        className="grid gap-3 border-t border-line p-4 lg:grid-cols-3"
      >
        {(["READ_ONLY_PAPER", "SEMI_AUTO", "LIVE_AUTO"] as const).map((modeKey) => {
          const meta = TRADING_MODE_META[modeKey];
          return (
            <div
              key={modeKey}
              role="listitem"
              className="flex flex-col justify-between rounded-subcard border border-line bg-panelSolid p-3"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-micro font-semibold text-ink">{meta.label}</span>
                  <Pill tone={meta.tone}>{meta.short}</Pill>
                </div>
                <p className="mt-1.5 text-nano leading-relaxed text-inkSoft">{meta.desc}</p>
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

export function TradingVisitorHub({ initialTab }: { initialTab: VisitorTradingTab }) {
  const [vTab, setVTab] = useState<VisitorTradingTab>(initialTab);
  const [refreshTick, setRefreshTick] = useState(0);
  const { role } = useViewer();

  useEffect(() => {
    setVTab(initialTab);
  }, [initialTab]);

  const handleTabChange = useCallback((next: VisitorTradingTab) => {
    setVTab(next);
    if (typeof window !== "undefined") {
      const nextUrl = next === "overview" ? "/trading" : `/trading?tab=${encodeURIComponent(next)}`;
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, []);

  const isPublicVisitor = role === "public";
  const accessBannerTitle = isPublicVisitor
    ? "当前为公开浏览模式"
    : role === "admin"
      ? "当前为管理员配置身份"
      : "当前为本地研究身份";

  return (
    <div className="space-y-3.5">
      {/* Top Identity Banner: Explicit Public Visitor Mode + Admin Login CTA */}
      <div
        data-testid="page-admin-login-banner"
        className="flex flex-wrap items-center justify-between gap-3 rounded-[14px] border border-accent/35 bg-accentSoft/45 px-4 py-3 text-micro shadow-subcard"
      >
        <div className="flex min-w-0 items-center gap-2.5 text-ink">
          <Lock className="h-4 w-4 shrink-0 text-accentStrong" aria-hidden />
          <span className="min-w-0 break-words leading-relaxed">
            <strong>{accessBannerTitle}</strong> · 共享模拟盘持仓、策略榜单、组合压测与链上风控均可免费测算；管理员角色不等于实盘许可，本前端始终不提供真实下单入口。
          </span>
        </div>
        {isPublicVisitor ? (
          <Button variant="primary" size="sm" href="/login?next=/trading" className="shrink-0">
            管理员登录
          </Button>
        ) : (
          <Button variant="secondary" size="sm" href="/settings?tab=security" className="shrink-0">
            查看账户与权限
          </Button>
        )}
      </div>

      <PageHead
        stage="策略执行 · 模拟跟单与风控"
        title="模拟交易（影子盘）与风控"
        subtitle={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <span>默认使用虚拟资金按真实市场规则自动模拟成交并记录净值；真实资金券商通道默认安全锁定。</span>
            <Pill tone="positive">虚拟模拟盘 · 零真金风险</Pill>
          </span>
        }
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button href="/signals" variant="primary" size="sm">
              今日机会与早晚报 →
            </Button>
            <Button href="/strategy" variant="secondary" size="sm">
              去策略中心写新策略
            </Button>
          </div>
        }
      />

      <SegmentedTabs<VisitorTradingTab>
        ariaLabel="模拟交易四维工作台"
        size="md"
        value={vTab}
        onChange={handleTabChange}
        items={[
          {
            id: "overview",
            label: "组合总览与持仓",
            icon: <Wallet className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "arena",
            label: "多策略竞技榜单",
            icon: <Trophy className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "portfolio_risk",
            label: "组合风控与压测",
            icon: <Grid3X3 className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "onchain",
            label: "链上与执行风控",
            icon: <Coins className="h-3.5 w-3.5" aria-hidden />,
          },
        ]}
      />

      <MotionPanel panelKey={vTab}>
        {vTab === "overview" ? (
          <ShadowAutopilotCockpit
            mode="full"
            hideEmailCard
            onAfterRun={() => setRefreshTick((t) => t + 1)}
          />
        ) : null}
        {vTab === "arena" ? (
          <ShadowAlphaArenaPanel
            refreshKey={refreshTick}
            onAfterPrune={() => setRefreshTick((t) => t + 1)}
          />
        ) : null}
        {vTab === "portfolio_risk" ? <PortfolioRiskRadarPanel /> : null}
        {vTab === "onchain" ? (
          <div className="space-y-3.5">
            <OnchainSpotRiskPanel />
            <ExecutionSafetySummaryCard />
          </div>
        ) : null}
      </MotionPanel>
    </div>
  );
}
