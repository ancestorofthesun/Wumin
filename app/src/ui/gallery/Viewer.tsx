import { useEffect } from "react";
import { createPortal } from "react-dom";
import { useEngine } from "../../engine/EngineContext";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { IconButton, overlayRoot } from "../controls";
import { ZoomImage } from "../ZoomImage";
import { ImageInfo } from "./ImageInfo";

import { t } from "../../i18n";

/** An image at full size, over everything. The workspace underneath keeps its state. */
export function Viewer() {
  const w = useWorkspace();
  const { client } = useEngine();
  const v = w.viewer;
  useEffect(() => {
    if (!v) return;
    const key = (e: KeyboardEvent) => {
      if (document.querySelector(".dialog")) return;
      if (e.key === "Escape") w.closeViewer();
      else if (e.key === "ArrowRight") w.setViewerIndex(v.index + 1);
      else if (e.key === "ArrowLeft") w.setViewerIndex(v.index - 1);
      else if (e.key.toLowerCase() === "i") w.toggleViewerInfo();
      else return;
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [v, w]);
  if (!v || !client) return null;
  const item = v.items[v.index];
  if (!item) return null;
  return createPortal(
    <div className={`viewer${v.showInfo ? " with-info" : ""}`} role="dialog" aria-modal="true" aria-label={t("Image viewer")}>
      <div className="viewer-stage" onMouseDown={(e) => { if (e.target === e.currentTarget) w.closeViewer(); }}>
        <ZoomImage key={item.id} src={client.imageUrl(item.id)} alt={item.description ?? ""} className="viewer-zoom" />
        <button className="nav prev" aria-label={t("Previous image")} disabled={v.index === 0} onClick={() => w.setViewerIndex(v.index - 1)}>
          <svg viewBox="0 0 16 16"><path d="M10 3L5 8l5 5" /></svg>
        </button>
        <button className="nav next" aria-label={t("Next image")} disabled={v.index >= v.items.length - 1} onClick={() => w.setViewerIndex(v.index + 1)}>
          <svg viewBox="0 0 16 16"><path d="M6 3l5 5-5 5" /></svg>
        </button>
        <div className="viewer-bar glass-strong">
          <span className="hint">{t("{i} of {n}", { i: v.index + 1, n: v.items.length })}</span>
          <IconButton label={v.showInfo ? t("Hide details (I)") : t("Show details (I)")} active={v.showInfo} onClick={w.toggleViewerInfo}>
            <circle cx="8" cy="8" r="5.5" /><path d="M8 7.2v3.6M8 5.2v.1" />
          </IconButton>
          <IconButton label={t("Close (Esc)")} onClick={w.closeViewer}><path d="M4 4l8 8M12 4l-8 8" /></IconButton>
        </div>
      </div>
      {v.showInfo && (
        <aside className="viewer-info glass-strong">
          <ImageInfo id={item.id} />
        </aside>
      )}
    </div>,
    overlayRoot(),
  );
}
