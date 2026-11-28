import type { Metadata } from "next";
import Link from "next/link";
import { Card, CardHeader, PageHead } from "@/components/ui";

export const metadata: Metadata = {
  title: "使用条款与免责声明",
  description: "QuantPilot AI 数据来源时效、量化回测局限、模拟盘边界与非投资建议声明。",
};

export default function TermsPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-4 py-2">
      <PageHead
        title="使用条款与风险免责声明"
        subtitle="明确数据源时效分级、历史回测与概率模型的客观局限、模拟执行边界及合规提示。"
      />

      <Card className="space-y-3 p-5 text-body leading-relaxed text-inkSoft">
        <CardHeader
          className="px-0 pt-0"
          title="1. 非投资建议与资质声明"
          description="本工作台为量化研究、策略验证与风险管理工具，不构成证券或数字资产投资顾问服务"
        />
        <p>
          QuantPilot AI 提供的市场概览、多因子评分、证据链研报、缠论结构识别、校准概率区间、历史回测、零资金影子盘及三级信号（L1/L2/L3）均仅用于投研辅助与方法论验证，不构成任何买入、卖出或持有证券、基金、衍生品或加密资产的要约、招揽或投资建议。本说明文档的存在不代表本软件已取得任何司法辖区的持牌金融服务资质。
        </p>

        <CardHeader
          className="px-0 pt-2"
          title="2. 行情时效、数据缺失与跨市场差异"
          description="严格区分实时、延迟、收盘与缓存快照，绝不把缺失数据伪装为零"
        />
        <p>
          跨市场行情与财务指标聚合自公开上游数据源，受各交易所休市日历、提前收盘、午休制度及网络延迟影响，不同标的可能处于「实时」「延迟」「收盘」或「缓存」状态。当上游字段缺失或接口异常时，系统会显式标注「暂无/不可用/不适用」，请勿在关键数据过期或未确认时做出真实资金决策。
        </p>

        <CardHeader
          className="px-0 pt-2"
          title="3. 历史回测、模型预测与策略晋级边界"
          description="过往回测与样本外表现不代表未来实际收益"
        />
        <p>
          即便策略经过样本外检验（OOS）、走步验证（WFO）、手续费与滑点压力测试、过拟合概率检验（DSR/PBO）及实时影子盘跟踪，真实市场仍可能发生流动性枯竭、跳空滑点、交易制度调整或结构性失效。未通过既定验证门槛或未获得独立人工授权的策略，系统禁止进入真实资金自动执行；使用者须自行承担一切独立投资决策的盈亏风险。
        </p>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-micro text-muted">
          <span>继续使用本工作台即表示您已知悉并理解上述数据边界与市场风险。</span>
          <div className="flex items-center gap-3">
            <Link href="/privacy" className="font-medium text-accentStrong hover:underline">
              查看隐私说明 →
            </Link>
            <Link href="/" className="font-medium text-accentStrong hover:underline">
              返回投资工作台
            </Link>
          </div>
        </div>
      </Card>
    </div>
  );
}
