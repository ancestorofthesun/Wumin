import { useEffect, useState } from "react";
import type { InspectedFile, ModelKind } from "@contracts/engine-api";
import { isTauri } from "@tauri-apps/api/core";
import { EngineRequestError } from "../../engine/client";
import { fmtBytes } from "../../engine/downloads";
import { useEngine } from "../../engine/EngineContext";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Check, Dialog, Select } from "../controls";

import { t, tp } from "../../i18n";

const IMAGE_EXT = /\.(png|jpe?g|webp|gif|bmp|avif)$/i;

/**
 * Files dragged onto the window. Tauri hands over real file paths (a web page never could); Wumin's engine only
 * reads them. Dropping onto the Models or LoRAs section of the Library says what you meant; Wumin still checks.
 */
export function DropLayer() {
  const w = useWorkspace();
  const [over, setOver] = useState<null | "checkpoint" | "lora" | "any">(null);
  useEffect(() => {
    const zoneAt = (x: number, y: number): "checkpoint" | "lora" | null => {
      const el = document.elementFromPoint(x / (window.devicePixelRatio || 1), y / (window.devicePixelRatio || 1));
      const z = el?.closest("[data-drop-kind]")?.getAttribute("data-drop-kind");
      return z === "checkpoint" || z === "lora" ? z : null;
    };
    const handle = (paths: string[], hint: "checkpoint" | "lora" | null) => {
      const models = paths.filter((p) => !IMAGE_EXT.test(p));
      if (paths.length && !models.length) {
        w.toast(t("To bring in a picture, use “Import picture” in the Gallery or the reference area."), "bad");
        return;
      }
      if (models.length) w.setInstallDrop({ paths: models, hint });
    };
    // test hook for the browser UI tests (no Tauri there): the same path as a real drop
    (window as unknown as { __wuminDrop?: typeof handle }).__wuminDrop = handle;
    if (!isTauri()) return;
    let off: (() => void) | undefined;
    let alive = true;
    import("@tauri-apps/api/webview").then(({ getCurrentWebview }) =>
      getCurrentWebview().onDragDropEvent((ev) => {
        const p = ev.payload;
        if (p.type === "over" || p.type === "enter") setOver(zoneAt(p.position.x, p.position.y) ?? "any");
        else if (p.type === "leave") setOver(null);
        else if (p.type === "drop") {
          setOver(null);
          handle(p.paths, zoneAt(p.position.x, p.position.y));
        }
      })).then((u) => (alive ? (off = u) : u())).catch(() => {});
    return () => { alive = false; off?.(); };
  }, [w]);
  if (!over) return null;
  return (
    <div className="drop-layer" aria-hidden>
      <div className="drop-card glass-strong">
        <b>{over === "lora" ? t("Drop to install as LoRAs") : over === "checkpoint" ? t("Drop to install as image models") : t("Drop to install")}</b>
        <span>{t("Wumin checks each file and asks before copying anything into Forge's folders.")}</span>
      </div>
    </div>
  );
}

const KIND_OPTS = (): Array<{ value: ModelKind; label: string }> => ([
  { value: "checkpoint", label: t("Image model (checkpoint)") }, { value: "lora", label: t("LoRA") }, { value: "vae", label: t("VAE") },
  { value: "text_encoder", label: t("Text encoder") }, { value: "upscaler", label: t("Upscaler") },
]);

