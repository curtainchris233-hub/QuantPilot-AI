import React, { useEffect, useLayoutEffect, useRef, useState } from "react";

// ============================================================================
// Origin-Aware Floating Popover (anchored to trigger via transform-origin)
// ============================================================================

export const OriginAwarePopover: React.FC<{
  readonly open: boolean;
  readonly anchorEl: HTMLElement | null;
  readonly ariaLabel: string;
  readonly onClose: () => void;
  readonly children: React.ReactNode;
}> = ({ open, anchorEl, ariaLabel, onClose, children }) => {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [rendered, setRendered] = useState(open);
  const [visible, setVisible] = useState(false);
  const [coords, setCoords] = useState<{ left: number; top: number; origin: string }>({
    left: 20,
    top: 100,
    origin: "top left",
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
  }, [rendered, anchorEl, children]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (hostRef.current?.contains(target)) return;
      if (anchorEl?.contains(target)) return;
      onClose();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, anchorEl, onClose]);

  if (!rendered) return null;

  return (
    <div
      ref={hostRef}
      role="dialog"
      aria-modal="false"
      aria-label={ariaLabel}
      className={`popover-host ${visible ? "is-open" : "is-closing"}`}
      style={{
        left: `${coords.left}px`,
        top: `${coords.top}px`,
        transformOrigin: coords.origin,
      }}
    >
      {children}
    </div>
  );
};
