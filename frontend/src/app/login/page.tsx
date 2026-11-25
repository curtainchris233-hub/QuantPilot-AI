"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, ArrowRight, CheckCircle2, Lock, LogOut, ShieldCheck, UserPlus } from "lucide-react";
import { authClient } from "@/lib/auth-client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export default function LoginPage() {
  const router = useRouter();
  const { data: session, isPending, refetch } = authClient.useSession();

  const [tab, setTab] = useState<"signin" | "signup">("signin");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const user = session?.user as { id?: string; name?: string; email?: string; role?: string } | undefined;
  const isAdmin = user?.role === "admin";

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
          setErrorMsg("当前环境未配置 DATABASE_URL，Better Auth 认证服务未启用；你仍可在公开只读模式下浏览行情与回测。");
        } else {
          setErrorMsg(res.error.message || "登录失败，请检查邮箱与密码。");
        }
        return;
      }
      await refetch();
      setInfoMsg("登录成功，正在同步权限状态。");
      router.refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "无法连接认证接口，请确认数据库与服务状态。");
    } finally {
      setSubmitting(false);
    }
  };

  const handleSignUp = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const res = await authClient.signUp.email({
        name: name.trim() || email.split("@")[0] || "QuantPilot User",
        email: email.trim(),
        password,
      });
      if (res.error) {
        const status = (res.error as { status?: number }).status;
        if (status === 503) {
          setErrorMsg("当前环境未配置 DATABASE_URL，无法注册账号；请先配置 Supabase PostgreSQL 连接串。");
        } else {
          setErrorMsg(res.error.message || "注册失败，请检查输入信息。");
        }
        return;
      }
      await refetch();
      setInfoMsg("注册并登录成功。若邮箱匹配环境变量 ADMIN_EMAIL，将自动授予管理员权限。");
      router.refresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "无法连接认证接口。");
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
      setInfoMsg("已退出登录，当前切换为公开只读模式。");
      router.refresh();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-xl py-6">
      <div className="mb-4 flex items-center justify-between gap-2">
        <div>
          <h1 className="text-h1 font-semibold tracking-tight text-ink">账户与访问控制</h1>
          <p className="text-label text-muted">
            公开访客可只读查看行情、筛选与回测；模拟盘写操作、私有持仓与 Mastra AI 投研需管理员认证。
          </p>
        </div>
      </div>

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
              QuantPilot Better Auth 会话
            </CardTitle>
            {user ? (
              <Badge variant={isAdmin ? "accent" : "positive"}>
                {isAdmin ? "ADMIN 管理员" : "USER 只读用户"}
              </Badge>
            ) : (
              <Badge variant="secondary">公开只读</Badge>
            )}
          </div>
          <CardDescription>
            基于 Supabase PostgreSQL + Drizzle ORM + Better Auth 会话签名。
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {isPending ? (
            <div className="rounded-control border border-line bg-canvas px-3 py-4 text-label text-muted">
              正在检查当前会话状态…
            </div>
          ) : user ? (
            <div className="space-y-4">
              <div className="rounded-control border border-blue-200 bg-accentSoft/70 p-3.5 text-label">
                <div className="font-medium text-ink">{user.name || "已认证用户"}</div>
                <div className="num text-micro text-inkSoft">{user.email}</div>
                <div className="mt-2 text-micro text-muted">
                  {isAdmin
                    ? "当前具备管理员权限，可触发 Mastra 多视角 AI 投研、确认模拟盘订单及修改系统配置。"
                    : "当前为普通用户只读权限；若需管理员权限，请确认邮箱已列入后端 ADMIN_EMAIL 配置。"}
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <Button asChild variant="default">
                  <Link href="/research">
                    进入 AI 投研工作台
                    <ArrowRight className="h-4 w-4" aria-hidden />
                  </Link>
                </Button>
                <Button asChild variant="secondary">
                  <Link href="/">返回今日工作台</Link>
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
            <Tabs value={tab} onValueChange={(v) => setTab(v as "signin" | "signup")}>
              <TabsList className="grid w-full grid-cols-2">
                <TabsTrigger value="signin">
                  <Lock className="mr-1.5 h-3.5 w-3.5" aria-hidden />
                  管理员 / 用户登录
                </TabsTrigger>
                <TabsTrigger value="signup">
                  <UserPlus className="mr-1.5 h-3.5 w-3.5" aria-hidden />
                  注册新账号
                </TabsTrigger>
              </TabsList>

              <TabsContent value="signin">
                <form onSubmit={handleSignIn} className="space-y-3">
                  <div>
                    <label htmlFor="signin-email" className="mb-1 block text-micro font-medium text-inkSoft">
                      邮箱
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
                    <label htmlFor="signin-password" className="mb-1 block text-micro font-medium text-inkSoft">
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
                    {submitting ? "登录中…" : "登录账户"}
                  </Button>
                </form>
              </TabsContent>

              <TabsContent value="signup">
                <form onSubmit={handleSignUp} className="space-y-3">
                  <div>
                    <label htmlFor="signup-name" className="mb-1 block text-micro font-medium text-inkSoft">
                      显示名称
                    </label>
                    <Input
                      id="signup-name"
                      type="text"
                      placeholder="Portfolio Owner"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </div>
                  <div>
                    <label htmlFor="signup-email" className="mb-1 block text-micro font-medium text-inkSoft">
                      邮箱
                    </label>
                    <Input
                      id="signup-email"
                      type="email"
                      required
                      autoComplete="email"
                      placeholder="admin@example.com"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                    />
                  </div>
                  <div>
                    <label htmlFor="signup-password" className="mb-1 block text-micro font-medium text-inkSoft">
                      密码
                    </label>
                    <Input
                      id="signup-password"
                      type="password"
                      required
                      minLength={8}
                      autoComplete="new-password"
                      placeholder="设置密码（至少 8 位）"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                    />
                  </div>
                  <Button type="submit" className="w-full" disabled={submitting}>
                    {submitting ? "创建中…" : "创建账户并登录"}
                  </Button>
                </form>
              </TabsContent>
            </Tabs>
          )}

          {errorMsg ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-control border border-red-200 bg-negativeSoft p-3 text-micro text-inkSoft"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-negative" aria-hidden />
              <span>{errorMsg}</span>
            </div>
          ) : null}

          {infoMsg ? (
            <div
              role="status"
              className="flex items-start gap-2 rounded-control border border-emerald-200 bg-positiveSoft p-3 text-micro text-inkSoft"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-positive" aria-hidden />
              <span>{infoMsg}</span>
            </div>
          ) : null}
        </CardContent>

        <CardFooter className="justify-between text-micro text-muted">
          <span>不登录亦可公开浏览市场概览、选股器与回测</span>
          <Link href="/" className="font-medium text-accent hover:underline">
            以公开只读模式继续
          </Link>
        </CardFooter>
      </Card>
    </div>
  );
}