export function InstallDialog({ paths, hint, onClose }: { paths: string[]; hint: "checkpoint" | "lora" | null; onClose: () => void }) {
  const { client, downloads } = useEngine();
  const w = useWorkspace();
  const [files, setFiles] = useState<InspectedFile[] | null>(null);
  const [kinds, setKinds] = useState<Record<string, ModelKind | null>>({});
  const [skip, setSkip] = useState<Record<string, boolean>>({});
  const [delOrig, setDelOrig] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!client) return;
    client.inspectFiles(paths).then((r) => {
      setFiles(r.files);
      const k: Record<string, ModelKind | null> = {};
      for (const f of r.files) {
        const detected = f.kind && f.kind !== "unknown" ? f.kind : null;
        k[f.path ?? f.name] = f.status === "choose_kind" ? (detected ?? hint) : detected;
      }
      setKinds(k);
    }).catch((e) => setErr(e instanceof EngineRequestError ? e.friendly : String(e)));
  }, [client, paths, hint]);
  const installable = (files ?? []).filter((f) => (f.status === "ok" || f.status === "choose_kind") && !skip[f.path ?? f.name]);
  const ready = installable.length > 0 && installable.every((f) => kinds[f.path ?? f.name]);
  const install = async () => {
    if (!client) return;
    setBusy(true);
    let n = 0;
    for (const f of installable) {
      try {
        downloads.apply(await client.startDownload({ source: "local", path: f.path, kind: kinds[f.path ?? f.name], delete_original: delOrig }));
        n += 1;
      } catch (e) {
        w.toast(t("{name}: {v}", { name: f.name, v: e instanceof EngineRequestError ? e.friendly : String(e) }), "bad");
      }
    }
    setBusy(false);
    if (n) {
      w.toast(tp(n, "Installing {n} file.", "Installing {n} files."), "ok");
      w.setView("library");
      w.setLibraryTab("downloads");
    }
    onClose();
  };
  return (
    <Dialog title={t("Install dropped files")} onClose={onClose} wide className="install-dialog"
      footer={<>
        <button className="btn quiet" onClick={onClose}>{t("Cancel")}</button>
        <button className="btn primary" disabled={!ready || busy} onClick={() => void install()}>
          {busy ? t("Starting…") : (installable.length ? t("Install {n}", { n: installable.length }) : t("Install"))}</button>
      </>}>
      {err && <p className="inline-error">{err}</p>}
      {!files && !err && <div className="info-loading" aria-busy="true" />}
      {files && (
        <>
          <ul className="install-list">
            {files.map((f) => {
              const key = f.path ?? f.name;
              const kind = kinds[key];
              const off = f.status !== "ok" && f.status !== "choose_kind";
              return (
                <li key={key} className={`inst inst-${f.status}`}>
                  <div className="inst-head">
                    <b>{f.name}</b>
                    <span className="hint">{fmtBytes(f.bytes ?? null)}{f.architecture_label && f.architecture !== "unknown" ? ` · ${f.architecture_label}` : ""}</span>
                  </div>
                  {off ? (
                    <p className={f.status === "already_installed" ? "hint" : "inline-error"}>{f.error ?? t("Wumin can't install this file.")}</p>
                  ) : (
                    <>
                      <div className="inst-row">
                        <span className="label">{t("Install as")}</span>
                        <Select label={t("Kind of {name}", { name: f.name })} value={kind ?? null} placeholder={t("Choose what this is")}
                                options={KIND_OPTS()} onChange={(v) => setKinds((k) => ({ ...k, [key]: v as ModelKind }))} />
                        {f.status === "ok" && <span className="hint">{t("Recognised from the file ({evidence})", { evidence: f.evidence })}</span>}
                        {f.status === "choose_kind" && <span className="note">{t("Wumin can't confirm what this file is; choose its kind.")}</span>}
                        <label className="inst-skip"><input type="checkbox" checked={!!skip[key]} onChange={(e) => setSkip((s) => ({ ...s, [key]: e.target.checked }))} /> {" "}{t("Skip")}</label>
                      </div>
                      {hint && f.kind && f.kind !== "unknown" && f.kind !== hint && f.status === "ok" && (
                        <p className="hint">{hint === "lora" ? t("You dropped it on LoRAs, but it's an image model; it goes to the right folder.") : f.kind === "lora" ? t("You dropped it on Models, but it's a LoRA; it goes to the right folder.") : t("This file is a different kind than where you dropped it; it goes to the right folder.")}</p>
                      )}
                      {f.name_taken && <p className="hint">{t("A file with this name is already installed. If it's the same file nothing is copied; if it's different, this one gets a new name.")}</p>}
                      {f.enough_space === false && <p className="inline-error">{t("Not enough free disk space for this file.")}</p>}
                      {f.fit && <p className={`fit fit-${f.fit.level}`}>{f.fit.label}</p>}
                      {(f.notes ?? []).map((n) => <p key={n} className="hint">{n}</p>)}
                    </>
                  )}
                </li>
              );
            })}
          </ul>
          <Check checked={delOrig} onChange={setDelOrig} title={t("Delete my original files after they're installed")}>
            
            {t("Off by default. Your files are copied, then deleted only if the copy succeeded.")}</Check>
          <p className="hint">{t("Wumin copies the files into Forge's folders, checks them, and never replaces a file that's already there. New models and LoRAs aren't switched on anywhere.")}</p>
        </>
      )}
    </Dialog>
  );
}
