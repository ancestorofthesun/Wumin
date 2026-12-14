import { useEffect, useState } from "react";
import type { EngineSnapshot } from "../engine/connection";
import { useEngine } from "../engine/EngineContext";
import { friendlyError } from "../engine/messages";
import { Seal } from "./Mark";

import { t } from "../i18n";

/** Shown inside the main window while the engine starts, or when it could not: never a blank window. */
export function BootScreen({ snapshot, overlay = false }: { snapshot: EngineSnapshot | null; overlay?: boolean }) {
  const { restart } = useEngine();
  const [slow, setSlow] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const failed = snapshot?.status === "failed";

  useEffect(() => {
    setSlow(false);
    if (failed) return;
    const tmp = setTimeout(() => setSlow(true), 10_000);
    return () => clearTimeout(tmp);
  }, [failed, snapshot?.attempt]);

  useEffect(() => {
    if (snapshot?.status !== "starting") setRetrying(false);
  }, [snapshot?.status]);

  if (failed) {
    const code = snapshot?.errorCode ?? "unexpected";
    const detail = [snapshot?.errorMessage, snapshot?.errorDetail, snapshot?.logPath && t("Log: {v}", { v: snapshot.logPath })]
      .filter(Boolean).join("\n\n");
    return (
      <div className={`boot${overlay ? " overlay" : ""}`}>
        <div className="boot-card glass" role="alert">
          <Seal size={44} />
          <h1>{overlay ? t("Wumin's engine stopped") : t("Wumin couldn't get ready")}</h1>
          {!(overlay && code === "engine_exited") && <p>{friendlyError(code, snapshot?.errorMessage ?? undefined)}</p>}
          {overlay && <p>{t("Everything in this window is kept. Restarting usually takes a few seconds.")}</p>}
          <button className="btn primary large" disabled={retrying}
                  onClick={() => { setRetrying(true); void restart(); }}>
            {retrying ? t("Restarting…") : overlay ? t("Restart engine") : t("Try again")}
          </button>
          {detail && (
            <details className="details">
              <summary>{t("Show details")}</summary>
              <pre>{`code: ${code}\n\n${detail}`}</pre>
            </details>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className={`boot${overlay ? " overlay" : ""}`} aria-busy="true">
      <div className={`boot-card${overlay ? " glass" : ""}`}>
        <Seal size={44} />
        <h1>{overlay ? t("Reconnecting to Wumin's engine") : t("Getting Wumin ready")}</h1>
        <div className="steps-line" role="progressbar" aria-label={t("Starting")}><i /></div>
        <p>{slow ? t("The first start can take a little longer. Wumin is preparing its engine.") : t("One moment.")}</p>
      </div>
    </div>
  );
}
