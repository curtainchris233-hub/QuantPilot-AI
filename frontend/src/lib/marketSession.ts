/**
 * Tri-Market + Crypto Trading Session & Live Open/Close Clock Utility.
 *
 * Prefers authoritative backend `exchange_calendars` sessions (`XNYS`, `XHKG`, `XSHG`
 * holidays, Black Friday early closes, HK/CN lunch breaks, and `CRYPTO` 7×24h) when
 * loaded, with an `Intl.DateTimeFormat` IANA timezone fallback before pulse hydration.
 */

import type { MarketSession } from "@/lib/api";

export type MarketCode = "US" | "HK" | "CN" | "CRYPTO";

export type SessionPhase =
  | "REGULAR"
  | "OPEN_24X7"
  | "PRE_MARKET"
  | "AFTER_HOURS"
  | "LUNCH_BREAK"
  | "HOLIDAY_CLOSED"
  | "CLOSED";

export type MarketSessionClock = {
  code: MarketCode;
  label: string;
  phase: SessionPhase;
  phaseLabel: string;
  countdownText: string;
  localTime: string;
  isOpen: boolean;
  isEarlyClose?: boolean;
  tone: "positive" | "accent" | "caution" | "neutral";
};

type TzParts = {
  weekday: number; // 0=Sun..6=Sat
  hour: number;
  minute: number;
  second: number;
};

const WEEKDAY_MAP: Record<string, number> = {
  Sun: 0,
  Mon: 1,
  Tue: 2,
  Wed: 3,
  Thu: 4,
  Fri: 5,
  Sat: 6,
};

function getTzParts(now: Date, timeZone: string): TzParts {
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone,
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
  const parts = fmt.formatToParts(now);
  const byType = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return {
    weekday: WEEKDAY_MAP[byType.weekday] ?? 1,
    hour: Number(byType.hour || 0),
    minute: Number(byType.minute || 0),
    second: Number(byType.second || 0),
  };
}

function fmtMinutesCountdown(totalMinutes: number): string {
  const m = Math.max(1, Math.round(totalMinutes));
  const days = Math.floor(m / 1440);
  const hours = Math.floor((m % 1440) / 60);
  const mins = m % 60;
  if (days > 0) return `${days}天 ${hours}h`;
  if (hours > 0) return `${hours}h ${String(mins).padStart(2, "0")}m`;
  return `${mins}m`;
}

function minutesUntilNextWeekdayOpen(
  weekday: number,
  nowMin: number,
  openMin: number,
): number {
  if (weekday >= 1 && weekday <= 5 && nowMin < openMin) {
    return openMin - nowMin;
  }
  let daysAhead = 1;
  if (weekday === 5) daysAhead = 3;
  else if (weekday === 6) daysAhead = 2;
  else if (weekday === 0) daysAhead = 1;
  return daysAhead * 1440 - nowMin + openMin;
}

