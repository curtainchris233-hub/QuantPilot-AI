"use client";

import { useId } from "react";
import clsx from "clsx";

/**
 * Official QuantPilot AI ribbon-wave brand mark (transparent PNG extracted from
 * the user's brand lockup with silky anti-aliased alpha & fold shading).
 */
export function QuantPilotLogo({ className }: { className?: string }) {
  return (
    <span
      className={clsx(
        "inline-flex shrink-0 items-center justify-center overflow-hidden rounded-[11px] bg-panel p-[3px] shadow-subcard ring-1 ring-line",
        className,
      )}
      aria-hidden
    >
      <img
        src="/images/quantpilot-logo-mark.png"
        alt="QuantPilot AI"
        width={64}
        height={64}
        loading="eager"
        decoding="async"
        draggable={false}
        className="h-full w-full select-none object-contain"
      />
    </span>
  );
}

/**
 * 品牌插画（冰川山体 + 冰湖光球）。
 *
 * 配色规则（S4-1R）：品牌插画只允许「白 + 强调蓝」两种色相，
 * 不再使用已退役的冰青色；所有颜色走 `rgb(var(--qp-accent*))` 令牌，
 * 深色主题自动跟随，不写死十六进制品牌色。
 */

/**
 * Hero right-side Glacier mountain + luminous glass AI orb artwork.
 * Uses optimized 17KB WebP backdrop (zero baked text) blended smoothly with a crisp
 * SVG vector orbital highlight.
 */
export function GlacierHeroBackdrop() {
  const orbId = `glacier-orb-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <div
      className="pointer-events-none absolute inset-0 overflow-hidden rounded-[inherit] select-none"
      aria-hidden
    >
      <img
        src="/images/glacier-hero-bg.webp"
        alt=""
        loading="eager"
        decoding="async"
        className="h-full w-full object-cover object-right opacity-95 dark:opacity-35 dark:brightness-75 dark:saturate-125"
        style={{
          maskImage: "linear-gradient(90deg, rgba(0,0,0,0.22) 0%, rgba(0,0,0,0.48) 48%, rgba(0,0,0,1) 76%)",
          WebkitMaskImage:
            "linear-gradient(90deg, rgba(0,0,0,0.22) 0%, rgba(0,0,0,0.48) 48%, rgba(0,0,0,1) 76%)",
        }}
      />

      <div className="qp-hero-wash absolute inset-0" />

      <svg
        viewBox="0 0 320 200"
        className="absolute bottom-0 right-2 hidden h-full w-[300px] sm:block"
        fill="none"
      >
        <defs>
          <radialGradient id={orbId} cx="50%" cy="45%" r="50%">
            <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.88" />
            <stop
              offset="45%"
              style={{ stopColor: "rgb(var(--qp-accent-strong-rgb))" }}
              stopOpacity="0.44"
            />
            <stop
              offset="80%"
              style={{ stopColor: "rgb(var(--qp-accent-rgb))" }}
              stopOpacity="0.2"
            />
            <stop
              offset="100%"
              style={{ stopColor: "rgb(var(--qp-accent-rgb))" }}
              stopOpacity="0"
            />
          </radialGradient>
        </defs>
        <circle cx="222" cy="78" r="56" fill={`url(#${orbId})`} />
        <ellipse
          cx="222"
          cy="78"
          rx="62"
          ry="20"
          transform="rotate(-18 222 78)"
          style={{ stroke: "rgb(var(--qp-accent-rgb))" }}
          strokeOpacity="0.32"
          strokeWidth="1"
        />
        <ellipse
          cx="222"
          cy="78"
          rx="48"
          ry="15"
          transform="rotate(14 222 78)"
          style={{ stroke: "rgb(var(--qp-accent-strong-rgb))" }}
          strokeOpacity="0.3"
          strokeWidth="0.9"
          strokeDasharray="3 4"
        />
        <path
          d="M92 152 C 132 128, 160 112, 192 92"
          style={{ stroke: "rgb(var(--qp-accent-rgb))" }}
          strokeOpacity="0.22"
          strokeWidth="1"
          strokeDasharray="2 3"
        />
        <circle cx="164" cy="96" r="2.2" style={{ fill: "rgb(var(--qp-accent-strong-rgb))" }} fillOpacity="0.7" />
        <circle cx="272" cy="54" r="2.4" style={{ fill: "rgb(var(--qp-accent-rgb))" }} fillOpacity="0.72" />
        <circle cx="268" cy="108" r="1.8" style={{ fill: "rgb(var(--qp-accent-rgb))" }} fillOpacity="0.5" />
        <circle cx="182" cy="48" r="1.8" style={{ fill: "rgb(var(--qp-accent-strong-rgb))" }} fillOpacity="0.7" />
      </svg>
    </div>
  );
}

/**
 * Subtle pale glacier mountain & ice lake backdrop pinned cleanly to the bottom of the left sidebar.
 */
export function GlacierSidebarBackdrop() {
  return (
    <div
      className="pointer-events-none absolute inset-x-0 bottom-0 h-56 overflow-hidden select-none"
      aria-hidden
    >
      <img
        src="/images/glacier-sidebar-art.webp"
        alt=""
        loading="lazy"
        decoding="async"
        className="h-full w-full object-cover object-bottom opacity-80 dark:opacity-25 dark:brightness-75 dark:saturate-125"
        style={{
          maskImage: "linear-gradient(180deg, transparent 0%, rgba(0,0,0,0.45) 38%, rgba(0,0,0,0.92) 100%)",
          WebkitMaskImage:
            "linear-gradient(180deg, transparent 0%, rgba(0,0,0,0.45) 38%, rgba(0,0,0,0.92) 100%)",
        }}
      />
    </div>
  );
}

/**
 * Minimal translucent mountain line-art watermark for bottom-right of AI Daily Highlights card.
 */
export function GlacierCardWatermark() {
  const wmId = `glacier-wm-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <svg
      viewBox="0 0 220 96"
      className="pointer-events-none absolute bottom-0 right-0 h-24 w-52 opacity-40 select-none"
      fill="none"
      aria-hidden
    >
      <defs>
        <linearGradient id={wmId} x1="110" y1="12" x2="110" y2="96" gradientUnits="userSpaceOnUse">
          <stop
            offset="0%"
            style={{ stopColor: "rgb(var(--qp-accent-strong-rgb))" }}
            stopOpacity="0.3"
          />
          <stop offset="100%" style={{ stopColor: "rgb(var(--qp-accent-rgb))" }} stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <path d="M12 96 L76 34 L112 64 L154 20 L218 96 Z" fill={`url(#${wmId})`} />
      <path
        d="M12 96 L76 34 L112 64 L154 20 L218 96"
        style={{ stroke: "rgb(var(--qp-accent-rgb))" }}
        strokeOpacity="0.24"
        strokeWidth="1.2"
        strokeLinejoin="round"
      />
      <path
        d="M76 34 L90 58 L72 68 M154 20 L144 52 L166 64"
        stroke="#FFFFFF"
        strokeOpacity="0.65"
        strokeWidth="1"
        strokeLinecap="round"
      />
    </svg>
  );
}
