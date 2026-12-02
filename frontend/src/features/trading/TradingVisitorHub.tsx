"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { Coins, Eye, Grid3X3, Lock, Wallet } from "lucide-react";
import { ShadowAutopilotCockpit } from "@/components/ShadowAutopilotCockpit";
import { ShadowAlphaArenaPanel } from "@/components/ShadowAlphaArenaPanel";
const FormalSignalsAndVirtualAccountPanel = dynamic(
  () => import("@/components/FormalSignalsAndVirtualAccountPanel").then((m) => m.FormalSignalsAndVirtualAccountPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载策略虚拟账本与净值曲线…" rows={5} /> },
);
import ShadowTradingPanel from "@/components/ShadowTradingPanel";
const PortfolioRiskRadarPanel = dynamic(() => import("@/components/PortfolioRiskRadarPanel"), { ssr: false, loading: () => <LoadingBlock label="正在加载组合风控与相关性压测…" rows={5} /> });
const OnchainSpotRiskPanel = dynamic(() => import("@/components/OnchainSpotRiskPanel"), { ssr: false, loading: () => <LoadingBlock label="正在加载链上现货风控模拟…" rows={5} /> });
import { MotionPanel } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  LoadingBlock,
  PageHead,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
} from "@/components/ui";

export type VisitorTradingTab = "shadow_autopilot" | "portfolio_risk" | "onchain" | "safety_arch";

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
    desc: "所有通过硬风控的委托先进入「待人工确认」队列，必须由你核对价位、止损与风险敞口后点击「批准执行」才发往券商或交易所。",
  },
  LIVE_AUTO: {
    label: "档位 3 · 受控全自动实盘",
    short: "受控全自动",
    tone: "negative",
    desc: "需通过显式确认短语解锁并持有单策略独立实盘授权书；通过全部硬风控闸门的委托方才发往目标账户。",
  },
};