export function getMarketSessionClock(
  code: MarketCode,
  now: Date = new Date(),
): MarketSessionClock {
  if (code === "CRYPTO") {
    const p = getTzParts(now, "UTC");
    const localTime = `${String(p.hour).padStart(2, "0")}:${String(p.minute).padStart(2, "0")} UTC`;
    return {
      code: "CRYPTO",
      label: "加密",
      phase: "OPEN_24X7",
      phaseLabel: "7×24h 连续",
      countdownText: "全年无休",
      localTime,
      isOpen: true,
      tone: "positive",
    };
  }

  const tz =
    code === "US"
      ? "America/New_York"
      : code === "HK"
        ? "Asia/Hong_Kong"
        : "Asia/Shanghai";
  const label = code === "US" ? "美股" : code === "HK" ? "港股" : "A 股";
  const p = getTzParts(now, tz);
  const nowMin = p.hour * 60 + p.minute + p.second / 60;
  const localTime = `${String(p.hour).padStart(2, "0")}:${String(p.minute).padStart(2, "0")}`;
  const isWeekend = p.weekday === 0 || p.weekday === 6;

  if (code === "US") {
    const preOpen = 4 * 60;
    const regOpen = 9 * 60 + 30;
    const regClose = 16 * 60;
    const afterClose = 20 * 60;

    if (!isWeekend && nowMin >= regOpen && nowMin < regClose) {
      return {
        code,
        label,
        phase: "REGULAR",
        phaseLabel: "交易中",
        countdownText: `距收盘 ${fmtMinutesCountdown(regClose - nowMin)}`,
        localTime,
        isOpen: true,
        tone: "positive",
      };
    }
    if (!isWeekend && nowMin >= preOpen && nowMin < regOpen) {
      return {
        code,
        label,
        phase: "PRE_MARKET",
        phaseLabel: "盘前",
        countdownText: `距开盘 ${fmtMinutesCountdown(regOpen - nowMin)}`,
        localTime,
        isOpen: false,
        tone: "accent",
      };
    }
    if (!isWeekend && nowMin >= regClose && nowMin < afterClose) {
      return {
        code,
        label,
        phase: "AFTER_HOURS",
        phaseLabel: "盘后",
        countdownText: `盘后余 ${fmtMinutesCountdown(afterClose - nowMin)}`,
        localTime,
        isOpen: false,
        tone: "caution",
      };
    }
    return {
      code,
      label,
      phase: "CLOSED",
      phaseLabel: "已休市",
      countdownText: `距开盘 ${fmtMinutesCountdown(minutesUntilNextWeekdayOpen(p.weekday, nowMin, regOpen))}`,
      localTime,
      isOpen: false,
      tone: "neutral",
    };
  }

  if (code === "HK") {
    const amOpen = 9 * 60 + 30;
    const amClose = 12 * 60;
    const pmOpen = 13 * 60;
    const pmClose = 16 * 60;

    if (!isWeekend && nowMin >= amOpen && nowMin < amClose) {
      return {
        code,
        label,
        phase: "REGULAR",
        phaseLabel: "早盘中",
        countdownText: `距午休 ${fmtMinutesCountdown(amClose - nowMin)}`,
        localTime,
        isOpen: true,
        tone: "positive",
      };
    }
    if (!isWeekend && nowMin >= amClose && nowMin < pmOpen) {
      return {
        code,
        label,
        phase: "LUNCH_BREAK",
        phaseLabel: "午间休市",
        countdownText: `距午盘 ${fmtMinutesCountdown(pmOpen - nowMin)}`,
        localTime,
        isOpen: false,
        tone: "caution",
      };
    }
    if (!isWeekend && nowMin >= pmOpen && nowMin < pmClose) {
      return {
        code,
        label,
        phase: "REGULAR",
        phaseLabel: "交易中",
        countdownText: `距收盘 ${fmtMinutesCountdown(pmClose - nowMin)}`,
        localTime,
        isOpen: true,
        tone: "positive",
      };
    }
    return {
      code,
      label,
      phase: "CLOSED",
      phaseLabel: "已休市",
      countdownText: `距开盘 ${fmtMinutesCountdown(minutesUntilNextWeekdayOpen(p.weekday, nowMin, amOpen))}`,
      localTime,
      isOpen: false,
      tone: "neutral",
    };
  }

  // CN (SSE / SZSE)
  const amOpen = 9 * 60 + 30;
  const amClose = 11 * 60 + 30;
  const pmOpen = 13 * 60;
  const pmClose = 15 * 60;

  if (!isWeekend && nowMin >= amOpen && nowMin < amClose) {
    return {
      code,
      label,
      phase: "REGULAR",
      phaseLabel: "早盘中",
      countdownText: `距午休 ${fmtMinutesCountdown(amClose - nowMin)}`,
      localTime,
      isOpen: true,
      tone: "positive",
    };
  }
  if (!isWeekend && nowMin >= amClose && nowMin < pmOpen) {
    return {
      code,
      label,
      phase: "LUNCH_BREAK",
      phaseLabel: "午间休市",
      countdownText: `距午盘 ${fmtMinutesCountdown(pmOpen - nowMin)}`,
      localTime,
      isOpen: false,
      tone: "caution",
    };
  }
  if (!isWeekend && nowMin >= pmOpen && nowMin < pmClose) {
    return {
      code,
      label,
      phase: "REGULAR",
      phaseLabel: "交易中",
      countdownText: `距收盘 ${fmtMinutesCountdown(pmClose - nowMin)}`,
      localTime,
      isOpen: true,
      tone: "positive",
    };
  }
  return {
    code,
    label,
    phase: "CLOSED",
    phaseLabel: "已休市",
    countdownText: `距开盘 ${fmtMinutesCountdown(minutesUntilNextWeekdayOpen(p.weekday, nowMin, amOpen))}`,
    localTime,
    isOpen: false,
    tone: "neutral",
  };
}

