import type { Metadata } from "next";
import Link from "next/link";
import { Card, CardHeader, PageHead } from "@/components/ui";

export const metadata: Metadata = {
  title: "隐私说明",
  description: "QuantPilot AI 数据采集范围、本地存储偏好、私有账户隔离与安全保护说明。",
};

export default function PrivacyPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-4 py-2">
      <PageHead
        title="隐私说明"
        subtitle="说明 QuantPilot AI 对公开访客与已授权账户的数据处理范围、浏览器本地存储与私有信息隔离原则。"
      />

      <Card className="space-y-3 p-5 text-body leading-relaxed text-inkSoft">
        <CardHeader
          className="px-0 pt-0"
          title="1. 公开访客模式的数据最小化原则"
          description="不强制注册即可使用公共投研与单股深度回测能力"
        />
        <p>
          未登录访客浏览行情概览、个股详情、证据链研报、选股雷达与单股深度回测时，系统仅在您的浏览器本地存储（
          <code>localStorage</code>）保存明暗主题、高清晰模式、金额脱敏开关、默认本位币、最近查看的有效标的代码以及个人筛选条件预设。上述偏好不会上传为跨站追踪画像。
        </p>

        <CardHeader
          className="px-0 pt-2"
          title="2. 授权账户、私有组合与密钥隔离"
          description="服务端严格校验角色权限，绝不向公开页面或搜索引擎暴露私有资产"
        />
        <p>
          私有持仓、模拟/实盘委托记录、每日投研日报收件地址、通知通道及券商 API 凭证仅对经过身份认证的管理员账户开放；相关路由已标记禁止搜索引擎索引（
          <code>noindex, nofollow</code>）。大模型密钥、邮件通道密钥与券商凭证在服务端加密或环境变量隔离存储，接口返回均经过脱敏处理，不会出现在前端源码、公开健康探针或导出报告中。
        </p>

        <CardHeader
          className="px-0 pt-2"
          title="3. 金额脱敏与研报导出保护"
          description="开启金额隐私模式后，复制与打印均自动隐藏私有金额"
        />
        <p>
          开启顶部工具栏「金额隐私脱敏」（快捷键 <code>⌘+Shift+H</code>）后，私有账户净值、持仓市值与盈亏金额会统一替换为脱敏符号，研报复制 Markdown 与打印 PDF 亦遵循同一脱敏规则，防止外部分享时意外泄露个人资产规模。
        </p>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-micro text-muted">
          <span>如有数据安全或访问问题，可通过项目维护仓库 Issue 或系统配置页核查连接状态。</span>
          <div className="flex items-center gap-3">
            <Link href="/terms" className="font-medium text-accentStrong hover:underline">
              查看使用条款与免责声明 →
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
