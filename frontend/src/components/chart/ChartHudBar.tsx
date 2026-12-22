import React from "react";
import type { ChartHudSnapshot } from "./chartTypes";
import { isFiniteNum } from "./chartDataset";

function fmtHudPrice(val: number | null | undefined, cur: string): string {
  if (!isFiniteNum(val)) return "—";
  if (Math.abs(val) >= 1000) {
    return `${cur}${val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }
  return `${cur}${val.toFixed(2)}`;
}

function fmtHudVolume(vol: number | null | undefined): string {
  if (!isFiniteNum(vol)) return "—";
  if (vol >= 1e9) return `${(vol / 1e9).toFixed(2)}B`;
  if (vol >= 1e6) return `${(vol / 1e6).toFixed(2)}M`;
  if (vol >= 1e3) return `${(vol / 1e3).toFixed(1)}K`;
  return String(Math.round(vol));
}

export const ChartHudBar: React.FC<{
  tf: string;
  hud: ChartHudSnapshot | null;
  currencySymbol: string;
  avwapValue?: number | null;
  showAvwap?: boolean;
  showVp?: boolean;
  vpPocPrice?: number | null;
  controls?: React.ReactNode;
}> = ({ tf, hud, currencySymbol, avwapValue, showAvwap = false, showVp = false, vpPocPrice, controls }) => {
  const chgClass =
    !hud || hud.changePct === null
      ? "txt-muted"
      : hud.changePct > 0
        ? "txt-up"
        : hud.changePct < 0
          ? "txt-down"
          : "txt-muted";

  return (
    <div className="chart-hud chart-hud-split" aria-live="off">
      <div className="chart-hud-metrics">
        <span className="hud-tf-tag">{tf}</span>
        {!hud ? (
          <span className="txt-muted">等待本地已收盘 K 线…</span>
        ) : (
          <>
            <span className="txt-muted">{hud.dateLabel}</span>
            <span className="hud-kv">
              <span className="hud-lbl">O</span> <b>{fmtHudPrice(hud.open, currencySymbol)}</b>
            </span>
            <span className="hud-kv">
              <span className="hud-lbl">H</span> <b>{fmtHudPrice(hud.high, currencySymbol)}</b>
            </span>
            <span className="hud-kv">
              <span className="hud-lbl">L</span> <b>{fmtHudPrice(hud.low, currencySymbol)}</b>
            </span>
            <span className="hud-kv">
              <span className="hud-lbl">C</span> <b className={chgClass}>{fmtHudPrice(hud.close, currencySymbol)}</b>
            </span>
            {hud.changePct !== null ? (
              <span className={chgClass}>
                {hud.changePct > 0 ? "+" : ""}
                {hud.changePct.toFixed(2)}%
              </span>
            ) : null}
            <span className="hud-kv">
              <span className="hud-lbl">Vol</span> <b>{fmtHudVolume(hud.volume)}</b>
            </span>
            <span className="hud-ema">
              <i className="hud-dot hud-dot-ema" aria-hidden="true" />
              <span className="hud-lbl">EMA20</span>
              <b>{fmtHudPrice(hud.ema20, currencySymbol)}</b>
            </span>
            <span className="hud-sma">
              <i className="hud-dot hud-dot-sma" aria-hidden="true" />
              <span className="hud-lbl">SMA60</span>
              <b>{fmtHudPrice(hud.sma60, currencySymbol)}</b>
            </span>
            {showAvwap ? (
              <span className="hud-avwap">
                <i className="hud-dot hud-dot-avwap" aria-hidden="true" />
                <span className="hud-lbl">AVWAP</span>
                <b>{fmtHudPrice(avwapValue, currencySymbol)}</b>
              </span>
            ) : null}
            <span className="hud-kv">
              <span className="hud-lbl">RSI14</span> <b>{isFiniteNum(hud.rsi14) ? hud.rsi14.toFixed(1) : "—"}</b>
            </span>
            <span className="hud-kv">
              <span className="hud-lbl">ATR14</span> <b>{fmtHudPrice(hud.atr14, currencySymbol)}</b>
            </span>
            {showVp ? (
              <span
                className="hud-vp-pill"
                title="基于可见已收盘 K 线 OHLCV 柱内分桶近似估算，非交易所逐笔 L2 订单簿"
              >
                BAR_APPROXIMATION{isFiniteNum(vpPocPrice) ? ` · POC ${fmtHudPrice(vpPocPrice, currencySymbol)}` : ""}
              </span>
            ) : null}
          </>
        )}
      </div>
      {controls ? <div className="chart-overlay-tools">{controls}</div> : null}
    </div>
  );
};
