import {
  BarChart3,
  Bell,
  CandlestickChart,
  FileText,
  FlaskConical,
  Home,
  Layers,
  Settings,
} from "lucide-react";
import type { NavIconKey } from "@/lib/navigation";

export const NAV_ICON_MAP: Record<NavIconKey, typeof Home> = {
  home: Home,
  screener: BarChart3,
  trend: CandlestickChart,
  quant: FileText,
  strategy: FlaskConical,
  signals: Bell,
  trading: Layers,
  settings: Settings,
};
