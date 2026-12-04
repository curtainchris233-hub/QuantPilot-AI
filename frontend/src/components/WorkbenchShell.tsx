"use client";

import { useEffect, useState, type ReactNode } from "react";
import clsx from "clsx";
import { FooterNote, NavBar } from "@/components/Navbar";
import { ToastProvider } from "@/components/motion";
import { MarketTabProvider } from "@/lib/marketPulse";
import { PreferencesProvider } from "@/lib/preferences";
import { QueryProvider } from "@/lib/queryClient";
import { ViewerCapabilitiesProvider } from "@/lib/viewer";

const SIDEBAR_KEY = "qp.sidebarCollapsed";

/**
 * 包住路由内容，让「挂起后重放」落在函数组件上而不是宿主 div 上。
 *
 * 原因：React 处理宿主元素时会先把 DOM 游标推进到第一个子节点，再协调子节点。
 * 流式响应里带未解析引用的子元素若在这一层挂起，重放时 React 会对同一个宿主 div
 * 再认领一次，此时游标已指向子节点的流式标记，于是报水合不匹配
 * （Minified React error #418，参数 HTML，表现为偶发的首屏异常）。
 * 中间加一个真实函数组件，挂起点就落在这里，宿主 div 的认领只发生一次。
 */
function RouteContent({ children }: { children: ReactNode }) {
  return children;
}

export function WorkbenchShell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(SIDEBAR_KEY);
      if (saved === "1") {
        setCollapsed(true);
      } else if (saved === null && window.innerWidth >= 768 && window.innerWidth < 1280) {
        // 1024-1279px defaults to the compact 64px rail so main content keeps its columns
        setCollapsed(true);
      }
    } catch {
      /* storage disabled */
    }
  }, []);

  const toggle = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_KEY, next ? "1" : "0");
      } catch {
        /* storage disabled */
      }
      return next;
    });
  };

  return (
    <QueryProvider>
      <ToastProvider>
        <PreferencesProvider>
          <ViewerCapabilitiesProvider>
            <MarketTabProvider>
              <NavBar collapsed={collapsed} onToggleCollapse={toggle} />
              <div
                className={clsx(
                  "flex min-w-0 flex-1 flex-col transition-[padding-left] duration-gentle ease-in-out-apple",
                  collapsed ? "md:pl-[64px]" : "md:pl-[168px]",
                )}
              >
                <main
                  id="main"
                  data-design-shell="main"
                  className="w-full min-w-0 flex-1 overflow-x-clip p-3 md:p-4"
                >
                  <div className="mx-auto w-full min-w-0 max-w-[1560px]">
                    <RouteContent>{children}</RouteContent>
                  </div>
                </main>
                <FooterNote />
              </div>
            </MarketTabProvider>
          </ViewerCapabilitiesProvider>
        </PreferencesProvider>
      </ToastProvider>
    </QueryProvider>
  );
}
