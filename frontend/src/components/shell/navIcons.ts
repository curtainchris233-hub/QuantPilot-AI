import {
  BookOpenText,
  CircleAlert,
  Compass,
  FlaskConical,
  Home,
  Settings2,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import type { NavIconKey } from "@/lib/navigation";

export const NAV_ICON_MAP: Record<NavIconKey, typeof Home> = {
  home: Home,
  screener: Compass,
  trend: TrendingUp,
  quant: Sparkles,
  research: BookOpenText,
  strategy: FlaskConical,
  signals: CircleAlert,
  shadow: ShieldCheck,
  settings: Settings2,
};
