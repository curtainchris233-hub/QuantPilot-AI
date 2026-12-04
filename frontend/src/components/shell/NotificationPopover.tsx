"use client";

import Link from "next/link";
import clsx from "clsx";
import { CheckCheck, ChevronRight, LogIn } from "lucide-react";
import type { TrendAlertItem } from "@/lib/api";
import { labelTrendChange } from "@/lib/format";

export function NotificationPopover({
  mounted,
  state,
  alignClass = "right-0 top-11",
  totalNotif,
  canAccessPrivate,
  isVisitor,
  trendUnread,
  pendingOrders,
  recentAlerts,
  markingAll,
  dataError,
  loginHref,
  onMarkAllRead,
  onClickAlert,
  onClose,
}: {
  mounted: boolean;
  state: "open" | "entering" | "exiting" | "closed";
  alignClass?: string;
  totalNotif: number;
  canAccessPrivate: boolean;
  isVisitor: boolean;
  trendUnread: number;
  pendingOrders: number;
  recentAlerts: TrendAlertItem[];
  markingAll: boolean;
  dataError?: string | null;
  loginHref: string;
  onMarkAllRead: () => void;
  onClickAlert: (alert: TrendAlertItem) => void;
  onClose: () => void;
}) {
  if (!mounted) return null;

  return (
    <div
      role="dialog"
      aria-label="提醒与待确认"
      className={clsx(
        "glass-card-dense absolute z-50 w-[min(340px,calc(100vw-24px))] origin-top-right overflow-hidden shadow-raised",
        "transition-[transform,opacity] duration-fast ease-out-expo",
        alignClass,
        state === "open"
          ? "translate-y-0 scale-100 opacity-100"
          : "-translate-y-1.5 scale-[0.96] opacity-0",
      )}
    >
      <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
        <span className="text-label font-semibold text-ink">
          提醒与待确认
          {dataError ? (
            <span className="ml-1.5 rounded-pill bg-cautionSoft px-1.5 py-0.5 text-nano font-semibold text-caution">
              部分未知
            </span>
          ) : totalNotif > 0 ? (
            <span className="num ml-1.5 rounded-pill bg-accentSoft px-1.5 py-0.5 text-nano font-semibold text-accentStrong">
              {totalNotif}
            </span>
          ) : null}
        </span>
        {canAccessPrivate && trendUnread > 0 ? (
          <button
            type="button"
            disabled={markingAll}
            onClick={onMarkAllRead}
            className="pressable inline-flex items-center gap-1 rounded-pill px-2 py-0.5 text-nano font-medium text-accentStrong hover:bg-accentSoft/80 disabled:opacity-50"
          >
            <CheckCheck className="h-3 w-3" aria-hidden />
            全部已读
          </button>
        ) : (
          <span className="text-nano text-muted">
            {isVisitor ? "自动影子盘开放中" : dataError ? "部分数据不可用" : "已全部查看"}
          </span>
        )}
      </div>
      <div className="max-h-72 space-y-1.5 overflow-y-auto p-2.5">
        {canAccessPrivate && dataError ? (
          <div
            role="alert"
            className="rounded-subcard border border-caution/35 bg-cautionSoft/80 px-3 py-2 text-micro text-inkSoft"
          >
            <div className="font-semibold text-caution">提醒或待确认数量未能完整核验</div>
            <p className="mt-0.5">{dataError}</p>
          </div>
        ) : null}
        {isVisitor ? (
          <div className="rounded-subcard border border-line bg-panelAlt/80 p-3 text-micro leading-relaxed text-inkSoft">
            <div className="font-semibold text-ink">模拟交易（影子盘）买卖机会已免登录开放</div>
            <p className="mt-1 text-muted">
              前往「信号中心」即可查看今日机会、每日早晚报与盘中异动；如需同步个人专属价格预警或待审实盘单，请登录管理员账户。
            </p>
            <div className="mt-2.5 flex items-center gap-2">
              <Link
                href="/signals"
                onClick={onClose}
                className="btn-glacier-primary inline-flex min-h-[36px] items-center gap-1 rounded-pill px-3 py-1 text-nano font-semibold"
              >
                查看今日买卖机会
              </Link>
              <Link
                href={loginHref}
                onClick={onClose}
                className="pressable inline-flex min-h-[36px] items-center gap-1 rounded-pill border border-line bg-panelSolid px-3 py-1 text-nano font-medium text-inkSoft hover:text-accentStrong"
              >
                <LogIn className="h-3 w-3" aria-hidden />
                管理员登录
              </Link>
            </div>
          </div>
        ) : (
          <>
            {pendingOrders > 0 ? (
              <Link
                href="/trading?tab=orders"
                onClick={onClose}
                className="pressable flex items-center justify-between rounded-subcard border border-caution/25 bg-cautionSoft/85 px-3 py-2 text-label text-ink hover:bg-cautionSoft"
              >
                <span className="font-medium">待人工确认委托</span>
                <span className="num rounded-pill bg-caution px-2 py-0.5 text-nano font-semibold text-onSolid">
                  {pendingOrders} 笔
                </span>
              </Link>
            ) : null}
            {recentAlerts.length > 0 ? (
              recentAlerts.map((al) => (
                <Link
                  key={al.id}
                  href={`/trend?symbol=${encodeURIComponent(al.symbol)}`}
                  onClick={() => onClickAlert(al)}
                  className="pressable block rounded-subcard border border-line bg-panelSolid px-3 py-2 hover:bg-accentSoft/45"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="num text-label font-semibold text-ink">{al.symbol}</span>
                    <span className="text-nano font-medium text-accentStrong">
                      {al.new_state_label || labelTrendChange(al.change_type)}
                    </span>
                  </div>
                  <p className="mt-0.5 line-clamp-2 text-micro text-muted">{al.title}</p>
                </Link>
              ))
            ) : pendingOrders === 0 && !dataError ? (
              <div className="py-5 text-center text-label text-muted">暂无新的走势提醒或待审委托</div>
            ) : null}
          </>
        )}
      </div>
      <div className="flex items-center justify-between border-t border-line bg-panelAlt/90 px-3.5 py-2 text-micro">
        <Link href="/signals" onClick={onClose} className="font-medium text-accentStrong hover:underline">
          前往信号中心
        </Link>
        <Link
          href="/trend"
          onClick={onClose}
          className="group inline-flex items-center gap-0.5 font-medium text-accentStrong hover:underline"
        >
          查看 K 线趋势
          <ChevronRight className="qp-icon-nudge-r h-3.5 w-3.5" aria-hidden />
        </Link>
      </div>
    </div>
  );
}
