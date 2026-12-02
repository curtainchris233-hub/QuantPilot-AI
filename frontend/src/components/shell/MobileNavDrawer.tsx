"use client";

import type { RefObject } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import clsx from "clsx";
import { ChevronRight, LogIn, Settings2, X } from "lucide-react";
import {
  NAV_GROUPS,
  SETTINGS_NAV_ITEM,
  isNavHrefActive,
  isNavItemActive,
} from "@/lib/navigation";
import { GlacierSidebarBackdrop, QuantPilotLogo } from "@/components/GlacierArtwork";
import { NAV_ICON_MAP } from "@/components/shell/navIcons";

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
  loginHref,
  runtimeLabelZh,
  healthStatusLabelZh,
  modeLabel,
  onClose,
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
  loginHref: string;
  runtimeLabelZh: string;
  healthStatusLabelZh: string;
  modeLabel: string;
  onClose: () => void;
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

        <nav aria-label="移动端导航" className="relative z-10 flex-1 overflow-y-auto px-2.5 py-3">
          <div className="space-y-3">
            {NAV_GROUPS.map((group) => (
              <div key={group.id}>
                <div className="px-3 pb-1 text-[10.5px] font-semibold tracking-[0.06em] text-muted">
                  {group.label}
                </div>
                <ul className="space-y-1">
                  {group.items.map((item) => {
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
                              ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                              : "text-inkSoft hover:bg-panelAlt hover:text-ink",
                          )}
                        >
                          <Icon className="h-4 w-4 shrink-0" aria-hidden />
                          <div className="min-w-0 flex-1">
                            <div className="text-body font-medium leading-tight">{item.label}</div>
                            <div className={clsx("text-nano", active ? "text-white/85" : "text-muted")}>
                              {item.desc}
                            </div>
                          </div>
                          {badge > 0 ? (
                            <span
                              className={clsx(
                                "num rounded-full px-1.5 py-0.5 text-[10.5px] font-semibold leading-none",
                                active ? "bg-white/25 text-white" : "bg-negative text-white",
                              )}
                            >
                              {badge}
                            </span>
                          ) : (
                            <ChevronRight
                              className={clsx(
                                "qp-icon-nudge-r h-4 w-4",
                                active ? "text-white/80" : "text-mutedSoft",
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
            ))}
          </div>
        </nav>

        <div className="relative z-10 space-y-2 border-t border-line px-4 py-3 text-micro text-muted">
          <Link
            href={SETTINGS_NAV_ITEM.href}
            onClick={onClose}
            aria-current={isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "page" : undefined}
            className={clsx(
              "pressable flex min-h-[44px] w-full items-center gap-2.5 rounded-[12px] px-3 py-2 text-body font-medium",
              isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href)
                ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                : "border border-line bg-panelSolid text-ink hover:border-accent/40",
            )}
          >
            <Settings2 className="h-4 w-4 shrink-0" aria-hidden />
            <span className="flex-1">{SETTINGS_NAV_ITEM.label}</span>
            <span
              className={clsx(
                "text-nano",
                isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "text-white/85" : "text-muted",
              )}
            >
              配色 · 邮件 · 体检
            </span>
          </Link>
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
          <div className="flex items-center justify-between gap-2 pt-0.5">
            <span>
              {runtimeLabelZh} · <strong className="text-ink">{healthStatusLabelZh}</strong>
            </span>
            {isVisitor ? (
              <Link
                href={loginHref}
                onClick={onClose}
                className="inline-flex min-h-[36px] items-center gap-1 rounded-pill bg-accentSoft px-3 py-1 text-nano font-semibold text-accentStrong"
              >
                <LogIn className="h-3 w-3" aria-hidden />
                账户登录
              </Link>
            ) : (
              <span className="text-inkSoft">模式：{modeLabel}</span>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
