"use client";

import clsx from "clsx";
import { AlertTriangle, RefreshCw, ShieldCheck, UserRound } from "lucide-react";
import { Button, Pill, formatDateTime } from "@/components/ui";

export type RailServiceTone = "positive" | "caution" | "negative" | "neutral";

export type RailServiceRow = {
  key: string;
  label: string;
  statusText: string;
  tone: RailServiceTone;
  detail?: string;
};

const DOT_CLASS: Record<RailServiceTone, string> = {
  positive: "bg-positive",
  caution: "bg-caution",
  negative: "bg-negative",
  neutral: "bg-lineStrong",
};

const TEXT_CLASS: Record<RailServiceTone, string> = {
  positive: "text-positive",
  caution: "text-caution",
  negative: "text-negative",
  neutral: "text-muted",
};

function ServiceListSkeleton() {
  return (
    <ul className="space-y-2 px-4 py-2" aria-hidden>
      {[0, 1, 2, 3].map((index) => (
        <li key={index} className="flex items-center justify-between gap-3">
          <span className="glacier-skeleton h-3 w-24 rounded-pill" />
          <span className="glacier-skeleton h-3 w-10 rounded-pill" />
        </li>
      ))}
    </ul>
  );
}

/**
 * 右侧状态栏：数据服务状态 / 账户与权限 / 安全提示。
 * 数据全部来自 `/api/settings/health`（subsystems_v2）与会话身份，无任何静态演示值。
 */
