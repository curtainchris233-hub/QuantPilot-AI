import { Pin, RotateCcw, X } from "lucide-react";
import { formatModShortcut } from "@/lib/keyboardRegistry";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function ResearchTabs({
  openSymbol,
  openTabs,
  closeResearchTab,
  reorderTabs,
  togglePinTab,
  showToast,
  symbol,
  draggingTabSym,
  setDraggingTabSym,
  dragOverTabSym,
  setDragOverTabSym,
  handleReopenClosedTab,
  lastClosedSym,
}: ResearchWorkspace["tabs"]) {
  return (
    <div className="research-tab-strip" role="toolbar" aria-label="已打开研究标的标签">
      <div className="research-tabs-list" role="list" aria-label="研究标的标签列表">
        {openTabs.map((tab) => {
          const isActive = tab.symbol === symbol;
          const isPinned = Boolean(tab.pinned);
          const isDragging = draggingTabSym === tab.symbol;
          const isDragOver = dragOverTabSym === tab.symbol && draggingTabSym !== tab.symbol;
          return (
            <div
              key={tab.symbol}
              role="listitem"
              draggable
              className={`research-tab ${isActive ? "is-active" : ""} ${isPinned ? "is-pinned" : ""} ${
                isDragging ? "is-dragging" : ""
              } ${isDragOver ? "is-drag-over" : ""}`}
              onContextMenu={(e) => {
                e.preventDefault();
                togglePinTab(tab.symbol);
                showToast(
                  isPinned
                    ? `已取消固定标签 ${tab.symbol}`
                    : `已固定标签 ${tab.symbol}（防 ${formatModShortcut("W")} 误关）`,
                  "neutral",
                );
              }}
              onDragStart={(e) => {
                setDraggingTabSym(tab.symbol);
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", tab.symbol);
              }}
              onDragOver={(e) => {
                e.preventDefault();
                e.dataTransfer.dropEffect = "move";
                if (dragOverTabSym !== tab.symbol) setDragOverTabSym(tab.symbol);
              }}
              onDragLeave={() => {
                if (dragOverTabSym === tab.symbol) setDragOverTabSym(null);
              }}
              onDrop={(e) => {
                e.preventDefault();
                const fromSym = e.dataTransfer.getData("text/plain") || draggingTabSym;
                if (fromSym && fromSym !== tab.symbol) {
                  reorderTabs(fromSym, tab.symbol);
                }
                setDraggingTabSym(null);
                setDragOverTabSym(null);
              }}
              onDragEnd={() => {
                setDraggingTabSym(null);
                setDragOverTabSym(null);
              }}
            >
              <button
                type="button"
                className={`research-tab-pin ${isPinned ? "is-pinned" : ""}`}
                aria-label={isPinned ? `取消固定 ${tab.symbol}` : `固定 ${tab.symbol}`}
                aria-pressed={isPinned}
                title={isPinned ? "取消固定标签" : `固定标签（置左且防 ${formatModShortcut("W")} 误关）`}
                onClick={() => {
                  togglePinTab(tab.symbol);
                  showToast(
                    isPinned
                      ? `已取消固定标签 ${tab.symbol}`
                      : `已固定标签 ${tab.symbol}（防 ${formatModShortcut("W")} 误关）`,
                    "neutral",
                  );
                }}
              >
                <Pin size={10} strokeWidth={1.8} aria-hidden="true" />
              </button>
              <button
                type="button"
                className="research-tab-main"
                aria-current={isActive ? "page" : undefined}
                title={
                  isPinned
                    ? `${tab.symbol}（已固定，受 ${formatModShortcut("W")} 关闭保护；右键可取消固定，拖拽可重排）`
                    : `${tab.symbol}（拖拽重排，右键或点击图钉固定，${formatModShortcut("W")} 关闭）`
                }
                onClick={() => openSymbol(tab.symbol)}
              >
                <span className="research-tab-sym tabular">{tab.symbol}</span>
              </button>
              {!isPinned && openTabs.length > 1 ? (
                <button
                  type="button"
                  className="research-tab-close"
                  aria-label={`关闭标签 ${tab.symbol}`}
                  title={`关闭标签 (${formatModShortcut("W")})`}
                  onClick={() => {
                    closeResearchTab(tab.symbol);
                  }}
                >
                  <X size={10.5} strokeWidth={1.8} aria-hidden="true" />
                </button>
              ) : null}
            </div>
          );
        })}
      </div>

      <button
        type="button"
        className={`research-tab-reopen ${lastClosedSym ? "" : "is-empty"}`}
        disabled={!lastClosedSym}
        title={
          lastClosedSym
            ? `重新打开最近关闭的 ${lastClosedSym} (${formatModShortcut("Shift+T")})`
            : `关闭标签后可按 ${formatModShortcut("Shift+T")} 快速恢复，右键标签可固定`
        }
        onClick={handleReopenClosedTab}
      >
        <RotateCcw size={10.5} strokeWidth={1.7} aria-hidden="true" />
        <span>{lastClosedSym ? `恢复 ${lastClosedSym}` : "恢复标签"}</span>
        <kbd className="research-tab-kbd" aria-hidden="true">{formatModShortcut("Shift+T")}</kbd>
      </button>
    </div>
  );
}
