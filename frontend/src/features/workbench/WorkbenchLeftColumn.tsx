"use client";

import Link from "next/link";
import { Lock } from "lucide-react";
import { DynamicPortfolioPerformanceCard as PortfolioPerformanceCard } from "@/components/charts/dynamicCharts";
import { Button, Card, CardHeader, LoadingBlock, Pill } from "@/components/ui";
import { rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import type { WorkbenchState } from "./useWorkbenchState";

export function WorkbenchLeftColumn({
  wb,
  embedded = false,
}: {
  wb: WorkbenchState;
  embedded?: boolean;
}) {
  const {
    viewerReady,
    isVisitor,
    portfolio,
    journal,
    baseCurrency,
    handleBaseCurrencyChange,
    loadPortfolio,
  } = wb;

  return (
    <div className={embedded ? "min-w-0" : "xl:col-span-5"}>
      {!viewerReady ? (
        <Card>
          <LoadingBlock label="正在核对工作台访问模式…" rows={3} />
        </Card>
      ) : isVisitor ? (
        <Card className="overflow-hidden">
          <CardHeader
            title={
              <span className="flex flex-wrap items-center gap-2">
                <span>公开研究与跨市场验证中心</span>
                <Pill tone="accent">公开只读模式</Pill>
              </span>
            }
            description="无需登录即可完整体验跨市场行情、三分钟证据链研报、主题选股雷达与真实规则历史回测。"
            aside={
              <Button size="sm" variant="primary" href="/login?next=%2F">
                <Lock className="h-3.5 w-3.5" aria-hidden />
                管理员登录
              </Button>
            }
          />
          <div className="space-y-3 border-t border-line px-4 py-3.5">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {[
                { sym: "NVDA", tag: "美股 AI 算力", href: "/predictions?view=report&symbol=NVDA" },
                { sym: "0700.HK", tag: "港股科技龙头", href: "/predictions?view=report&symbol=0700.HK" },
                { sym: "600519.SH", tag: "A 股核心消费", href: "/predictions?view=report&symbol=600519.SH" },
                { sym: "BTC-USDT", tag: "加密现货 7×24h", href: "/predictions?view=report&symbol=BTC-USDT" },
              ].map((item) => (
                <Link
                  key={item.sym}
                  href={item.href}
                  onClick={() => rememberSymbol(item.sym)}
                  className="glass-subcard pressable-tile flex flex-col justify-between p-2.5 hover:border-accent/40"
                >
                  <span className="num text-label font-bold text-ink">{item.sym}</span>
                  <span className="mt-0.5 text-nano text-muted">{item.tag}</span>
                </Link>
              ))}
            </div>

            <div className="grid gap-2 sm:grid-cols-2">
              <div className="rounded-subcard border border-line bg-panelAlt/70 p-3 text-micro">
                <div className="font-semibold text-ink">已向访客开放的真实能力</div>
                <p className="mt-1 leading-relaxed text-muted">
                  跨市场选股雷达、22 项财报快照、走势结构与次日开盘统计、5 年校准概率及单股/组合历史回测。
                </p>
              </div>
              <div className="rounded-subcard border border-line bg-panelAlt/70 p-3 text-micro">
                <div className="font-semibold text-ink">需管理员授权的私有能力</div>
                <p className="mt-1 leading-relaxed text-muted">
                  个人模拟/实盘持仓净值、持仓风控预警与待复核交易计划、每日邮件投递、分策略实盘授权与自动交易管理。
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2 text-nano text-muted">
              <span>支持多币种净值归因（CNY / USD / HKD）与链上现货 6 维前置风控预检</span>
              <Link href="/trading" className="font-semibold text-accentStrong hover:underline">
                预览组合相关性与链上风控 →
              </Link>
            </div>
          </div>
        </Card>
      ) : (
        <PortfolioPerformanceCard
          portfolioState={portfolio}
          journal={journal}
          onRetry={() => void loadPortfolio()}
          baseCurrency={baseCurrency}
          onBaseCurrencyChange={handleBaseCurrencyChange}
        />
      )}
    </div>
  );
}
