"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";
import Link from "next/link";
import clsx from "clsx";
import { PanelLeftClose, PanelLeftOpen, Settings2 } from "lucide-react";
import { contextualSymbolHref } from "@/lib/format";
import { relativeTimeZh } from "@/lib/format";
import {
  NAV_GROUPS,
  PRIMARY_NAV_ITEMS,
  SETTINGS_NAV_ITEM,
  isNavHrefActive,
  isNavItemActive,
} from "@/lib/navigation";
import { GlacierSidebarBackdrop, QuantPilotLogo } from "@/components/GlacierArtwork";
import { NAV_ICON_MAP } from "@/components/shell/navIcons";
import { HealthPopover, type ShellSubsystemRow } from "@/components/shell/HealthPopover";

export function DesktopSidebar({
  collapsed,
  onToggleCollapse,
  pathname,
  trendUnread,
  pendingOrders,
  recent,
  recentModuleLabel,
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
  recent: string[];
  recentModuleLabel: string;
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
  const sideListRef = useRef<HTMLDivElement | null>(null);
  const sideItemRefs = useRef<Record<string, HTMLAnchorElement | null>>({});
  const sideMeasured = useRef(false);
  const [sidePill, setSidePill] = useState({ y: 0, h: 0, ready: false, animate: false });

  const activeSideHref = useMemo(
    () => PRIMARY_NAV_ITEMS.find((t) => isNavItemActive(pathname, t))?.href || null,
    [pathname],
  );

  const measureSideNav = useCallback(
    (animate: boolean) => {
      if (!activeSideHref) {
        setSidePill((p) => (p.ready ? { ...p, ready: false } : p));
        return;
      }
      const listEl = sideListRef.current;
      const el = sideItemRefs.current[activeSideHref];
      if (!listEl || !el) return;
      const listRect = listEl.getBoundingClientRect();
      const itemRect = el.getBoundingClientRect();
      const y = Math.round((itemRect.top - listRect.top) * 10) / 10;
      const h = Math.round(itemRect.height * 10) / 10;
      if (h <= 0) return;
      setSidePill((prev) => {
        if (prev.ready && prev.y === y && prev.h === h) return prev;
        return { y, h, ready: true, animate: animate && sideMeasured.current };
      });
      sideMeasured.current = true;
    },
    [activeSideHref],
  );

  useLayoutEffect(() => {
    measureSideNav(true);
  }, [measureSideNav, collapsed]);

  useEffect(() => {
    const node = sideListRef.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measureSideNav(false));
    ro.observe(node);
    return () => ro.disconnect();
  }, [measureSideNav]);

  return (
    <aside
      aria-label="侧边栏"
      className={clsx(
        "glass-sidebar fixed left-0 top-0 z-40 hidden h-screen flex-col transition-[width] duration-gentle ease-in-out-apple md:flex",
        collapsed ? "w-[68px]" : "w-[220px]",
      )}
    >
      <div
        className={clsx(
          "pointer-events-none transition-opacity duration-normal ease-in-out-apple",
          collapsed ? "opacity-0" : "opacity-100",
        )}
      >
        <GlacierSidebarBackdrop />
      </div>

      {/* Top Brand Lockup */}
      <div
        className={clsx(
          "relative z-10 flex h-[60px] w-full shrink-0 items-center",
          collapsed ? "justify-center px-1" : "justify-between px-3.5",
        )}
      >
        <Link
          href="/"
          aria-label="QuantPilot AI 投资工作台"
          className="pressable flex min-w-0 items-center gap-2.5"
        >
          <QuantPilotLogo className="h-9 w-9" />
          <span
            className={clsx(
              "min-w-0 overflow-hidden transition-[opacity,max-width] duration-normal ease-in-out-apple",
              collapsed ? "max-w-0 opacity-0" : "max-w-[130px] opacity-100",
            )}
          >
            <span className="block truncate text-[15px] font-bold tracking-tight text-ink">
              QuantPilot AI
            </span>
            <span className="block truncate text-[10.5px] tracking-[0.02em] text-muted">
              多市场投研 · 影子盘验真
            </span>
          </span>
        </Link>
        {!collapsed && onToggleCollapse ? (
          <button
            type="button"
            onClick={onToggleCollapse}
            title="折叠侧边栏"
            aria-label="折叠侧边栏"
            className="pressable rounded-control p-1.5 text-muted hover:bg-panelAlt hover:text-ink"
          >
            <PanelLeftClose className="h-4 w-4" aria-hidden />
          </button>
        ) : null}
      </div>

      {/* Primary Navigation Links (7-Item 3-Stage Investor Workflow) */}
      <nav aria-label="主导航" className="relative z-10 min-h-0 w-full flex-1 overflow-y-auto px-2.5 py-1.5">
        <div ref={sideListRef} className="relative">
          {sidePill.ready ? (
            <span
              aria-hidden
              data-qp-sidebar-pill="true"
              style={{
                height: sidePill.h,
                transform: `translate3d(0, ${sidePill.y}px, 0)`,
              }}
              className={clsx(
                "pointer-events-none absolute inset-x-0 top-0 z-0 rounded-[12px] bg-gradient-to-r from-[#45B9F5] to-[#2474E9] shadow-[0_6px_16px_rgba(36,116,233,0.28)]",
                sidePill.animate && "transition-[transform,height] duration-normal ease-spring",
              )}
            />
          ) : null}
          <div className="relative z-10 space-y-2.5">
            {NAV_GROUPS.map((group, groupIdx) => (
              <div key={group.id}>
                {collapsed ? (
                  groupIdx > 0 ? (
                    <div className="mx-2 my-1.5 h-px bg-line/70" aria-hidden />
                  ) : null
                ) : (
                  <div
                    className={clsx(
                      "px-3 pb-1 text-[10.5px] font-semibold tracking-[0.06em] text-muted/85",
                      groupIdx > 0 && "pt-0.5",
                    )}
                  >
                    {group.label}
                  </div>
                )}
                <ul className="flex flex-col gap-0.5">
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
                          ref={(el) => {
                            sideItemRefs.current[item.href] = el;
                          }}
                          href={item.href}
                          aria-current={active ? "page" : undefined}
                          aria-label={`${item.label}（${item.desc}）`}
                          title={collapsed ? `${item.label} · ${item.desc}` : undefined}
                          className={clsx(
                            "pressable relative flex w-full rounded-[12px]",
                            collapsed
                              ? "flex-col items-center gap-1 px-1 py-2"
                              : "items-center gap-2.5 px-3 py-2",
                            active ? "text-white" : "text-inkSoft hover:bg-panelAlt/80 hover:text-ink",
                          )}
                        >
                          <Icon
                            className={clsx(
                              "shrink-0 transition-colors duration-fast",
                              collapsed ? "h-[18px] w-[18px]" : "h-[16.5px] w-[16.5px]",
                              active ? "text-white" : "text-inkSoft",
                            )}
                            aria-hidden
                          />
                          {collapsed ? (
                            <>
                              <span className="whitespace-nowrap text-[10.5px] font-medium leading-none tracking-tight">
                                {item.shortLabel}
                              </span>
                              {badge > 0 ? (
                                <span className="num animate-qp-badge-pop absolute right-1.5 top-1.5 rounded-full bg-negative px-1 text-[9px] font-semibold leading-tight text-white shadow-sm">
                                  {badge > 9 ? "9+" : badge}
                                </span>
                              ) : null}
                            </>
                          ) : (
                            <>
                              <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium leading-tight">
                                {item.label}
                              </span>
                              {badge > 0 ? (
                                <span
                                  className={clsx(
                                    "num animate-qp-badge-pop rounded-full px-1.5 py-0.5 text-[10.5px] font-semibold leading-none",
                                    active ? "bg-white/25 text-white" : "bg-negative text-white",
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
              </div>
            ))}
          </div>
        </div>

        {/* Contextual Recent Symbols */}
        {!collapsed && recent.length > 0 ? (
          <div className="mt-4 border-t border-line px-1 pt-3">
            <div className="flex items-center justify-between text-[10.5px] font-medium text-muted">
              <span>最近查看</span>
              <span className="text-[10px] text-mutedSoft">直达{recentModuleLabel}</span>
            </div>
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {recent.map((s) => (
                <li key={s}>
                  <Link
                    href={contextualSymbolHref(s, pathname)}
                    title={`在${recentModuleLabel}中查看 ${s}`}
                    className="num pressable inline-block rounded-pill border border-line bg-panelSolid px-2.5 py-0.5 text-micro font-medium text-inkSoft shadow-sm hover:-translate-y-[1px] hover:border-accent/45 hover:text-accentStrong"
                  >
                    {s}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </nav>

      {/* Bottom Utility Dock: 系统设置 + 系统状态 */}
      <div
        ref={healthCardRef}
        className={clsx(
          "relative z-10 w-full shrink-0",
          collapsed
            ? "flex flex-col items-center gap-1.5 border-t border-line py-2.5"
            : "space-y-2 border-t border-line/70 p-3",
        )}
      >
        {collapsed && onToggleCollapse ? (
          <>
            <Link
              href={SETTINGS_NAV_ITEM.href}
              aria-current={isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "page" : undefined}
              aria-label={`${SETTINGS_NAV_ITEM.label}（${SETTINGS_NAV_ITEM.desc}）`}
              title={`${SETTINGS_NAV_ITEM.label} · ${SETTINGS_NAV_ITEM.desc}`}
              className={clsx(
                "pressable flex flex-col items-center gap-1 rounded-[12px] px-2 py-1.5",
                isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href)
                  ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                  : "text-inkSoft hover:bg-panelAlt hover:text-ink",
              )}
            >
              <Settings2 className="h-[17px] w-[17px]" aria-hidden />
              <span className="text-[10px] font-medium leading-none">{SETTINGS_NAV_ITEM.shortLabel}</span>
            </Link>
            <button
              type="button"
              onClick={onToggleCollapse}
              title={`展开侧边栏（${healthStatusLabelZh}）`}
              aria-label="展开侧边栏"
              className="pressable rounded-control p-2 text-muted hover:bg-panelAlt hover:text-ink"
            >
              <PanelLeftOpen className="h-4 w-4" aria-hidden />
            </button>
          </>
        ) : (
          <>
            <Link
              href={SETTINGS_NAV_ITEM.href}
              aria-current={isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "page" : undefined}
              aria-label={`${SETTINGS_NAV_ITEM.label}（${SETTINGS_NAV_ITEM.desc}）`}
              className={clsx(
                "pressable flex w-full items-center gap-2.5 rounded-[12px] px-3 py-2 text-[13px] font-medium",
                isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href)
                  ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
                  : "border border-line bg-panelSolid/80 text-inkSoft hover:border-accent/35 hover:text-ink",
              )}
            >
              <Settings2 className="h-4 w-4 shrink-0" aria-hidden />
              <span className="min-w-0 flex-1 truncate">{SETTINGS_NAV_ITEM.label}</span>
              <span
                className={clsx(
                  "text-[10.5px]",
                  isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href) ? "text-white/85" : "text-muted",
                )}
              >
                配色/通知
              </span>
            </Link>

            <button
              type="button"
              onClick={onToggleHealthPopover}
              aria-expanded={healthPopoverOpen}
              className="pressable-tile w-full rounded-[14px] border border-line bg-panelSolid/90 px-3 py-2.5 text-left shadow-subcard backdrop-blur-md hover:border-accent/35"
              title="点击查看各项服务运行状态与最近检查时间"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-label font-semibold text-ink">系统状态</span>
                <span className="text-[10.5px] font-medium text-accentStrong">详情</span>
              </div>
              <div className="mt-1.5 flex items-center gap-1.5 text-micro text-inkSoft">
                <span
                  className={clsx(
                    "h-2 w-2 shrink-0 rounded-full",
                    healthStatus === "ok"
                      ? "bg-positive shadow-[0_0_0_3px_rgba(19,131,79,0.16)]"
                      : healthStatus === "degraded" || healthStatus === "stale"
                        ? "bg-caution"
                        : healthStatus === "restricted"
                          ? "bg-accent"
                          : healthStatus === "offline"
                            ? "bg-negative shadow-[0_0_0_3px_rgba(199,50,73,0.18)]"
                            : "animate-pulse bg-mutedSoft",
                  )}
                  aria-hidden
                />
                <span className="truncate font-medium">{healthStatusLabelZh}</span>
              </div>
              {lastHealthCheckedAt ? (
                <div className="num mt-0.5 truncate text-[10px] text-muted">
                  更新：{relativeTimeZh(lastHealthCheckedAt)}
                </div>
              ) : null}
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
          </>
        )}
      </div>
    </aside>
  );
}
