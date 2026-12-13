import React, { useEffect, useState } from "react";
import { X } from "lucide-react";
import { SHORTCUT_CHEATSHEET_GROUPS } from "@/lib/keyboardRegistry";

export interface ShortcutsModalProps {
  readonly open: boolean;
  readonly onClose: () => void;
}

export const ShortcutsModal: React.FC<ShortcutsModalProps> = ({ open, onClose }) => {
  const [rendered, setRendered] = useState(open);
  const [shown, setShown] = useState(false);

  useEffect(() => {
    if (open) {
      setRendered(true);
      const raf = requestAnimationFrame(() => setShown(true));
      return () => cancelAnimationFrame(raf);
    }
    setShown(false);
    const timer = setTimeout(() => setRendered(false), 190);
    return () => clearTimeout(timer);
  }, [open]);

  if (!rendered) return null;

  return (
    <div
      className={`modal-overlay ${shown ? "is-open" : ""}`}
      role="dialog"
      aria-modal="true"
      aria-label="键盘快捷键速查"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog">
        <div className="section-head" style={{ marginBottom: 16 }}>
          <h2 className="sheet-title">键盘快捷键速查</h2>
          <button type="button" className="icon-btn" aria-label="关闭" onClick={onClose}>
            <X size={16} strokeWidth={1.6} />
          </button>
        </div>

        {SHORTCUT_CHEATSHEET_GROUPS.map((group) => (
          <div key={group.group} style={{ marginBottom: 18 }}>
            <div className="insp-kicker">{group.group}</div>
            {group.items.map((item) => (
              <div key={item.desc} className="summary-row" style={{ padding: "8px 0" }}>
                <span className="summary-label">{item.desc}</span>
                <span style={{ display: "inline-flex", gap: 4 }}>
                  {item.keys.map((keyLabel) => (
                    <kbd key={keyLabel} className="kbd-hint">
                      {keyLabel}
                    </kbd>
                  ))}
                </span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
};
