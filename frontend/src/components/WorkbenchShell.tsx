"use client";

import { useEffect, useState, type ReactNode } from "react";
import clsx from "clsx";
import { FooterNote, NavBar } from "@/components/Navbar";
import { ToastProvider } from "@/components/motion";
import { PreferencesProvider } from "@/lib/preferences";
import { QueryProvider } from "@/lib/queryClient";
import { ViewerCapabilitiesProvider } from "@/lib/viewer";

const SIDEBAR_KEY = "qp.sidebarCollapsed";

export function WorkbenchShell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(SIDEBAR_KEY);
      if (saved === "1") {
        setCollapsed(true);
      } else if (saved === null && window.innerWidth >= 768 && window.innerWidth < 1280) {
        // 1024-1279px defaults to compact icon rail so main 12-col content breathes cleanly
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
            <NavBar collapsed={collapsed} onToggleCollapse={toggle} />
            <div
              className={clsx(
                "flex min-w-0 flex-1 flex-col transition-[padding-left] duration-gentle ease-in-out-apple",
                collapsed ? "md:pl-[68px]" : "md:pl-[220px]",
              )}
            >
              <main id="main" className="w-full min-w-0 flex-1 overflow-x-clip px-3.5 py-4 md:px-5 md:py-4 lg:px-6 lg:py-5">
                <div className="mx-auto w-full min-w-0 max-w-[1620px]">{children}</div>
              </main>
              <FooterNote />
            </div>
          </ViewerCapabilitiesProvider>
        </PreferencesProvider>
      </ToastProvider>
    </QueryProvider>
  );
}
