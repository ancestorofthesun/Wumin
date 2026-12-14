import { useEffect, useRef, useState } from "react";
import type { HistoryRecord } from "@contracts/engine-api";
import { EngineRequestError } from "../../engine/client";
import { fmtBytes } from "../../engine/downloads";
import { useEngine } from "../../engine/EngineContext";
import { useWorkspace, type ImportPurpose } from "../../workspace/WorkspaceContext";
import { Dialog } from "../controls";
import { useRecord } from "./ImageInfo";

import { t, tp } from "../../i18n";

const MAX_SIDE = 8192;
const SAFE_SIDE = 4096;

type Picked = { file: File; bitmap: ImageBitmap; width: number; height: number };

/**
 * Bring a picture from your computer into Wumin: for a reference, to fix an area, or just to keep. The browser
 * engine decodes it (PNG, JPEG, WebP, GIF, BMP, AVIF) and Wumin stores a PNG copy; your file is never changed or moved.
 */
export function ImportDialog({ purpose, onClose }: { purpose: ImportPurpose; onClose: () => void }) {
  const { client } = useEngine();
  const w = useWorkspace();
  const input = useRef<HTMLInputElement>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { input.current?.click(); }, []);
  const choose = async (f: File | undefined) => {
    setErr(null);
    setPicked(null);
    if (!f) return;
    if (!f.type.startsWith("image/") && !/\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(f.name)) {
      setErr(t("{name} isn't a picture Wumin can read. Use PNG, JPEG, WebP, GIF, BMP or AVIF.", { name: f.name }));
      return;
    }
    try {
      const bitmap = await createImageBitmap(f);
      setPicked({ file: f, bitmap, width: bitmap.width, height: bitmap.height });
    } catch {
      setErr(t("{name} couldn't be opened as a picture. It may be damaged or in a format this computer can't decode.", { name: f.name }));
    }
  };
  const tooBig = !!picked && Math.max(picked.width, picked.height) > MAX_SIDE;
  const doImport = async (scaleTo?: number) => {
    if (!client || !picked) return;
    setBusy(true);
    try {
      const s = scaleTo ? Math.min(1, scaleTo / Math.max(picked.width, picked.height)) : 1;
      const cw = Math.max(1, Math.round(picked.width * s));
      const ch = Math.max(1, Math.round(picked.height * s));
      const c = document.createElement("canvas");
      c.width = cw;
      c.height = ch;
      const ctx = c.getContext("2d")!;
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(picked.bitmap, 0, 0, cw, ch);
      const blob: Blob = await new Promise((res, rej) => c.toBlob((b) => (b ? res(b) : rej(new Error("encode"))), "image/png"));
      const b64 = await blobToB64(blob);
      const r = await client.importImage(b64, { name: picked.file.name, type: picked.file.type, bytes: picked.file.size,
        width: picked.width, height: picked.height, scaled: s < 1 });
      if (!r.created) w.toast(t("You imported this picture before; using that one."), "ok");
      w.afterImport(r.item.id, purpose);
      onClose();
    } catch (e) {
      setErr(e instanceof EngineRequestError ? e.friendly : t("The picture couldn't be imported."));
    } finally {
      setBusy(false);
    }
  };
  const title = purpose === "reference" ? t("Import a reference picture") : purpose === "inpaint" ? t("Import a picture to fix") : t("Import a picture");
  return (
    <Dialog title={title} onClose={onClose}
      footer={<>
        <button className="btn quiet" onClick={onClose}>{t("Cancel")}</button>
        <button className="btn" onClick={() => input.current?.click()}>{t("Choose another…")}</button>
        {picked && !tooBig && <button className="btn primary" disabled={busy} onClick={() => void doImport()}>{busy ? t("Importing…") : t("Import")}</button>}
        {picked && tooBig && <button className="btn primary" disabled={busy} onClick={() => void doImport(SAFE_SIDE)}>{busy ? t("Importing…") : t("Import a {SAFE_SIDE} px copy", { SAFE_SIDE })}</button>}
      </>}>
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp,image/gif,image/bmp,image/avif" hidden
             onChange={(e) => void choose(e.target.files?.[0])} aria-label={t("Choose a picture")} />
      {err && <p className="inline-error">{err}</p>}
      {!picked && !err && <p className="hint">{t("Choose a picture on your computer.")}</p>}
      {picked && (
        <div className="import-preview">
          <PreviewCanvas bitmap={picked.bitmap} />
          <dl className="ii-facts">
            <div className="wide"><dt>{t("File")}</dt><dd>{picked.file.name}</dd></div>
            <div><dt>{t("Size")}</dt><dd>{picked.width} × {picked.height}</dd></div>
            <div><dt>{t("On disk")}</dt><dd>{fmtBytes(picked.file.size)}</dd></div>
          </dl>
          {tooBig && <p className="note">{t("This picture is larger than Wumin works with ({MAX_SIDE} px on the long side). It can import a copy scaled to {SAFE_SIDE} px; your file stays as it is.", { MAX_SIDE, SAFE_SIDE })}</p>}
          <p className="hint">{t("Wumin keeps a copy in your gallery, marked “Imported”. Your original file isn't changed or moved.")}</p>
        </div>
      )}
    </Dialog>
  );
}

