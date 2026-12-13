import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useWorkbench, type MarketColorConvention, type UiDensity } from "@/lib/workbenchContext";
import { SegmentedControl } from "./SegmentedControl";

export interface DisplayPrefsPopoverProps {
  readonly open: boolean;
  readonly anchorEl: HTMLElement | null;
  readonly onClose: () => void;
}

const COLOR_OPTIONS: ReadonlyArray<{ value: MarketColorConvention; label: string }> = [
  { value: "us", label: "美股绿涨红跌" },
  { value: "cn", label: "A股红涨绿跌" },
];

const DENSITY_OPTIONS: ReadonlyArray<{ value: UiDensity; label: string }> = [
  { value: "standard", label: "标准" },
  { value: "compact", label: "紧凑" },
];

export const DisplayPrefsPopover: React.FC<DisplayPrefsPopoverProps> = ({
  open,
  anchorEl,
  onClose,
}) => {
  const {
    marketColors,
    setMarketColors,
    density,
    setDensity,
    savedPresets,
    saveCurrentAsPreset,
    applyPreset,
    setShortcutsOpen,
  } = useWorkbench();

  const hostRef = useRef<HTMLDivElement | null>(null);
  const [rendered, setRendered] = useState(open);
  const [visible, setVisible] = useState(false);
  const [coords, setCoords] = useState<{ left: number; top: number; origin: string }>({
    left: 16,
    top: 58,
    origin: "top right",
  });

  useEffect(() => {
    if (open) {
      setRendered(true);
      const raf = requestAnimationFrame(() => setVisible(true));
      return () => cancelAnimationFrame(raf);
    }
    setVisible(false);
    const timer = setTimeout(() => setRendered(false), 145);
    return () => clearTimeout(timer);
  }, [open]);

  // Compute origin-aware position directly anchored to trigger element
  useLayoutEffect(() => {
    if (!rendered || !anchorEl || !hostRef.current) return;
    const place = () => {
      const tr = anchorEl.getBoundingClientRect();
      const pr = hostRef.current?.getBoundingClientRect();
      if (!pr) return;
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const margin = 12;

      let left = tr.left + tr.width / 2 - pr.width / 2;
      left = Math.max(margin, Math.min(vw - pr.width - margin, left));

      let top = tr.bottom + 8;
      let flipped = false;
      if (top + pr.height > vh - margin && tr.top - pr.height - 8 > margin) {
        top = tr.top - pr.height - 8;
        flipped = true;
      }

      const originX = Math.max(14, Math.min(pr.width - 14, tr.left + tr.width / 2 - left));
      const originY = flipped ? pr.height : 0;

      setCoords({
        left: Math.round(left),
        top: Math.round(top),
        origin: `${Math.round(originX)}px ${Math.round(originY)}px`,
      });
    };

    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [rendered, anchorEl, savedPresets.length]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (hostRef.current?.contains(target)) return;
      if (anchorEl?.contains(target)) return;
      onClose();
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open, anchorEl, onClose]);

  if (!rendered) return null;

  return (
    <div
      ref={hostRef}
      role="dialog"
      aria-modal="false"
      aria-label="显示偏好与工作区预设"
      className={`popover-host ${visible ? "is-open" : "is-closing"}`}
      style={{
        left: `${coords.left}px`,
        top: `${coords.top}px`,
        transformOrigin: coords.origin,
      }}
    >
      <div className="pop-section">
        <div className="pop-title">行情涨跌配色</div>
        <SegmentedControl
          fullWidth
          ariaLabel="行情涨跌配色"
          options={COLOR_OPTIONS}
          value={marketColors}
          onChange={setMarketColors}
        />
      </div>

      <div className="pop-section">
        <div className="pop-title">列表信息密度</div>
        <SegmentedControl
          fullWidth
          ariaLabel="列表信息密度"
          options={DENSITY_OPTIONS}
          value={density}
          onChange={setDensity}
        />
      </div>

      <div className="pop-section">
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            marginBottom: 8,
          }}
        >
          <div className="pop-title" style={{ margin: 0 }}>
            工作区预设
          </div>
          <button
            type="button"
            className="text-link"
            style={{ fontSize: 11.5 }}
            onClick={() => saveCurrentAsPreset()}
          >
            + 存为预设
          </button>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          {savedPresets.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className="chip"
              onClick={() => {
                applyPreset(preset.id);
                onClose();
              }}
            >
              {preset.label}
            </button>
          ))}
        </div>
      </div>

      <div
        className="pop-section"
        style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}
      >
        <span style={{ fontSize: 12 }} className="txt-secondary">
          键盘快捷键速查
        </span>
        <button
          type="button"
          className="ghost-btn"
          onClick={() => {
            onClose();
            setShortcutsOpen(true);
          }}
        >
          查看
          <kbd className="kbd-hint" style={{ marginLeft: 4 }}>
            ?
          </kbd>
        </button>
      </div>
    </div>
  );
};
