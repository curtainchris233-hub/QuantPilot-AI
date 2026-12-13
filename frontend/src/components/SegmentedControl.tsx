import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

export interface SegmentedOption<T extends string> {
  readonly value: T;
  readonly label: string;
  readonly title?: string;
}

export interface SegmentedControlProps<T extends string> {
  readonly options: ReadonlyArray<SegmentedOption<T>>;
  readonly value: T;
  readonly onChange: (value: T) => void;
  readonly fullWidth?: boolean;
  readonly ariaLabel?: string;
  readonly className?: string;
}

/**
 * Apple-style GPU sliding segmented control (`translateX` + `width` thumb).
 */
export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  fullWidth = false,
  ariaLabel,
  className = "",
}: SegmentedControlProps<T>) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const btnRefs = useRef<Map<string, HTMLButtonElement>>(new Map());
  const [thumb, setThumb] = useState<{ left: number; width: number }>({ left: 0, width: 0 });

  const syncThumb = useCallback(() => {
    const activeBtn = btnRefs.current.get(value);
    if (!activeBtn) return;
    const nextLeft = activeBtn.offsetLeft;
    const nextWidth = activeBtn.offsetWidth;
    if (nextWidth > 0) {
      setThumb((prev) =>
        prev.left === nextLeft && prev.width === nextWidth
          ? prev
          : { left: nextLeft, width: nextWidth },
      );
    }
  }, [value]);

  useLayoutEffect(() => {
    syncThumb();
  }, [syncThumb, options.length]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => syncThumb());
    ro.observe(el);
    return () => ro.disconnect();
  }, [syncThumb]);

  return (
    <div
      ref={containerRef}
      role="tablist"
      aria-label={ariaLabel}
      className={`segmented ${fullWidth ? "segmented-full" : ""} ${className}`.trim()}
    >
      <span
        className="seg-thumb"
        aria-hidden="true"
        style={{
          width: thumb.width > 0 ? `${thumb.width}px` : undefined,
          transform: `translateX(${thumb.left}px)`,
          opacity: thumb.width > 0 ? 1 : 0,
        }}
      />
      {options.map((opt) => {
        const isActive = opt.value === value;
        return (
          <button
            key={opt.value}
            ref={(node) => {
              if (node) btnRefs.current.set(opt.value, node);
              else btnRefs.current.delete(opt.value);
            }}
            type="button"
            role="tab"
            aria-selected={isActive}
            title={opt.title}
            className={`seg-btn ${isActive ? "active" : ""}`}
            onClick={() => onChange(opt.value)}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