export function getAllMarketSessionClocks(now: Date = new Date()): MarketSessionClock[] {
  return [
    getMarketSessionClock("US", now),
    getMarketSessionClock("HK", now),
    getMarketSessionClock("CN", now),
    getMarketSessionClock("CRYPTO", now),
  ];
}

function mapBackendMarketToCode(market: string): MarketCode | null {
  const m = (market || "").toLowerCase();
  if (m === "us_equity" || m === "us") return "US";
  if (m === "hk_equity" || m === "hk") return "HK";
  if (m === "a_share" || m === "cn") return "CN";
  if (m === "crypto") return "CRYPTO";
  return null;
}

/**
 * Merge authoritative backend `exchange_calendars` sessions (`all_sessions` / `sessions`)
 * with client countdowns so holiday closures, early closes (e.g. Black Friday 13:00 ET),
 * lunch breaks, and Crypto 7×24h are always consistent with the backend (P0-06).
 */
export function mergeBackendAndClientSessionClocks(
  backendSessions?: MarketSession[] | null,
  now: Date = new Date(),
): MarketSessionClock[] {
  const fallbackList = getAllMarketSessionClocks(now);
  if (!backendSessions || backendSessions.length === 0) {
    return fallbackList;
  }

  const byCode = new Map<MarketCode, MarketSession>();
  for (const s of backendSessions) {
    const code = mapBackendMarketToCode(s.market);
    if (code) byCode.set(code, s);
  }

  return fallbackList.map((fb) => {
    const b = byCode.get(fb.code);
    if (!b) return fb;
    const st = String(b.status || "").toUpperCase();
    const isOpen = st === "OPEN" || st === "OPEN_24X7";
    const tone: MarketSessionClock["tone"] = isOpen
      ? "positive"
      : st === "PRE_MARKET"
        ? "accent"
        : st === "AFTER_HOURS" || st === "LUNCH_BREAK" || b.is_early_close
          ? "caution"
          : "neutral";
    const phase: SessionPhase =
      st === "OPEN"
        ? "REGULAR"
        : st === "OPEN_24X7"
          ? "OPEN_24X7"
          : st === "PRE_MARKET"
            ? "PRE_MARKET"
            : st === "AFTER_HOURS"
              ? "AFTER_HOURS"
              : st === "LUNCH_BREAK"
                ? "LUNCH_BREAK"
                : st === "HOLIDAY_CLOSED"
                  ? "HOLIDAY_CLOSED"
                  : "CLOSED";

    let countdownText = fb.countdownText;
    if (fb.code === "CRYPTO" || st === "OPEN_24X7") {
      countdownText = "全年无休";
    } else if (st === "HOLIDAY_CLOSED") {
      countdownText = b.session_note_zh || "节假日休市";
    } else if (b.is_early_close && b.regular_close_hhmm) {
      countdownText = `提前收盘 ${b.regular_close_hhmm}`;
    } else if (st === "CLOSED" && fb.isOpen) {
      // Client naive clock thought market was open, but exchange_calendars knows it's a holiday/early close!
      countdownText = b.session_note_zh || b.local_time || "休市中";
    }

    const normalizedLabel =
      phase === "CLOSED"
        ? "已休市"
        : phase === "HOLIDAY_CLOSED"
          ? "节假日休市"
          : b.status_label || fb.phaseLabel;

    return {
      code: fb.code,
      label: b.label || fb.label,
      phase,
      phaseLabel: normalizedLabel,
      countdownText,
      localTime: b.local_time || fb.localTime,
      isOpen,
      isEarlyClose: Boolean(b.is_early_close),
      tone,
    };
  });
}