export function TradingVisitorHub({ initialTab }: { initialTab: VisitorTradingTab }) {
  const [vTab, setVTab] = useState<VisitorTradingTab>(initialTab);
  const [refreshTick, setRefreshTick] = useState(0);

  return (
    <div className="space-y-3.5">
      {/* Top Identity Banner: Explicit Public Visitor Mode + Admin Login CTA */}
      <div
        data-testid="page-admin-login-banner"
        className="flex flex-wrap items-center justify-between gap-3 rounded-[14px] border border-accent/35 bg-accentSoft/45 px-4 py-3 text-micro shadow-subcard"
      >
        <div className="flex min-w-0 items-center gap-2.5 text-ink">
          <Lock className="h-4 w-4 shrink-0 text-accentStrong" aria-hidden />
          <span>
            <strong>当前为公开浏览模式</strong> · 共享模拟盘持仓与风控压测可免费浏览；邮件配置、共享模拟盘管理与券商风控需管理员登录。
          </span>
        </div>
        <Button variant="primary" size="sm" href="/login?next=/trading" className="shrink-0">
          管理员登录
        </Button>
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
        ariaLabel="自动影子盘功能视图"
        size="md"
        value={vTab}
        onChange={setVTab}
        items={[
          {
            id: "shadow_autopilot",
            label: "影子盘总览与榜单",
            icon: <Wallet className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "portfolio_risk",
            label: "组合风控与相关性压测",
            icon: <Grid3X3 className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "onchain",
            label: "链上现货风控模拟",
            icon: <Coins className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "safety_arch",
            label: "实盘安全锁说明",
            icon: <Eye className="h-3.5 w-3.5" aria-hidden />,
          },
        ]}
      />

      <MotionPanel panelKey={vTab}>
        {vTab === "shadow_autopilot" ? (
          <div className="space-y-4">
            <ShadowAutopilotCockpit mode="full" onAfterRun={() => setRefreshTick((t) => t + 1)} />
            <ShadowAlphaArenaPanel
              refreshKey={refreshTick}
              onAfterPrune={() => setRefreshTick((t) => t + 1)}
            />
            <FormalSignalsAndVirtualAccountPanel key={refreshTick} />
            <ShadowTradingPanel refreshSignal={refreshTick} />
          </div>
        ) : null}
        {vTab === "portfolio_risk" ? <PortfolioRiskRadarPanel /> : null}
        {vTab === "onchain" ? <OnchainSpotRiskPanel /> : null}
        {vTab === "safety_arch" ? (
          <div className="space-y-3.5">
            <Card>
              <CardHeader
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span>三档渐进资金安全架构与单策略实盘准入规范</span>
                    <Badge tone="caution">架构说明与演示样例 · 无下单入口</Badge>
                  </span>
                }
                description="真实下单默认关闭；严禁未经历史独立考核、虚拟影子盘观察与人工独立授权的策略直接触碰真实资金。"
              />
              <div className="grid gap-3 border-t border-line p-4 lg:grid-cols-3">
                {(["READ_ONLY_PAPER", "SEMI_AUTO", "LIVE_AUTO"] as const).map((m) => {
                  const meta = TRADING_MODE_META[m];
                  return (
                    <div
                      key={m}
                      className="flex flex-col justify-between rounded-subcard border border-line bg-panelSolid p-3.5"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-body font-semibold text-ink">{meta.label}</span>
                          <Pill tone={meta.tone}>{meta.short}</Pill>
                        </div>
                        <p className="mt-1.5 text-micro leading-relaxed text-inkSoft">{meta.desc}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="grid gap-3 border-t border-line bg-panelAlt/45 p-4 md:grid-cols-2">
                <div className="rounded-subcard border border-line bg-panelSolid p-3 text-micro">
                  <div className="font-semibold text-ink">全局急停开关精确作用边界</div>
                  <p className="mt-1 leading-relaxed text-inkSoft">
                    触发后立即：① 拦截一切新开仓委托；② 自动撤销待人工确认、已报未成及部分成交挂单；③ 暂停全部运行中机器人并强制退回半自动模式；④{" "}
                    <strong>不自动市价清仓已有持仓</strong>（保留人工减仓平仓通道，防止极端流动性枯竭时市价倾泻造成二次滑点踩踏）。
                  </p>
                </div>
                <div className="rounded-subcard border border-line bg-panelSolid p-3 text-micro">
                  <div className="font-semibold text-ink">单策略实盘授权与持仓归因</div>
                  <p className="mt-1 leading-relaxed text-inkSoft">
                    实盘委托除通过全局硬风控与 18 条交易法则外，必须匹配未过期的单策略授权书（限定策略版本、账户、标的白名单、分配资金上限与单笔风险）；一旦策略退役或实盘偏离超限，系统自动吊销授权并停机。
                  </p>
                </div>
              </div>
            </Card>

            <Card>
              <CardHeader
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span>委托风控审计链只读示意</span>
                    <Badge tone="caution">演示数据 · 非真实委托记录</Badge>
                  </span>
                }
                description="展示管理员视角下每一笔委托经过硬风控、黑天鹅复核与订单状态机的留痕格式。"
              />
              <TableWrap>
                <thead>
                  <tr>
                    <Th>演示场景</Th>
                    <Th>标的 / 方向</Th>
                    <Th>环境</Th>
                    <Th>委托状态</Th>
                    <Th>风控闸门审计结论（示例）</Th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <Td className="text-micro text-muted">样例 1 · 半自动待复核</Td>
                    <Td className="num font-semibold text-ink">NVDA · 买入</Td>
                    <Td>
                      <Pill tone="accent">模拟盘</Pill>
                    </Td>
                    <Td>
                      <Pill tone="caution">待人工确认</Pill>
                    </Td>
                    <Td className="text-micro text-inkSoft">
                      通过单笔风险 ≤ 1.5% 与 20 日流动性校验，等待人工复核批准
                    </Td>
                  </tr>
                  <tr>
                    <Td className="text-micro text-muted">样例 2 · 无止损硬拦截</Td>
                    <Td className="num font-semibold text-ink">BTC-USDT · 买入</Td>
                    <Td>
                      <Pill tone="caution">测试网</Pill>
                    </Td>
                    <Td>
                      <Pill tone="negative">风控拦截</Pill>
                    </Td>
                    <Td className="text-micro text-negative">
                      开仓缺少有效止损防守价（强制止损保护已开启），已在本地网关拒绝
                    </Td>
                  </tr>
                </tbody>
              </TableWrap>
            </Card>
          </div>
        ) : null}
      </MotionPanel>
    </div>
  );
}
