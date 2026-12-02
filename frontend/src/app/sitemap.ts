import type { MetadataRoute } from "next";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://quantpilot-ai-rust.vercel.app";

const CORE_ROUTES: Array<{ path: string; changeFrequency: "daily" | "weekly" | "monthly"; priority: number }> = [
  { path: "/", changeFrequency: "daily", priority: 1.0 },
  { path: "/screener", changeFrequency: "daily", priority: 0.9 },
  { path: "/predictions", changeFrequency: "daily", priority: 0.9 },
  { path: "/trend", changeFrequency: "daily", priority: 0.85 },
  { path: "/strategy", changeFrequency: "weekly", priority: 0.85 },
  { path: "/signals", changeFrequency: "daily", priority: 0.85 },
  { path: "/stock/NVDA", changeFrequency: "daily", priority: 0.8 },
  { path: "/stock/0700.HK", changeFrequency: "daily", priority: 0.8 },
  { path: "/stock/600519.SH", changeFrequency: "daily", priority: 0.8 },
  { path: "/stock/BTC-USDT", changeFrequency: "daily", priority: 0.8 },
  { path: "/privacy", changeFrequency: "monthly", priority: 0.3 },
  { path: "/terms", changeFrequency: "monthly", priority: 0.3 },
];

export default function sitemap(): MetadataRoute.Sitemap {
  const lastModified = new Date();
  return CORE_ROUTES.map((r) => ({
    url: `${SITE_URL}${r.path}`,
    lastModified,
    changeFrequency: r.changeFrequency,
    priority: r.priority,
  }));
}