function PreviewCanvas({ bitmap }: { bitmap: ImageBitmap }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const s = Math.min(1, 360 / Math.max(bitmap.width, bitmap.height));
    c.width = Math.round(bitmap.width * s);
    c.height = Math.round(bitmap.height * s);
    c.getContext("2d")!.drawImage(bitmap, 0, 0, c.width, c.height);
  }, [bitmap]);
  return <canvas ref={ref} className="import-canvas" />;
}

async function blobToB64(b: Blob): Promise<string> {
  const buf = new Uint8Array(await b.arrayBuffer());
  let s = "";
  for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return btoa(s);
}

/** Delete one image, saying exactly what goes and what stays. */
export function DeleteDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { client } = useEngine();
  const w = useWorkspace();
  const { rec } = useRecord(id);
  const [deps, setDeps] = useState<Array<{ id: string; kind: string; description: string | null }> | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    client?.dependents(id).then((r) => setDeps(r.dependents)).catch(() => setDeps([]));
  }, [client, id]);
  const del = async () => {
    if (!client) return;
    setBusy(true);
    try {
      await client.deleteHistory(id, !!deps?.length);
      w.forgetDeleted(id);
      w.toast(t("Image deleted."), "ok");
      onClose();
    } catch (e) {
      setErr(e instanceof EngineRequestError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };
  const isImport = (rec as HistoryRecord | null)?.kind === "import";
  const hasMask = (rec?.settings as { mode?: string } | undefined)?.mode === "inpaint";
  return (
    <Dialog title={t("Delete this image?")} onClose={onClose}
      footer={<>
        <button className="btn quiet" onClick={onClose} data-autofocus>{t("Keep it")}</button>
        <button className="btn danger" disabled={busy || deps === null} onClick={() => void del()}>{busy ? t("Deleting…") : t("Delete")}</button>
      </>}>
      {client && <img className="delete-thumb" src={client.imageUrl(id)} alt="" />}
      <p>{isImport
        ? (hasMask ? t("This removes Wumin's copy of the imported picture and its saved details, including the area mask you painted, from your gallery and from Wumin's folder. It can't be undone.")
                   : t("This removes Wumin's copy of the imported picture and its saved details from your gallery and from Wumin's folder. It can't be undone."))
        : (hasMask ? t("This removes the image and its saved details, including the area mask you painted, from your gallery and from Wumin's folder. It can't be undone.")
                   : t("This removes the image and its saved details from your gallery and from Wumin's folder. It can't be undone."))}</p>
      {isImport && <p className="hint">{t("Your original file on your computer isn't touched.")}</p>}
      {deps && deps.length > 0 && (
        <p className="note">{tp(deps.length, "{n} other image was made from this one ({kinds}). It stays, but will no longer link back to this image.",
          "{n} other images were made from this one ({kinds}). They stay, but will no longer link back to this image.",
          { kinds: deps.map((d) => d.kind === "upscale" ? t("an upscale") : d.kind === "inpaint" ? t("a repaint") : d.kind === "img2img" ? t("a variation") : t("an image")).join(", ") })}</p>
      )}
      {err && <p className="inline-error">{err}</p>}
    </Dialog>
  );
}
