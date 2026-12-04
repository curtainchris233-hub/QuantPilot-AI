"use client";

import type { RefObject } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import clsx from "clsx";
import { ChevronRight, KeyRound, LogOut, ShieldCheck, X } from "lucide-react";
import { PRIMARY_NAV_ITEMS, isNavItemActive } from "@/lib/navigation";
import { GlacierSidebarBackdrop, QuantPilotLogo } from "@/components/GlacierArtwork";
import { NAV_ICON_MAP } from "@/components/shell/navIcons";

function maskEmailShort(email?: string | null): string {
  const s = (email || "").trim();
  const at = s.indexOf("@");
  if (at <= 1) return s || "管理员";
  return `${s.slice(0, 2)}***${s.slice(at)}`;
}

export function MobileNavDrawer({
  mounted,
  state,
  drawerRef,
  pathname,
  trendUnread,
  pendingOrders,
  isDark,
  privacyMasked,
  crispMode,
  isVisitor,
  isAdmin,
  userEmail,
  canMutateLocalResearch,
  loginHref,
  runtimeLabelZh,
  healthStatusLabelZh,
  modeLabel,
  onClose,
  onSignOut,
  onToggleTheme,
  onTogglePrivacy,
  onToggleClarity,
  onOpenJobs,
  onOpenSync,
}: {
  mounted: boolean;
  state: "open" | "entering" | "exiting" | "closed";
  drawerRef: RefObject<HTMLDivElement | null>;
  pathname: string;
  trendUnread: number;
  pendingOrders: number;
  isDark: boolean;
  privacyMasked: boolean;
  crispMode: boolean;
  isVisitor: boolean;
  isAdmin: boolean;
  userEmail?: string | null;
  canMutateLocalResearch: boolean;
  loginHref: string;
  runtimeLabelZh: string;
  healthStatusLabelZh: string;
  modeLabel: string;
  onClose: () => void;
  onSignOut?: () => void;
  onToggleTheme: () => void;
  onTogglePrivacy: () => void;
  onToggleClarity: () => void;
  onOpenJobs: () => void;
  onOpenSync: () => void;
}) {
  if (!mounted || typeof document === "undefined") return null;

  return createPortal(
    <div className="fixed inset-0 z-50 md:hidden" role="presentation">
      <div
        className={clsx(
          "absolute inset-0 bg-[#112440]/45 backdrop-blur-[2px] transition-opacity duration-normal ease-out-expo",
          state === "open" ? "opacity-100" : "opacity-0",
        )}
        onClick={onClose}
        aria-hidden
      />
      <div
        id="mobile-nav"
        ref={drawerRef}
        role="dialog"
        aria-modal="true"
        aria-label="导航菜单"
        className={clsx(
          "glass-sidebar relative flex h-full w-[86%] max-w-xs flex-col shadow-raised will-change-transform",
          "transition-transform duration-gentle ease-out-expo",
          state === "open" ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <GlacierSidebarBackdrop />
        <div className="relative z-10 flex h-14 items-center justify-between border-b border-line px-4">
          <div className="flex items-center gap-2">
            <QuantPilotLogo className="h-7 w-7" />
            <span className="text-body font-bold text-ink">QuantPilot AI</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="pressable flex h-11 w-11 items-center justify-center rounded-control text-muted hover:bg-panelAlt hover:text-ink"
            aria-label="关闭导航菜单"
          >
            <X className="h-5 w-5" aria-hidden />
          </button>
        </div>

        {/* Top Priority Identity Slot: Full-Width Admin Login or Authorized Card */}
        <div className="relative z-10 border-b border-line px-3 py-2.5">
          {isVisitor ? (
            <div className="space-y-1.5">
              <Link
                href={loginHref}
                onClick={onClose}
                data-testid="mobile-admin-login"
                className="pressable flex min-h-[44px] w-full items-center justify-center gap-2 rounded-[12px] bg-[#165EC4] px-3 py-2 text-label font-semibold text-white shadow-cta hover:bg-[#124FA8]"
              >
                <KeyRound className="h-4 w-4 shrink-0" aria-hidden />
                <span>管理员登录</span>
              </Link>
              <p className="px-1 text-center text-nano text-muted">
                当前为访客浏览模式 · 公开投研无需登录
              </p>
            </div>
          ) : (
            <div className="flex items-center justify-between gap-2 rounded-[12px] border border-positive/35 bg-positiveSoft/60 px-3 py-2">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 text-micro font-semibold text-positive">
                  <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden />
                  <span>{isAdmin ? "管理员已登录" : "本地研究模式"}</span>
                </div>
                {userEmail ? (
                  <div className="num truncate text-nano text-inkSoft">
                    {maskEmailShort(userEmail)}
                  </div>
                ) : null}
              </div>
              {isAdmin && onSignOut ? (
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onSignOut();
                  }}
                  className="pressable inline-flex min-h-[44px] shrink-0 items-center gap-1 rounded-control border border-line bg-panelSolid px-2.5 text-nano font-medium text-ink hover:border-negative/40 hover:text-negative"
                >
                  <LogOut className="h-3.5 w-3.5" aria-hidden />
                  <span>退出</span>
                </button>
              ) : null}
            </div>
          )}
        </div>

        <nav aria-label="移动端导航" className="relative z-10 flex-1 overflow-y-auto px-2.5 py-3">
          <div className="space-y-3">
            <ul className="space-y-1">
                  {PRIMARY_NAV_ITEMS.map((item) => {
                    const active = isNavItemActive(pathname, item);
                    const Icon = NAV_ICON_MAP[item.iconKey];
                    const badge =
                      item.href === "/trend"
                        ? trendUnread
                        : item.href === "/trading"
                          ? pendingOrders
                          : 0;
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          aria-current={active ? "page" : undefined}
                          className={clsx(
                            "group pressable flex min-h-[44px] items-center gap-3 rounded-[12px] px-3 py-2.5",
                            active
                              ? "bg-accent text-onAccent shadow-[0_4px_12px_rgba(49,92,245,0.22)]"
                              : "text-inkSoft hover:bg-panelAlt hover:text-ink",
                          )}
                        >
                          <Icon className="h-4 w-4 shrink-0" aria-hidden />
                          <div className="min-w-0 flex-1">
                            <div className="text-body font-medium leading-tight">{item.label}</div>
                            <div className={clsx("text-nano", active ? "text-onAccent/90" : "text-muted")}>
                              {item.desc}
                            </div>
                          </div>
                          {badge > 0 ? (
                            <span
                              className={clsx(
                                "num rounded-full px-1.5 py-0.5 text-nano font-semibold leading-none",
                                active ? "bg-white/25 text-onSolid" : "bg-negative text-onSolid",
                              )}
                            >
                              {badge}
                            </span>
                          ) : (
                            <ChevronRight
                              className={clsx(
                                "qp-icon-nudge-r h-4 w-4",
                                active ? "text-onAccent/85" : "text-mutedSoft",
                              )}
                              aria-hidden
                            />
                          )}
                        </Link>
                      </li>
                    );
                  })}
              </ul>
          </div>
        </nav>

        <div className="relative z-10 space-y-2 border-t border-line px-4 py-3 text-micro text-muted">
          <div className="grid grid-cols-3 gap-1.5">
            <button
              type="button"
              onClick={onToggleTheme}
              className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1.5 text-center text-nano font-medium text-ink"
            >
              {isDark ? "浅色主题" : "深色主题"}
            </button>
            <button
              type="button"
              onClick={onTogglePrivacy}
              className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1.5 text-center text-nano font-medium text-ink"
            >
              {privacyMasked ? "显示金额" : "隐藏金额"}
            </button>
            <button
              type="button"
              onClick={onToggleClarity}
              className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1.5 text-center text-nano font-medium text-ink"
            >
              {crispMode ? "通透玻璃" : "高对比"}
            </button>
          </div>
          {canMutateLocalResearch ? (
            <div className="grid grid-cols-2 gap-1.5">
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onOpenJobs();
                }}
                className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1 text-center text-nano font-medium text-ink"
              >
                运行任务
              </button>
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onOpenSync();
                }}
                className="pressable min-h-[44px] rounded-control border border-line bg-panelSolid px-2 py-1 text-center text-nano font-medium text-ink"
              >
                云端同步
              </button>
            </div>
          ) : null}
          <div className="flex items-center justify-between gap-2 pt-0.5 text-nano">
            <span>
              {runtimeLabelZh} · <strong className="text-ink">{healthStatusLabelZh}</strong>
            </span>
            <span className="text-inkSoft">{modeLabel}</span>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
