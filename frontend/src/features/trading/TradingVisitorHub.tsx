"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import {
  Ban,
  Coins,
  Eye,
  Grid3X3,
  Lock,
  ShieldCheck,
  UserRound,
  Wallet,
} from "lucide-react";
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
  EmptyBlock,
  LoadingBlock,
  Notice,
  PageHead,
  Pill,
  SegmentedTabs,
  type PillTone,
} from "@/components/ui";
import { useViewer } from "@/lib/viewer";
import { liveRestrictionLabelZh } from "@/lib/accessCapabilities";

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
  const {
    role,
    canManagePaperAccount,
    liveChannelEnabled,
    canExecuteLive,
    canPlaceRealOrders,
    requiresSecondConfirmation,
    liveRestrictionReason,
    sessionError,
  } = useViewer();
  const roleLabel =
    role === "admin" ? "管理员" : role === "local_owner" ? "本地研究所有者" : "公开访客";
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
            <strong>{accessBannerTitle}</strong> · 共享模拟盘持仓与风控压测可免费浏览；管理员登录也不等于实盘许可，本前端始终不提供真实下单入口。
          </span>
        </div>
        {isPublicVisitor ? (
          <Button variant="primary" size="sm" href="/login?next=/trading" className="shrink-0">
            管理员登录
          </Button>
        ) : (
          <Button variant="secondary" size="sm" href="/settings" className="shrink-0">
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
            {isPublicVisitor ? (
              <Card>
                <CardHeader
                  title="私人影子会话已受保护"
                  description="策略参数、虚拟持仓与逐笔成交仅管理员可见；公开访客仍可浏览系统影子盘总览与匿名正式信号。"
                />
                <div className="border-t border-line p-4">
                  <Button href="/login?next=/trading" variant="secondary" size="sm">
                    管理员登录后查看
                  </Button>
                </div>
              </Card>
            ) : (
              <ShadowTradingPanel refreshSignal={refreshTick} />
            )}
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
                    <Badge tone="neutral">架构说明 · 无真实下单入口</Badge>
                  </span>
                }
                description="真实下单默认关闭且本前端不提供入口；严禁未经历史独立考核、虚拟影子盘观察与人工独立授权的策略直接触碰真实资金。"
              />
              <div
                role="list"
                aria-label="三档资金安全模式"
                className="grid gap-3 border-t border-line p-4 lg:grid-cols-3"
              >
                {(["READ_ONLY_PAPER", "SEMI_AUTO", "LIVE_AUTO"] as const).map((m) => {
                  const meta = TRADING_MODE_META[m];
                  return (
                    <div
                      key={m}
                      role="listitem"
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
                    <ShieldCheck className="h-4 w-4 shrink-0 text-accent" aria-hidden />
                    <span>当前权限与真实执行边界</span>
                    <Badge tone="neutral">无演示委托 · 无真实下单入口</Badge>
                  </span>
                }
                description="角色只说明身份，不证明模拟盘管理、实盘通道或真实下单许可。以下状态来自当前会话与后端能力；未明确返回时按未授权或未知显示。"
              />
              {sessionError ? (
                <div className="border-t border-line p-3">
                  <Notice tone="danger" title="会话与权限未能确认">
                    <span className="text-micro">
                      {sessionError}。权限已按最低级别处理，不能把当前页面视为已授权。
                    </span>
                  </Notice>
                </div>
              ) : null}
              <dl className="grid gap-x-6 gap-y-2 border-t border-line px-4 py-3 text-micro sm:grid-cols-2 lg:grid-cols-3">
                <div className="min-w-0">
                  <dt className="text-muted">当前角色</dt>
                  <dd className="mt-0.5 inline-flex items-center gap-1.5 font-semibold text-ink">
                    <UserRound className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
                    {roleLabel}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-muted">模拟盘管理</dt>
                  <dd className={canManagePaperAccount ? "mt-0.5 font-semibold text-positive" : "mt-0.5 font-semibold text-muted"}>
                    {canManagePaperAccount ? "已明确允许" : "未授权或未确认"}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-muted">实盘通道（后端）</dt>
                  <dd className={liveChannelEnabled ? "mt-0.5 font-semibold text-caution" : "mt-0.5 font-semibold text-muted"}>
                    {liveChannelEnabled ? "后端报告已配置，本前端仍锁定" : "关闭或未确认"}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-muted">后端实盘执行能力</dt>
                  <dd className={canExecuteLive ? "mt-0.5 font-semibold text-caution" : "mt-0.5 font-semibold text-muted"}>
                    {canExecuteLive ? "后端报告满足全部条件" : "未满足或无法核验"}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-muted">真实下单入口</dt>
                  <dd className="mt-0.5 inline-flex items-center gap-1.5 font-semibold text-muted">
                    <Ban className="h-3.5 w-3.5 shrink-0" aria-hidden />
                    {canPlaceRealOrders ? "已提供" : "本前端固定不提供"}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-muted">二次确认</dt>
                  <dd className="mt-0.5 font-semibold text-inkSoft">
                    {requiresSecondConfirmation ? "要求二次确认" : "后端未要求"}
                  </dd>
                </div>
                <div className="min-w-0 sm:col-span-2 lg:col-span-3">
                  <dt className="text-muted">限制原因</dt>
                  <dd className="mt-0.5 break-words text-inkSoft">
                    {canExecuteLive
                      ? "后端能力已明确满足；本前端仍不提供真实下单入口。"
                      : liveRestrictionLabelZh(liveRestrictionReason)}
                  </dd>
                </div>
              </dl>
              <EmptyBlock
                title="本页不展示演示委托或模拟样例"
                description={
                  canManagePaperAccount
                    ? "模拟盘管理权限已明确；真实委托记录需从后端实际接口读取并显示加载、失败或空状态。当前说明页不预填任何订单。"
                     : "当前身份未确认模拟盘管理权限，因此没有可展示的私有委托列表。管理员角色不等于实盘许可，管理员登录本身也不会自动获得真实下单能力。"
                }
                action={
                  <Button
                    href={isPublicVisitor ? "/login?next=/trading" : "/settings"}
                    variant="secondary"
                    size="sm"
                  >
                    {isPublicVisitor ? "登录查看账户与权限" : "查看账户与权限"}
                  </Button>
                }
              />
            </Card>
          </div>
        ) : null}
      </MotionPanel>
    </div>
  );
}
