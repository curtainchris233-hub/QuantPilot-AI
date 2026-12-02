import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "QuantPilot AI · 跨市场 AI 投研与量化验证工作台",
    short_name: "QuantPilot AI",
    description:
      "面向个人投资研究者与策略开发者的多市场（美股/港股/A 股/加密现货）可追溯 AI 投研与自动模拟交易（影子盘）工作台。",
    start_url: "/",
    display: "standalone",
    background_color: "#EAF3FC",
    theme_color: "#165EC4",
    lang: "zh-CN",
    icons: [
      {
        src: "/images/quantpilot-logo-mark.png",
        sizes: "192x192",
        type: "image/png",
      },
      {
        src: "/images/quantpilot-logo-mark.png",
        sizes: "512x512",
        type: "image/png",
      },
    ],
  };
}
