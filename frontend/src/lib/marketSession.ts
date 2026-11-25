/**
 * Pure client-side Tri-Market Trading Session & Live Open/Close Countdown Utility.
 *
 * Computes accurate NYSE/Nasdaq (US), HKEX (HK), and SSE/SZSE (A-Share)
 * market phase + countdown to next open/close using `Intl.DateTimeFormat` IANA timezones
 * (handles US DST automatically with zero external dependencies).
 */

export type MarketCode = "US" | "HK" | "CN";

export type SessionPhase =
  | "REGULAR"
  | "PRE_MARKET"
  | "AFTER_HOURS"
  | "LUNCH_BREAK"
  | "CLOSED";

export type MarketSessionClock = {
  code: MarketCode;
  label: string;
  phase: SessionPhase;
  phaseLabel: string;
  countdownText: string;
  localTime: string;
  isOpen: boolean;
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
  // If weekday is Mon-Fri and before open -> today
  if (weekday >= 1 && weekday <= 5 && nowMin < openMin) {
    return openMin - nowMin;
  }
  // Days until next weekday (Mon=1)
  let daysAhead = 1;
  if (weekday === 5) daysAhead = 3; // Fri -> Mon
  else if (weekday === 6) daysAhead = 2; // Sat -> Mon
  else if (weekday === 0) daysAhead = 1; // Sun -> Mon
  return daysAhead * 1440 - nowMin + openMin;
}

export function getMarketSessionClock(
  code: MarketCode,
  now: Date = new Date(),
): MarketSessionClock {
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
      phaseLabel: isWeekend ? "周末休市" : "已休市",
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
      phaseLabel: isWeekend ? "周末休市" : "已休市",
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
    phaseLabel: isWeekend ? "周末休市" : "已休市",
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
  ];
}
