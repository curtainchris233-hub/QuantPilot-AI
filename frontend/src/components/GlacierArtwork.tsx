"use client";

import { useId } from "react";
import clsx from "clsx";

/**
 * Brand trend-wave mark echoing the Glacier Glass reference logo
 * (blue -> cyan smooth ascending curve, crisp at any size).
 */
export function QuantPilotLogo({ className }: { className?: string }) {
  const gradId = `qp-logo-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <span
      className={clsx(
        "inline-flex shrink-0 items-center justify-center rounded-[11px] bg-white/95 shadow-subcard ring-1 ring-white/90",
        className,
      )}
      aria-hidden
    >
      <svg viewBox="0 0 36 36" className="h-[78%] w-[78%]" fill="none">
        <defs>
          <linearGradient id={gradId} x1="4" y1="28" x2="32" y2="8" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#1D6BE0" />
            <stop offset="55%" stopColor="#2E9BF5" />
            <stop offset="100%" stopColor="#26C9BF" />
          </linearGradient>
        </defs>
        <path
          d="M5.5 25.5L13.2 12.2C14.1 10.7 16.3 10.8 17.1 12.4L20.7 19.6C21.5 21.1 23.6 21.1 24.4 19.6L30.5 9.2"
          stroke={`url(#${gradId})`}
          strokeWidth="4.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="30.5" cy="9.2" r="2.7" fill="#26C9BF" />
      </svg>
    </span>
  );
}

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
        className="h-full w-full object-cover object-right opacity-95"
        style={{
          maskImage: "linear-gradient(90deg, rgba(0,0,0,0.22) 0%, rgba(0,0,0,0.48) 48%, rgba(0,0,0,1) 76%)",
          WebkitMaskImage:
            "linear-gradient(90deg, rgba(0,0,0,0.22) 0%, rgba(0,0,0,0.48) 48%, rgba(0,0,0,1) 76%)",
        }}
      />

      <div
        className="absolute inset-0"
        style={{
          background:
            "linear-gradient(96deg, rgba(235,245,255,0.88) 0%, rgba(242,249,255,0.72) 48%, rgba(242,249,255,0.12) 72%, rgba(208,242,241,0.06) 100%)",
        }}
      />

      <svg
        viewBox="0 0 320 200"
        className="absolute bottom-0 right-2 hidden h-full w-[300px] sm:block"
        fill="none"
      >
        <defs>
          <radialGradient id={orbId} cx="50%" cy="45%" r="50%">
            <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.88" />
            <stop offset="45%" stopColor="#8AD4FF" stopOpacity="0.46" />
            <stop offset="80%" stopColor="#3C9BF5" stopOpacity="0.22" />
            <stop offset="100%" stopColor="#26C9BF" stopOpacity="0" />
          </radialGradient>
        </defs>
        <circle cx="222" cy="78" r="56" fill={`url(#${orbId})`} />
        <ellipse
          cx="222"
          cy="78"
          rx="62"
          ry="20"
          transform="rotate(-18 222 78)"
          stroke="#4BAEF5"
          strokeOpacity="0.34"
          strokeWidth="1"
        />
        <ellipse
          cx="222"
          cy="78"
          rx="48"
          ry="15"
          transform="rotate(14 222 78)"
          stroke="#26C9BF"
          strokeOpacity="0.32"
          strokeWidth="0.9"
          strokeDasharray="3 4"
        />
        <path
          d="M92 152 C 132 128, 160 112, 192 92"
          stroke="#2486EC"
          strokeOpacity="0.24"
          strokeWidth="1"
          strokeDasharray="2 3"
        />
        <circle cx="164" cy="96" r="2.2" fill="#45B9F5" fillOpacity="0.7" />
        <circle cx="272" cy="54" r="2.4" fill="#26C9BF" fillOpacity="0.72" />
        <circle cx="268" cy="108" r="1.8" fill="#2486EC" fillOpacity="0.55" />
        <circle cx="182" cy="48" r="1.8" fill="#8CCBFF" fillOpacity="0.8" />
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
        className="h-full w-full object-cover object-bottom opacity-80"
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
          <stop offset="0%" stopColor="#9CD0FA" stopOpacity="0.34" />
          <stop offset="100%" stopColor="#D0F2F1" stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <path d="M12 96 L76 34 L112 64 L154 20 L218 96 Z" fill={`url(#${wmId})`} />
      <path
        d="M12 96 L76 34 L112 64 L154 20 L218 96"
        stroke="#45A8F5"
        strokeOpacity="0.28"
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
