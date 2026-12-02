import type { MetadataRoute } from "next";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://quantpilot-ai-rust.vercel.app";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/screener", "/trend", "/predictions", "/strategy", "/signals", "/stock/", "/privacy", "/terms"],
        disallow: ["/api/", "/login", "/settings", "/trading"],
      },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}