export function SettingsStatusRail({
  services,
  servicesState,
  servicesError,
  checkedAt,
  refreshing,
  onRefresh,
  roleLabel,
  roleTone,
  isAdmin,
  accessTierLabel,
  runtimeLabel,
}: {
  services: RailServiceRow[];
  servicesState: "loading" | "ready" | "error";
  servicesError?: string;
  checkedAt?: string | null;
  refreshing: boolean;
  onRefresh: () => void;
  roleLabel: string;
  roleTone: "accent" | "positive" | "neutral" | "caution";
  isAdmin: boolean;
  accessTierLabel: string;
  runtimeLabel: string;
}) {
  const ready = servicesState === "ready" && services.length > 0;
  const badgeTone = !ready
    ? "neutral"
    : services.some((item) => item.tone === "negative")
      ? "negative"
      : services.some((item) => item.tone === "caution")
        ? "caution"
        : services.every((item) => item.tone === "positive")
          ? "positive"
          : "neutral";
  const badgeText = !ready
    ? servicesState === "loading"
      ? "检测中"
      : "状态未知"
    : badgeTone === "negative"
      ? "服务异常"
      : badgeTone === "caution"
        ? "部分降级"
        : badgeTone === "positive"
          ? "全部正常"
        : "部分状态未知";

  return (
    <aside className="min-w-0 space-y-3" aria-label="系统与账户状态">
      {/* 数据服务状态 */}
      <section
        data-design-region="数据服务状态"
        aria-label="数据服务状态"
        className="glass-card min-w-0"
      >
        <div className="flex items-center justify-between gap-2 px-4 pb-1 pt-3.5">
          <h2 className="text-lead font-semibold tracking-tight text-ink">数据服务状态</h2>
          {servicesState === "error" ? (
            <Pill tone="negative">检测失败</Pill>
          ) : (
            <Pill tone={badgeTone}>{badgeText}</Pill>
          )}
        </div>

        {servicesState === "loading" ? <ServiceListSkeleton /> : null}

        {servicesState === "error" ? (
          <div className="px-4 py-3">
            <div className="flex items-start gap-2 rounded-subcard border border-negative/30 bg-negativeSoft/40 px-2.5 py-2 text-micro text-ink">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-negative" aria-hidden />
              <span className="min-w-0">
                无法读取服务状态：{servicesError || "后端未响应"}。此时不能认为数据服务正常。
              </span>
            </div>
          </div>
        ) : null}

        {servicesState === "ready" ? (
          <ul className="px-4 py-1.5">
            {services.map((row) => (
              <li
                key={row.key}
                className="flex items-center justify-between gap-2 py-2 text-label"
                title={row.detail}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    aria-hidden
                    className={clsx("h-2 w-2 shrink-0 rounded-full", DOT_CLASS[row.tone])}
                  />
                  <span className="truncate text-inkSoft">{row.label}</span>
                </span>
                <span className={clsx("shrink-0 font-semibold", TEXT_CLASS[row.tone])}>
                  {row.statusText}
                </span>
              </li>
            ))}
          </ul>
        ) : null}

        <div className="flex items-center justify-between gap-2 border-t border-line/70 px-4 py-2 text-micro text-muted">
          <span className="min-w-0 truncate">
            最近更新：{checkedAt ? formatDateTime(checkedAt) : "—"}
          </span>
          <button
            type="button"
            onClick={onRefresh}
            disabled={refreshing}
            aria-label="重新检测数据服务状态"
            title="重新检测数据服务状态"
            className="pressable flex h-6 w-6 shrink-0 items-center justify-center rounded-pill text-inkSoft hover:bg-accentSoft hover:text-accentStrong disabled:opacity-55"
          >
            <RefreshCw className={clsx("h-3.5 w-3.5", refreshing && "qp-spinner")} aria-hidden />
          </button>
        </div>
      </section>

      {/* 账户与权限 */}
      <section
        data-design-region="账户与权限"
        aria-label="账户与权限"
        className="glass-card min-w-0"
        {...(isAdmin ? {} : { "data-testid": "page-admin-login-banner" })}
      >
        <div className="px-4 pb-1 pt-3.5">
          <h2 className="text-lead font-semibold tracking-tight text-ink">账户与权限</h2>
        </div>
        <div className="px-4 py-1">
          <div className="flex items-center justify-between gap-2 border-b border-line/60 py-2 text-label">
            <span className="flex min-w-0 items-center gap-2 text-inkSoft">
              <UserRound className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
              当前角色
            </span>
            <Pill tone={roleTone}>{roleLabel}</Pill>
          </div>
          <div className="flex items-center justify-between gap-2 py-2 text-label">
            <span className="flex min-w-0 items-center gap-2 text-inkSoft">
              <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
              管理员登录
            </span>
            {isAdmin ? (
              <Pill tone="positive">登录已授权</Pill>
            ) : (
              <Button size="sm" variant="secondary" href="/login?next=%2Fsettings">
                立即登录
              </Button>
            )}
          </div>
        </div>
        <p className="px-4 pb-2.5 text-nano text-muted">
          访问级别 <span className="num text-inkSoft">{accessTierLabel}</span> · 运行模式{" "}
          <span className="text-inkSoft">{runtimeLabel}</span>
        </p>
      </section>

      {/* 安全提示 */}
      <section className="glass-card min-w-0" aria-label="安全提示">
        <div className="flex items-center gap-1.5 px-4 pb-1 pt-3.5">
          <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
          <h2 className="text-lead font-semibold tracking-tight text-ink">安全提示</h2>
        </div>
        <ul className="space-y-1.5 px-4 py-2 text-micro leading-relaxed text-inkSoft">
          {[
            "管理员仅用于系统配置与权限管理，日常看盘无需登录。",
            "管理员角色不等于实盘许可；真实下单入口在当前前端固定不提供。",
            "请在可信的设备与网络环境下登录管理员账号。",
            "访客浏览仅支持查看公开数据与个人外观偏好。",
            "如发现异常访问，请及时联系管理员并检查密钥配置。",
          ].map((text) => (
            <li key={text} className="flex gap-2">
              <span aria-hidden className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-lineStrong" />
              <span className="min-w-0">{text}</span>
            </li>
          ))}
        </ul>
      </section>
    </aside>
  );
}
