import { useCallback, useEffect, useRef, useState } from "react";
import type { CommunityImage, PostMeta, ResolvedResource } from "@contracts/engine-api";
import { EngineRequestError } from "../../engine/client";
import { fmtBytes } from "../../engine/downloads";
import { useEngine } from "../../engine/EngineContext";
import { aspectOf, type Draft } from "../../workspace/draft";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Dialog, Segmented } from "../controls";
import { DownloadDialog } from "./Discover";
import { archLabel } from "./Library";

import { t, tp } from "../../i18n";

type Sort = "reactions" | "newest";

/** Pictures people posted with a version, as on Civitai: open one to see how it was made and get what it used. */
export function CommunityImages({ versionId }: { versionId: string }) {
  const { client } = useEngine();
  const [sort, setSort] = useState<Sort>("reactions");
  const [items, setItems] = useState<CommunityImage[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [hidden, setHidden] = useState(0);
  const [nsfw, setNsfw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<CommunityImage | null>(null);
  const gen = useRef(0);

  const load = useCallback(async (more: boolean) => {
    if (!client) return;
    const my = ++gen.current;
    setLoading(true);
    setErr(null);
    try {
      const page = await client.civitaiImages(versionId, { sort, cursor: more ? cursor : null });
      if (my !== gen.current) return;
      setItems((cur) => (more ? [...cur, ...page.items.filter((i) => !cur.some((c) => c.id === i.id))] : page.items));
      setHidden((h) => (more ? h + page.hidden : page.hidden));
      setCursor(page.next_cursor);
      setNsfw(page.nsfw);
    } catch (e) {
      if (my === gen.current) setErr(e instanceof EngineRequestError ? e.friendly : String(e));
    } finally {
      if (my === gen.current) setLoading(false);
    }
  }, [client, versionId, sort, cursor]);

  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => { setItems([]); void loadRef.current(false); }, [versionId, sort, client]);

  return (
    <section className="community">
      <div className="community-head">
        <h3>{t("What people made with it")}</h3>
        <Segmented<Sort> label={t("Order")} value={sort} onChange={setSort}
          options={[{ value: "reactions", label: t("Most liked") }, { value: "newest", label: t("Newest") }]} />
      </div>
      {err && <p className="inline-error">{err}</p>}
      <div className="community-grid">
        {items.map((im) => (
          <button key={im.id} className="c-thumb" onClick={() => setOpen(im)} title={im.meta ? t("See how it was made") : t("No prompt shared")}>
            {client && <img src={client.previewUrl(im.thumb)} alt="" loading="lazy" decoding="async" draggable={false} />}
            {im.meta && <span className="c-tag">{t("Prompt")}</span>}
          </button>
        ))}
      </div>
      {!loading && !err && items.length === 0 && <p className="hint">{t("No pictures posted for this version yet.")}</p>}
      {hidden > 0 && <p className="hint">{nsfw ? tp(hidden, "{n} picture hidden (rating not recognised).", "{n} pictures hidden (rating not recognised).") : tp(hidden, "{n} picture hidden (NSFW; switch it on in Discover to see them).", "{n} pictures hidden (NSFW; switch it on in Discover to see them).")}</p>}
      {loading && <div className="info-loading" aria-busy="true" />}
      {!loading && cursor && items.length > 0 && (
        <div className="center"><button className="btn small" onClick={() => void load(true)}>{t("Show more")}</button></div>
      )}
      {open && <PostDialog image={open} onClose={() => setOpen(null)} />}
    </section>
  );
}

function fmtNum(n: number | null | undefined, digits = 2) {
  return n == null ? null : Number.isInteger(n) ? String(n) : n.toFixed(digits).replace(/0+$/, "").replace(/\.$/, "");
}

function Copyable({ label, text, mono }: { label: string; text: string; mono?: boolean }) {
  const w = useWorkspace();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      w.toast(t("{v} copied.", { v: label }), "ok");
    } catch {
      w.toast(t("Couldn't reach the clipboard."), "bad");
    }
  };
  return (
    <div className="pd-copy">
      <div className="pd-copy-head"><span className="label">{label}</span>
        <button className="btn small quiet" onClick={() => void copy()}>{t("Copy")}</button></div>
      <p className={mono ? "pd-text mono" : "pd-text"}>{text}</p>
    </div>
  );
}

