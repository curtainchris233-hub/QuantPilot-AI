import {
  Activity,
  CandlestickChart,
  FileText,
  Home,
  Layers,
  Search,
  Settings2,
  Wallet,
} from "lucide-react";
import type { NavIconKey } from "@/lib/navigation";

export const NAV_ICON_MAP: Record<NavIconKey, typeof Home> = {
  home: Home,
  screener: Search,
  trend: CandlestickChart,
  quant: FileText,
  strategy: Layers,
  signals: Activity,
  trading: Wallet,
  settings: Settings2,
};
