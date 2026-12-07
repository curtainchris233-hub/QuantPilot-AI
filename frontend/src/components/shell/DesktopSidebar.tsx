"use client";

import { type RefObject } from "react";
import Link from "next/link";
import clsx from "clsx";
import { KeyRound, LogOut, PanelLeftClose, PanelLeftOpen, ShieldCheck } from "lucide-react";
import { SETTINGS_NAV_ITEM, WORKSPACE_NAV_ITEMS, isNavItemActive } from "@/lib/navigation";
import { NAV_ICON_MAP } from "@/components/shell/navIcons";
import { HealthPopover, type ShellSubsystemRow } from "@/components/shell/HealthPopover";

function maskEmailShort(email?: string | null): string {
  const s = (email || "").trim();
  const at = s.indexOf("@");
  if (at <= 1) return s || "管理员";
  return `${s.slice(0, 2)}***${s.slice(at)}`;
}

/**
 * Flat eight-item desktop navigation (approved design contract §1).
 * Width 168px, 64px when collapsed; the brand lockup lives in the sticky top bar.
 */
export function DesktopSidebar({
  collapsed,
  onToggleCollapse,
  pathname,
  trendUnread,
  pendingOrders,
  isVisitor,
  isAdmin,
  userEmail,
  loginHref,
  onSignOut,
  healthCardRef,
  healthStatus,
  healthStatusLabelZh,
  healthImpactNoteZh,
  lastHealthCheckedAt,
  probeLatencyMs,
  healthPopoverOpen,
  probingHealth,
  subsystemRows,
  onToggleHealthPopover,
  onCloseHealthPopover,
  onManualHealthProbe,
}: {
  collapsed: boolean;
  onToggleCollapse?: () => void;
  pathname: string;
  trendUnread: number;
  pendingOrders: number;
  isVisitor: boolean;
  isAdmin: boolean;
  userEmail?: string | null;
  loginHref: string;
  onSignOut?: () => void;
  healthCardRef: RefObject<HTMLDivElement | null>;
  healthStatus: string;
  healthStatusLabelZh: string;
  healthImpactNoteZh: string;
  lastHealthCheckedAt: string | null;
  probeLatencyMs?: number | null;
  healthPopoverOpen: boolean;
  probingHealth: boolean;
  subsystemRows: ShellSubsystemRow[];
  onToggleHealthPopover: () => void;
  onCloseHealthPopover: () => void;
  onManualHealthProbe: () => void;
}) {
  return (
    <aside
      aria-label="侧边栏"
      data-design-shell="sidebar"
      data-collapsed={collapsed ? "true" : "false"}
      className={clsx(
        "qp-sidebar fixed bottom-0 left-0 top-[60px] z-40 hidden flex-col transition-[width] duration-gentle ease-in-out-apple md:flex",
        collapsed ? "w-[64px]" : "w-[168px]",
      )}
    >
      {/* Primary Navigation — 5 daily items on top, 系统设置 pinned above footer divider (01–07 mockups) */}
      <nav aria-label="主导航" className="flex min-h-0 w-full flex-1 flex-col justify-between overflow-y-auto px-2 py-3">
        <ul className="flex flex-col gap-1">
          {WORKSPACE_NAV_ITEMS.map((item) => {
            const active = isNavItemActive(pathname, item);
            const Icon = NAV_ICON_MAP[item.iconKey];
            const badge =
              item.href === "/signals" ? trendUnread : item.href === "/trading" ? pendingOrders : 0;
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  title={`${item.label} · ${item.desc}`}
                  className={clsx(
                    "pressable relative flex w-full rounded-subcard",
                    collapsed ? "flex-col items-center gap-1 px-1 py-2" : "items-center gap-2.5 px-2.5 py-[9px]",
                    active
                      ? "bg-[#DDE9FE] font-semibold text-[#0F4CD6] dark:bg-accent/20 dark:text-accent"
                      : "text-inkSoft hover:bg-panelAlt hover:text-ink",
                  )}
                >
                  <Icon
                    className={clsx(
                      "shrink-0",
                      collapsed ? "h-[18px] w-[18px]" : "h-[17px] w-[17px]",
                      active ? "text-[#0F4CD6] dark:text-accent" : "text-muted",
                    )}
                    aria-hidden
                  />
                  {collapsed ? (
                    <span className="whitespace-nowrap text-nano font-medium leading-none tracking-tight">
                      {item.shortLabel}
                    </span>
                  ) : (
                    <>
                      <span className="min-w-0 flex-1 truncate text-[13.5px] leading-tight">
                        {item.label}
                      </span>
                      {badge > 0 ? (
                        <span
                          className={clsx(
                            "num rounded-full px-1.5 py-0.5 text-nano font-semibold leading-none",
                            active ? "bg-[#1664FF] text-white" : "bg-negative text-onSolid",
                          )}
                        >
                          {badge}
                        </span>
                      ) : null}
                    </>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>

        <ul className="mt-3 border-t border-line/70 pt-2">
          {(() => {
            const item = SETTINGS_NAV_ITEM;
            const active = isNavItemActive(pathname, item);
            const Icon = NAV_ICON_MAP[item.iconKey];
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  title={`${item.label} · ${item.desc}`}
                  className={clsx(
                    "pressable relative flex w-full rounded-subcard",
                    collapsed ? "flex-col items-center gap-1 px-1 py-2" : "items-center gap-2.5 px-2.5 py-[9px]",
                    active
                      ? "bg-[#DDE9FE] font-semibold text-[#0F4CD6] dark:bg-accent/20 dark:text-accent"
                      : "text-inkSoft hover:bg-panelAlt hover:text-ink",
                  )}
                >
                  <Icon
                    className={clsx(
                      "shrink-0",
                      collapsed ? "h-[18px] w-[18px]" : "h-[17px] w-[17px]",
                      active ? "text-[#0F4CD6] dark:text-accent" : "text-muted",
                    )}
                    aria-hidden
                  />
                  {collapsed ? (
                    <span className="whitespace-nowrap text-nano font-medium leading-none tracking-tight">
                      {item.shortLabel}
                    </span>
                  ) : (
                    <span className="min-w-0 flex-1 truncate text-[13.5px] leading-tight">
                      {item.label}
                    </span>
                  )}
                </Link>
              </li>
            );
          })()}
        </ul>
      </nav>

      {/* Bottom utility dock: admin identity + system status + collapse */}
      <div
        ref={healthCardRef}
        className={clsx(
          "w-full shrink-0 border-t border-line",
          collapsed ? "flex flex-col items-center gap-2 px-1.5 py-2.5" : "space-y-2 px-2.5 py-2.5",
        )}
      >
        {isVisitor ? (
          <Link
            href={loginHref}
            data-testid="sidebar-admin-login"
            title="管理员登录：查看私有持仓、邮件推送与风控权限（公开研究无需登录）"
            className={clsx(
              "pressable flex items-center justify-center gap-1.5 rounded-subcard bg-accent text-onAccent shadow-[0_4px_12px_rgba(49,92,245,0.22)] hover:bg-accentStrong",
              collapsed ? "h-9 w-9" : "w-full px-2 py-2",
            )}
          >
            <KeyRound className="h-3.5 w-3.5 shrink-0" aria-hidden />
            {collapsed ? null : <span className="text-micro font-semibold">管理员登录</span>}
          </Link>
        ) : (
          <Link
            href="/login"
            data-testid="sidebar-admin-card"
            title={
              isAdmin
                ? `管理员已登录${userEmail ? `（${maskEmailShort(userEmail)}）` : ""}。管理员角色不等于实盘许可。`
                : "本地研究模式"
            }
            className={clsx(
              "pressable flex items-center justify-center gap-1.5 rounded-subcard border border-positive/35 bg-positiveSoft text-positive",
              collapsed ? "h-9 w-9" : "w-full px-2 py-2",
            )}
          >
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden />
            {collapsed ? null : (
              <span className="truncate text-micro font-semibold">
                {isAdmin ? "管理员已登录" : "本地研究模式"}
              </span>
            )}
          </Link>
        )}

        <button
          type="button"
          onClick={onToggleHealthPopover}
          aria-expanded={healthPopoverOpen}
          aria-label={collapsed ? `系统状态：${healthStatusLabelZh}` : undefined}
          title="查看各子系统运行状态与最近检查时间"
          className={clsx(
            "pressable flex items-center rounded-subcard border border-line bg-panelSolid text-left",
            collapsed ? "h-9 w-9 justify-center" : "w-full gap-1.5 px-2 py-1.5",
          )}
        >
          <span
            className={clsx(
              "h-2 w-2 shrink-0 rounded-full",
              healthStatus === "ok"
                ? "bg-positive"
                : healthStatus === "degraded" || healthStatus === "stale"
                  ? "bg-caution"
                  : healthStatus === "restricted"
                    ? "bg-accent"
                    : healthStatus === "offline"
                      ? "bg-negative"
                      : healthStatus === "checking"
                        ? "animate-pulse bg-mutedSoft"
                        : "bg-lineStrong",
            )}
            aria-hidden
          />
          {collapsed ? null : (
            <div className="min-w-0 flex-1">
              <div className="truncate text-nano font-medium text-ink">{healthStatusLabelZh}</div>
              <div className="truncate text-[10px] text-muted">模拟交易 · 实盘关闭</div>
            </div>
          )}
        </button>

        {healthPopoverOpen ? (
          <HealthPopover
            healthStatusLabelZh={healthStatusLabelZh}
            healthImpactNoteZh={healthImpactNoteZh}
            lastHealthCheckedAt={lastHealthCheckedAt}
            probeLatencyMs={probeLatencyMs}
            probingHealth={probingHealth}
            subsystemRows={subsystemRows}
            onProbe={onManualHealthProbe}
            onClose={onCloseHealthPopover}
          />
        ) : null}

        {onToggleCollapse ? (
          <button
            type="button"
            onClick={onToggleCollapse}
            title={collapsed ? "展开侧边栏" : "收起侧边栏"}
            aria-label={collapsed ? "展开侧边栏" : "收起侧边栏"}
            aria-pressed={collapsed}
            className={clsx(
              "pressable flex items-center justify-center rounded-subcard text-muted hover:bg-panelAlt hover:text-ink",
              collapsed ? "h-8 w-8" : "h-8 w-full gap-1.5",
            )}
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden />
            ) : (
              <>
                <PanelLeftClose className="h-4 w-4" aria-hidden />
                <span className="text-nano font-medium">收起侧边栏</span>
              </>
            )}
          </button>
        ) : null}

        {isAdmin && onSignOut ? (
          <button
            type="button"
            onClick={onSignOut}
            className={clsx(
              "pressable flex items-center justify-center gap-1 rounded-subcard text-muted hover:bg-panelAlt hover:text-negative",
              collapsed ? "h-8 w-8" : "h-8 w-full",
            )}
            title="退出管理员登录"
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden />
            {collapsed ? null : <span className="text-nano font-medium">退出登录</span>}
          </button>
        ) : null}
      </div>
    </aside>
  );
}