/** One person's picture: how it was made, and every model and LoRA it used, each one gettable without leaving Wumin. */
function PostDialog({ image, onClose }: { image: CommunityImage; onClose: () => void }) {
  const { client } = useEngine();
  const w = useWorkspace();
  const m = image.meta;
  const [res, setRes] = useState<ResolvedResource[] | null>(null);
  const [resErr, setResErr] = useState<string | null>(null);
  const [plan, setPlan] = useState<{ body: Record<string, unknown>; vid: string } | null>(null);
  const [started, setStarted] = useState<Set<string>>(new Set());

  useEffect(() => {
    if (!client || !m || m.resources.length === 0) return;
    let alive = true;
    client.resolveResources(m.resources).then((r) => alive && setRes(r.resources))
      .catch((e) => alive && setResErr(e instanceof EngineRequestError ? e.friendly : String(e)));
    return () => { alive = false; };
  }, [client, m]);

  const applySettings = (meta: PostMeta) => {
    const fo = w.catalog?.forge_options;
    const patch: Partial<Draft> = { prompt: meta.prompt };
    const notes: string[] = [];
    if (meta.negative != null) Object.assign(patch, { negative: meta.negative, negativeInit: true });
    if (meta.seed != null && meta.seed >= 0) patch.seed = meta.seed;
    if (meta.steps != null && meta.steps >= 1 && meta.steps <= 150) patch.steps = meta.steps;
    if (meta.cfg != null && meta.cfg > 0 && meta.cfg <= 30) patch.cfg = meta.cfg;
    if (meta.sampler && fo) {
      // A1111 posts often name "DPM++ 2M Karras": a sampler with its scheduler folded in.
      const split = fo.schedulers.find((s) => meta.sampler!.endsWith(` ${s}`) && fo.samplers.includes(meta.sampler!.slice(0, -s.length - 1)));
      if (fo.samplers.includes(meta.sampler)) patch.sampler = meta.sampler;
      else if (split) { patch.sampler = meta.sampler.slice(0, -split.length - 1); patch.scheduler = split; }
      else notes.push(t("sampler “{sampler}” isn't in your Forge, so yours was kept", { sampler: meta.sampler }));
    }
    if (meta.scheduler && fo?.schedulers.includes(meta.scheduler)) patch.scheduler = meta.scheduler;
    if (meta.width && meta.height && meta.width >= 256 && meta.height >= 256 && meta.width <= 4096 && meta.height <= 4096) {
      const wd = Math.round(meta.width / 8) * 8, ht = Math.round(meta.height / 8) * 8;
      Object.assign(patch, { width: wd, height: ht, aspect: aspectOf(wd, ht) });
    }
    w.dispatch({ type: "set", patch });
    w.setView("create");
    onClose();
    const assistNote = w.draft.assist !== "off" ? " " + t("The assistant is on and may rewrite the prompt; set it to Off to use it exactly.") : "";
    w.toast(t("Prompt and settings copied into Create. Model and LoRAs weren't changed.{v}{assistNote}", { v: notes.length ? ` (${notes.join("; ")}.)` : "", assistNote }), "ok");
  };

  const addLora = (r: ResolvedResource) => {
    if (!r.lora_id) return;
    const weight = r.weight != null ? Math.max(-2, Math.min(2, r.weight)) : 1;
    w.dispatch({ type: "loraAdd", id: r.lora_id, weight });
    w.dispatch({ type: "loraSet", id: r.lora_id, patch: { weight, enabled: true } });
    w.toast(t("{v} added to Create at {v2}.", { v: r.model_name ?? r.name, v2: fmtNum(weight) }), "ok");
  };

  const title = m ? t("Made by {v}", { v: image.user ?? "someone" }) : t("Posted by {v}", { v: image.user ?? "someone" });
  return (
    <Dialog title={title} onClose={onClose} wide className="post-dialog"
      footer={<>
        <button className="btn quiet" onClick={onClose}>{t("Close")}</button>
        {m && <button className="btn primary" onClick={() => applySettings(m)} data-autofocus>{t("Use prompt & settings")}</button>}
      </>}>
      <div className="pd">
        <div className="pd-image">
          {client && <img src={client.previewUrl(image.full ?? image.thumb)} alt="" draggable={false} />}
          <span className="hint">{image.width && image.height ? `${image.width}×${image.height} · ` : ""}{tp(image.reactions ?? 0, "{n} reaction", "{n} reactions")}</span>
        </div>
        <div className="pd-info">
          {!m && <p className="hint">{t("This person didn't share how they made it. Only the picture is available.")}</p>}
          {m && (
            <>
              <Copyable label={t("Prompt")} text={m.prompt} />
              {m.negative && <Copyable label={t("Things to avoid (negative)")} text={m.negative} />}
              <dl className="ii-facts">
                {m.seed != null && <div><dt>{t("Seed")}</dt><dd className="pd-seed">{m.seed}
                  <button className="btn small quiet" onClick={() => void navigator.clipboard.writeText(String(m.seed)).then(() => w.toast(t("Seed copied."), "ok"), () => w.toast(t("Couldn't reach the clipboard."), "bad"))}>{t("Copy")}</button></dd></div>}
                {m.steps != null && <div><dt>{t("Steps")}</dt><dd>{m.steps}</dd></div>}
                {m.cfg != null && <div><dt>{t("CFG")}</dt><dd>{fmtNum(m.cfg)}</dd></div>}
                {m.sampler && <div><dt>{t("Sampler")}</dt><dd>{m.sampler}{m.scheduler && m.scheduler !== "Automatic" ? ` · ${m.scheduler}` : ""}</dd></div>}
                {m.width && m.height && <div><dt>{t("Size")}</dt><dd>{m.width}×{m.height}</dd></div>}
                {m.clip_skip != null && <div><dt>{t("Clip skip")}</dt><dd>{m.clip_skip}</dd></div>}
                {m.hires && <div className="wide"><dt>{t("Hires")}</dt><dd>{[m.hires.upscaler, m.hires.scale ? `×${fmtNum(m.hires.scale)}` : null,
                  m.hires.denoise != null ? t("denoise {v}", { v: fmtNum(m.hires.denoise) }) : null, m.hires.steps ? t("{steps} steps", { steps: m.hires.steps }) : null].filter(Boolean).join(" · ")}</dd></div>}
                {m.face_fix && <div className="wide"><dt>{t("Face fix")}</dt><dd>{t("ADetailer was used (Wumin's “Face & Hands”)")}</dd></div>}
              </dl>
              <h4>{t("Models and LoRAs used")}</h4>
              {m.resources.length === 0 && <p className="hint">{t("The post doesn't list them.")}</p>}
              {m.resources.length > 0 && !res && !resErr && <div className="info-loading" aria-busy="true"><span className="hint">{t("Looking them up on Civitai…")}</span></div>}
              {resErr && <p className="inline-error">{resErr}</p>}
              {res && (
                <ul className="pd-res">
                  {res.map((r, i) => (
                    <li key={`${r.version_id ?? r.name}-${i}`}>
                      <div>
                        <b>{r.found ? r.model_name : r.name ?? t("Unnamed")}</b>
                        <span className="hint">
                          {r.found ? t(" {version_name} · {v} · {v2}", { version_name: r.version_name, v: r.type === "lora" ? "LoRA" : r.type === "checkpoint" ? "image model" : r.type, v2: archLabel(r.architecture ?? "unknown") }) : ""}
                          {r.weight != null ? " · " + t("weight {w}", { w: fmtNum(r.weight) }) : ""}{r.found && r.bytes ? ` · ${fmtBytes(r.bytes)}` : ""}
                        </span>
                        {!r.found && <span className="hint d-why">{r.why}</span>}
                        {r.found && r.trained_words && r.trained_words.length > 0 && <span className="hint d-why">{t("Trigger words: {v}", { v: r.trained_words.join(", ") })}</span>}
                      </div>
                      <div className="pd-res-act">
                        {r.installed_as && <span className="badge on">{t("You have it")}</span>}
                        {r.installed_as && r.lora_id && (
                          <button className="btn small" onClick={() => addLora(r)}>{t("Add to Create")}{r.weight != null ? " " + t("at {w}", { w: fmtNum(r.weight) }) : ""}</button>)}
                        {r.installed_as && r.checkpoint_id && (
                          <button className="btn small" onClick={() => { void w.chooseCheckpoint(r.checkpoint_id!); w.toast(t("Switched Create to {model_name}.", { model_name: r.model_name }), "ok"); }}>{t("Use this model")}</button>)}
                        {!r.installed_as && r.found && r.version_id && (started.has(r.version_id)
                          ? <span className="badge">{t("Downloading")}</span>
                          : r.downloadable
                            ? <button className="btn small" onClick={() => setPlan({ body: { source: "civitai", version_id: r.version_id }, vid: r.version_id! })}>{t("Download…")}</button>
                            : <span className="hint">{t("Wumin can't install this kind of file.")}</span>)}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              {res && res.some((r) => r.installed_as && r.lora_id) && (
                <p className="hint">{t("LoRAs are added one at a time, by you; nothing is switched on automatically.")}</p>)}
              {m.more.length > 0 && (
                <details><summary>{t("Everything else they shared")}</summary>
                  <dl className="ii-facts">{m.more.map(([k, v]) => <div key={k} className="wide"><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
                </details>
              )}
            </>
          )}
        </div>
      </div>
      {plan && <DownloadDialog body={plan.body} onClose={() => setPlan(null)}
        onStarted={() => { setStarted((s) => new Set(s).add(plan.vid)); setPlan(null); }} />}
    </Dialog>
  );
}
