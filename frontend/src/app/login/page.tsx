"use client";

import { Suspense, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, ArrowRight, CheckCircle2, LogOut, ShieldCheck } from "lucide-react";
import { authClient } from "@/lib/auth-client";
import { Badge, Button, Card, CardHeader, Input, PageHead } from "@/components/ui";

function sanitizeReturnPath(raw: string | null): string {
  if (!raw) return "/";
  const trimmed = raw.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.startsWith("/login")) {
    return "/";
  }
  return trimmed;
}

function LoginFormInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nextPath = useMemo(() => sanitizeReturnPath(searchParams.get("next")), [searchParams]);
  const { data: session, isPending, refetch } = authClient.useSession();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const user = session?.user as
    | { id?: string; name?: string; email?: string; role?: string }
    | undefined;
  const isAdmin = user?.role === "admin";

  const notifyAuthChanged = () => {
    if (typeof window !== "undefined") {
      window.dispatchEvent(new Event("qp:auth-changed"));
    }
  };

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const res = await authClient.signIn.email({
        email: email.trim(),
        password,
      });
      if (res.error) {
        const status = (res.error as { status?: number }).status;
        if (status === 503) {
          setErrorMsg("当前环境未启用云端账号数据库，你仍可以公开只读模式使用行情、研报、选股与回测。");
        } else {
          setErrorMsg(res.error.message || "登录失败，请检查管理员邮箱与密码。");
        }
        return;
      }
      await refetch();
      notifyAuthChanged();
      setInfoMsg("登录成功，正在返回原工作台页面…");
      router.refresh();
      router.push(nextPath);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "无法连接认证接口，请确认数据库与服务状态。",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleSignOut = async () => {
    setSubmitting(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      await authClient.signOut();
      await refetch();
      notifyAuthChanged();
      setInfoMsg("已退出登录，当前切换为公开只读研究模式。");
      router.refresh();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-4 py-6">
      <PageHead
        stage="系统 · 管理员身份认证"
        title="管理员登录 · QuantPilot AI"
        subtitle="本系统为单团队/个人托管工作台，不开放公开自助注册；访客无需账号即可直接使用全部公开研究能力。"
      />

      {/* Two-Column Visitor vs Admin Permission Comparison Table */}
      <Card>
        <div className="grid gap-3 p-4 sm:grid-cols-2">
          <div className="rounded-subcard border border-line bg-panelAlt/50 p-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-label font-semibold text-ink">无需登录直接用（公开研究）</span>
              <Badge tone="positive">全部开放</Badge>
            </div>
            <ul className="mt-2 space-y-1.5 text-micro text-inkSoft">
              <li>• 多市场看盘、自选清单与宏观风险速览</li>
              <li>• 选股雷达、K 线趋势与历史防泄密回放</li>
              <li>• 个股多维量化体检与 AI 证据链研报</li>
              <li>• 单股深度回测、模拟交易总览与站内早晚报</li>
            </ul>
          </div>
          <div className="rounded-subcard border border-accent/30 bg-accentSoft/30 p-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-label font-semibold text-ink">管理员专属（托管操作）</span>
              <Badge tone="accent">需登录</Badge>
            </div>
            <ul className="mt-2 space-y-1.5 text-micro text-inkSoft">
              <li>• 邮件外发服务配置、收件邮箱与测试发送</li>
              <li>• 共享模拟盘策略部署、自动淘汰与手动推演</li>
              <li>• 后台定时任务、云端同步与趋势判断复盘本</li>
              <li>• 券商连接、风控闸门与实盘安全锁管理</li>
            </ul>
          </div>
        </div>
      </Card>

      <Card>
        <CardHeader
          icon={<ShieldCheck className="h-4 w-4 text-accent" aria-hidden />}
          title="管理员邮箱登录"
          description={
            <>
              仅限工作台维护者或授权管理员登录。
              {nextPath !== "/" ? (
                <span className="num ml-1 text-inkSoft">登录成功后将自动返回：{nextPath}</span>
              ) : null}
            </>
          }
          aside={
            user ? (
              <Badge tone={isAdmin ? "positive" : "accent"}>
                {isAdmin ? "管理员已授权" : "只读账户"}
              </Badge>
            ) : (
              <Badge tone="neutral">访客浏览模式</Badge>
            )
          }
        />

        <div className="space-y-4 border-t border-line p-4">
          {isPending ? (
            <div className="rounded-control border border-line bg-panelAlt px-3 py-4 text-label text-muted">
              正在检查当前会话状态…
            </div>
          ) : user ? (
            <div className="space-y-4">
              <div className="rounded-control border border-positive/35 bg-positiveSoft/60 p-3.5 text-label">
                <div className="font-semibold text-ink">{user.name || "已认证管理员"}</div>
                <div className="num text-micro text-inkSoft">{user.email}</div>
                <div className="mt-2 text-micro text-muted">
                  {isAdmin
                    ? "当前具备管理员权限，变更操作将自动写入审计日志；可管理邮件外发、共享模拟盘与风控闸门。"
                    : "当前账户具备公开投研查看权限。"}
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <Button variant="primary" href={nextPath}>
                  {nextPath !== "/" ? "返回原页面继续操作" : "进入投资工作台"}
                  <ArrowRight className="h-4 w-4" aria-hidden />
                </Button>
                <Button variant="secondary" href="/predictions?view=report">
                  前往投研分析
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  onClick={handleSignOut}
                  disabled={submitting}
                  icon={<LogOut className="h-4 w-4" aria-hidden />}
                >
                  退出登录
                </Button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleSignIn} className="space-y-3">
              <div>
                <label
                  htmlFor="signin-email"
                  className="mb-1 block text-micro font-medium text-inkSoft"
                >
                  管理员邮箱
                </label>
                <Input
                  id="signin-email"
                  type="email"
                  required
                  autoComplete="email"
                  placeholder="admin@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </div>
              <div>
                <label
                  htmlFor="signin-password"
                  className="mb-1 block text-micro font-medium text-inkSoft"
                >
                  密码
                </label>
                <Input
                  id="signin-password"
                  type="password"
                  required
                  minLength={8}
                  autoComplete="current-password"
                  placeholder="请输入密码（至少 8 位）"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>
              <Button type="submit" variant="primary" className="w-full" loading={submitting}>
                {submitting ? "正在验证身份…" : "登录并同步权限"}
              </Button>
            </form>
          )}

          {errorMsg ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-control border border-negative/30 bg-negativeSoft p-3 text-micro text-inkSoft"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-negative" aria-hidden />
              <span>{errorMsg}</span>
            </div>
          ) : null}

          {infoMsg ? (
            <div
              role="status"
              className="flex items-start gap-2 rounded-control border border-positive/30 bg-positiveSoft p-3 text-micro text-inkSoft"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-positive" aria-hidden />
              <span>{infoMsg}</span>
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panelAlt/40 px-4 py-3 text-micro text-muted">
          <span>不登录亦可完整使用公开研究、选股雷达与单股深度回测</span>
          <Link href={nextPath} className="font-medium text-accentStrong hover:underline">
            以公开只读模式返回 →
          </Link>
        </div>
      </Card>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-2xl space-y-4">
          <PageHead
            stage="系统 · 权限管理"
            title="管理员登录 · QuantPilot AI"
            subtitle="访客无需登录即可访问公开看盘、选股、K 线、AI 研报与历史回测；实际可见范围以后端授权与数据可用状态为准。登录仅用于管理员配置与私有账户管理。"
          />
          <div className="py-4 text-label text-muted">正在加载登录表单…</div>
        </div>
      }
    >
      <LoginFormInner />
    </Suspense>
  );
}
