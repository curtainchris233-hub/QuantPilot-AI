"use client";

import { useEffect, useState, type ReactNode } from "react";
import clsx from "clsx";
import { FooterNote, NavBar } from "@/components/Navbar";

const SIDEBAR_KEY = "qp.sidebarCollapsed";

export function WorkbenchShell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(SIDEBAR_KEY);
      if (saved === "1") setCollapsed(true);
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
    <>
      <NavBar collapsed={collapsed} onToggleCollapse={toggle} />
      <div
        className={clsx(
          "flex min-w-0 flex-1 flex-col transition-[padding-left] duration-200",
          collapsed ? "md:pl-16" : "md:pl-[220px]",
        )}
      >
        <main id="main" className="w-full flex-1 px-4 py-4 md:px-5 md:py-5">
          <div className="mx-auto w-full max-w-[1600px]">{children}</div>
        </main>
        <FooterNote />
      </div>
    </>
  );
}
