"use client";

import { Suspense, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, ArrowRight, CheckCircle2, LogOut, ShieldCheck } from "lucide-react";
import { authClient } from "@/lib/auth-client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";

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
    <div className="mx-auto max-w-xl py-6">
      <div className="mb-4">
        <h1 className="text-h1 font-semibold tracking-tight text-ink">账户与访问控制</h1>
        <p className="mt-1 text-label text-muted">
          公开访客可直接使用跨市场行情、免费证据链研报、选股雷达与单标回测；私有组合、日报投递历史、即时通知管理及受控交易执行需管理员认证。
        </p>
      </div>

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
              登录 QuantPilot AI
            </CardTitle>
            {user ? (
              <Badge variant={isAdmin ? "accent" : "positive"}>
                {isAdmin ? "管理员已授权" : "只读账户"}
              </Badge>
            ) : (
              <Badge variant="secondary">公开只读</Badge>
            )}
          </div>
          <CardDescription>
            管理员账户由项目维护者统一开通（不开放公开自助注册）。
            {nextPath !== "/" ? (
              <span className="num ml-1 text-inkSoft">登录成功后将返回：{nextPath}</span>
            ) : null}
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {isPending ? (
            <div className="rounded-control border border-line bg-panelAlt px-3 py-4 text-label text-muted">
              正在检查当前会话状态…
            </div>
          ) : user ? (
            <div className="space-y-4">
              <div className="rounded-control border border-accent/30 bg-accentSoft/70 p-3.5 text-label">
                <div className="font-medium text-ink">{user.name || "已认证用户"}</div>
                <div className="num text-micro text-inkSoft">{user.email}</div>
                <div className="mt-2 text-micro text-muted">
                  {isAdmin
                    ? "当前具备管理员权限，可查看每日投研日报投递记录、L1/L2 实时提醒、模拟盘与分策略授权配置。"
                    : "当前账户具备公开投研查看权限。"}
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <Button asChild variant="default">
                  <Link href={nextPath}>
                    {nextPath !== "/" ? "返回原页面继续操作" : "进入投资工作台"}
                    <ArrowRight className="h-4 w-4" aria-hidden />
                  </Link>
                </Button>
                <Button asChild variant="secondary">
                  <Link href="/research">前往 AI 研报</Link>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  onClick={handleSignOut}
                  disabled={submitting}
                >
                  <LogOut className="h-4 w-4" aria-hidden />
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
              <Button type="submit" className="w-full" disabled={submitting}>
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
        </CardContent>

        <CardFooter className="justify-between text-micro text-muted">
          <span>不登录亦可完整使用公开研究、选股雷达与单标回测</span>
          <Link href={nextPath} className="font-medium text-accentStrong hover:underline">
            以公开只读模式返回 →
          </Link>
        </CardFooter>
      </Card>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-xl py-6 text-label text-muted">正在加载访问控制页面…</div>
      }
    >
      <LoginFormInner />
    </Suspense>
  );
}
