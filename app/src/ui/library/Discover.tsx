import { useCallback, useEffect, useRef, useState } from "react";
import type { CivitaiVersion, DiscoverDetail, DiscoverFile, DiscoverItem, DownloadPlan } from "@contracts/engine-api";
import { EngineRequestError } from "../../engine/client";
import { fmtBytes } from "../../engine/downloads";
import { useEngine } from "../../engine/EngineContext";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Dialog, EmptyState, Segmented, Select, Switch } from "../controls";
import { CommunityImages } from "./Community";
import { archLabel } from "./Library";

import { t, tp } from "../../i18n";

type Provider = "civitai" | "huggingface";
type Kind = "lora" | "checkpoint";

const ARCHS = () => ([{ value: "", label: t("Any model family") }, { value: "anima", label: "Anima" }, { value: "illustrious", label: "Illustrious" },
  { value: "noobai", label: "NoobAI" }, { value: "pony", label: "Pony" }, { value: "sdxl", label: "SDXL" }, { value: "sd15", label: "SD 1.5" }]);

/** Find models and LoRAs on Civitai (first-class) and Hugging Face. Nothing is downloaded without a confirmation. */
export function Discover({ visible }: { visible: boolean }) {
  const { client, settings, setSettings } = useEngine();
  const w = useWorkspace();
  const nsfw = !!settings?.downloads?.show_nsfw;
  const setNsfw = async (v: boolean) => {
    if (!client) return;
    try {
      setSettings(await client.updateSettings({ downloads: { show_nsfw: v } }));
    } catch (e) {
      w.toast(e instanceof EngineRequestError ? e.friendly : String(e), "bad");
    }
  };
  const [provider, setProvider] = useState<Provider>("civitai");
  const [kind, setKind] = useState<Kind>("lora");
  const [arch, setArch] = useState<string>(() => w.arch?.id ?? "");
  const [sort, setSort] = useState("popular");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<DiscoverItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<{ provider: Provider; id: string; version?: string | null; file?: string | null } | null>(null);
  const gen = useRef(0);
  const started = useRef(false);

  useEffect(() => { const tmp = setTimeout(() => setQuery(q.trim()), 400); return () => clearTimeout(tmp); }, [q]);

  const load = useCallback(async (more: boolean) => {
    if (!client) return;
    const my = ++gen.current;
    setLoading(true);
    setErr(null);
    try {
      const page = provider === "civitai"
        ? await client.discoverCivitai({ q: query, kind, arch: arch || undefined, sort, cursor: more ? cursor : null })
        : await client.discoverHF({ q: query, kind, sort });
      if (my !== gen.current) return;
      setItems((cur) => (more ? [...cur, ...page.items.filter((i) => !cur.some((c) => c.id === i.id))] : page.items));
      setCursor(page.next_cursor);
    } catch (e) {
      if (my === gen.current) setErr(e instanceof EngineRequestError ? e.friendly : String(e));
    } finally {
      if (my === gen.current) setLoading(false);
    }
  }, [client, provider, query, kind, arch, sort, cursor]);

  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    if (!visible && !started.current) return;
    started.current = true;
    void loadRef.current(false);
  }, [visible, provider, query, kind, arch, sort, client, nsfw]);

  const openLink = async () => {
    if (!client || !q.trim()) return;
    try {
      const r = await client.parseLink(q.trim());
      if (r.provider === "civitai" && r.model_id) setOpen({ provider: "civitai", id: r.model_id, version: r.version_id });
      else if (r.repo) setOpen({ provider: "huggingface", id: r.repo, file: r.file });
    } catch (e) {
      w.toast(e instanceof EngineRequestError ? e.friendly : String(e), "bad");
    }
  };
  const looksLikeLink = /^https?:\/\//.test(q.trim());

  return (
    <div className="discover">
      <div className="lib-toolbar wrap">
        <Segmented<Provider> label={t("Where to look")} value={provider} onChange={(v) => { setProvider(v); setItems([]); }}
          options={[{ value: "civitai", label: "Civitai" }, { value: "huggingface", label: t("Hugging Face") }]} />
        <Segmented<Kind> label={t("What to find")} value={kind} onChange={(v) => { setKind(v); setItems([]); }}
          options={[{ value: "lora", label: "LoRAs" }, { value: "checkpoint", label: t("Image models") }]} />
        {provider === "civitai" && (
          <Select label={t("Model family")} value={arch} options={ARCHS()} onChange={setArch} className="compact" />
        )}
        <Select label={t("Order")} value={sort} className="compact" onChange={setSort}
                options={[{ value: "popular", label: t("Most downloaded") }, { value: provider === "civitai" ? "rated" : "liked", label: provider === "civitai" ? t("Highest rated") : t("Most liked") },
                  { value: "newest", label: t("Newest") }]} />
        <input className="input search grow" placeholder={t("Search by name, or paste a Civitai / Hugging Face link")} value={q}
               onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && looksLikeLink) void openLink(); }}
               aria-label={t("Search")} />
        {looksLikeLink && <button className="btn small primary" onClick={() => void openLink()}>{t("Open link")}</button>}
        {provider === "civitai" && (
          <label className="inline-switch nsfw-switch" title={t("Off: only safe-for-work models and pictures. On: everything, as on civitai.red.")}>
            <Switch checked={nsfw} label={t("Show NSFW")} onChange={(v) => void setNsfw(v)} />
            <span>{t("NSFW")}</span>
          </label>
        )}
      </div>
      {provider === "huggingface" && (
        <p className="hint pad-x">{t("Hugging Face hosts every kind of model. Wumin shows what each file is and only installs single-file .safetensors models it can check; many repositories hold formats Forge can't use.")}</p>
      )}
      {err && <EmptyState tone="error" title={t("Couldn't load results")} action={<button className="btn" onClick={() => void load(false)}>{t("Try again")}</button>}>{err}</EmptyState>}
      <div className="discover-grid">
        {items.map((it) => (
          <button key={`${it.provider}:${it.id}`} className="d-card" onClick={() => setOpen({ provider: it.provider, id: it.id })}>
            <div className="d-cover">
              {it.cover && client ? <img src={client.previewUrl(it.cover.url)} alt="" loading="lazy" decoding="async" draggable={false} />
                : <span className="d-nocover">{it.provider === "huggingface" ? t("Hugging Face") : t("No preview")}</span>}
            </div>
            <div className="d-text">
              <b>{it.name}</b>
              <span className="hint">{it.creator}{it.downloads ? " · " + t("{n} downloads", { n: compact(it.downloads) }) : ""}</span>
              {it.installed && it.installed.length > 0 && <span className="badge on d-have" title={it.installed.join(", ")}>{t("You have it")}</span>}
              <span className={`compat ${it.compat?.ok === true ? "ok" : it.compat?.ok === false ? "no" : ""}`}>
                {archLabel(it.architecture)}{it.architecture_guess && it.architecture !== "unknown" ? " " + t("(probably)") : ""}
                {it.gated ? " · " + t("needs access") : ""}</span>
            </div>
          </button>
        ))}
      </div>
      {!loading && !err && items.length === 0 && <EmptyState title={query ? t("Nothing found for “{query}”", { query }) : t("Nothing found")}>{t("Try another word, another model family, or All instead of one kind.")}</EmptyState>}
      {loading && <div className="info-loading" aria-busy="true" />}
      {!loading && cursor && provider === "civitai" && items.length > 0 && (
        <div className="center pad"><button className="btn" onClick={() => void load(true)}>{t("Show more")}</button></div>
      )}
      {open && <DiscoverDetailDialog target={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

function compact(n: number) {
  return n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n);
}

function DiscoverDetailDialog({ target, onClose }: { target: { provider: Provider; id: string; version?: string | null; file?: string | null }; onClose: () => void }) {
  const { client } = useEngine();
  const w = useWorkspace();
  const [d, setD] = useState<DiscoverDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ver, setVer] = useState<string | null>(target.version ?? null);
  const [plan, setPlan] = useState<{ body: Record<string, unknown> } | null>(null);
  useEffect(() => {
    if (!client) return;
    let alive = true;
    (target.provider === "civitai" ? client.civitaiModel(target.id) : client.hfRepo(target.id))
      .then((r) => { if (alive) { setD(r); if (!ver && r.versions?.length) setVer(r.versions[0].id); } })
      .catch((e) => alive && setErr(e instanceof EngineRequestError ? e.friendly : String(e)));
    return () => { alive = false; };
  }, [client, target.provider, target.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const v: CivitaiVersion | undefined = d?.versions?.find((x) => x.id === ver) ?? d?.versions?.[0];
  return (
    <Dialog title={d?.name ?? t("Loading…")} onClose={onClose} wide className="discover-detail">
      {err && <p className="inline-error">{err}</p>}
      {!d && !err && <div className="info-loading" aria-busy="true" />}
      {d && (
        <div className="dd">
          <p className="hint">
            {d.provider === "civitai" ? "Civitai" : "Hugging Face"} · {t("by {creator}", { creator: d.creator })}
            {d.downloads ? " · " + t("{n} downloads", { n: compact(d.downloads) }) : ""}{d.likes ? " · " + t("{n} likes", { n: compact(d.likes) }) : ""}
            {d.license ? " · " + t("licence: {v}", { v: d.license }) : ""}
          </p>
          {d.installed && d.installed.length > 0 && <p className="note">{t("You have this: {v}", { v: d.installed.join(", ") })}</p>}
          {d.compat && <p className={`compat big ${d.compat.ok === true ? "ok" : d.compat.ok === false ? "no" : ""}`}>{d.compat.label}</p>}
          {d.real_person && <p className="note">{t("This resource depicts a real person. Use it responsibly.")}</p>}
          {d.gated && <p className="note">{t("This repository is gated: its authors ask you to accept their terms on Hugging Face first, and Wumin needs your Hugging Face token (Settings).")}</p>}
          {d.diffusers_layout && <p className="hint">{t("Some files here belong to a Diffusers-format model, which Forge doesn't load. They're listed but can't be installed.")}</p>}

          {d.versions && d.versions.length > 0 && (
            <>
              <div className="dd-row">
                <span className="label">{t("Version")}</span>
                <Select label={t("Version")} value={v?.id ?? null} onChange={setVer}
                        options={d.versions.map((x) => ({ value: x.id, label: x.name, note: archLabel(x.architecture) }))} />
              </div>
              {v && (
                <>
                  {v.images.length > 0 && client && (
                    <div className="dd-previews">{v.images.slice(0, 6).map((im) => <img key={im.url} src={client.previewUrl(im.url)} alt="" loading="lazy" />)}</div>
                  )}
                  {v.hidden_images > 0 && <p className="hint">{tp(v.hidden_images, "{n} preview hidden (NSFW; switch NSFW on in Discover to see them).", "{n} previews hidden (NSFW; switch NSFW on in Discover to see them).")}</p>}
                  {v.trained_words.length > 0 && <p><span className="label">{t("Trigger words")}</span> {v.trained_words.join(", ")}</p>}
                  {v.early_access && <p className="note">{t("This version is in early access on Civitai and may need a paid account to download.")}</p>}
                  <FileList files={v.files} onPick={(f) => setPlan({ body: { source: "civitai", version_id: v.id, file_id: f.id } })} />
                  {v.description && <details><summary>{t("About this version")}</summary><p className="dd-desc">{v.description}</p></details>}
                  <CommunityImages versionId={v.id} />
                </>
              )}
            </>
          )}
          {d.provider === "huggingface" && d.files && (
            <FileList files={d.files} highlight={target.file} onPick={(f) => setPlan({ body: { source: "huggingface", repo: d.id, path: f.path } })} />
          )}
          {(d.description || d.readme) && <details open={!d.versions}><summary>{t("Description")}</summary><p className="dd-desc">{d.description || d.readme}</p></details>}
          {d.tags.length > 0 && <div className="chip-row">{d.tags.map((tmp) => <span className="chip-s" key={tmp}>{tmp}</span>)}</div>}
        </div>
      )}
      {plan && <DownloadDialog body={plan.body} onClose={() => setPlan(null)} onStarted={() => { setPlan(null); onClose(); w.setLibraryTab("downloads"); }} />}
    </Dialog>
  );
}

function FileList({ files, onPick, highlight }: { files: DiscoverFile[]; onPick: (f: DiscoverFile) => void; highlight?: string | null }) {
  if (!files.length) return <p className="hint">{t("No files.")}</p>;
  return (
    <ul className="dd-files">
      {files.map((f) => {
        const ok = f.usable !== false && (f.format === undefined || f.format === "safetensors");
        return (
          <li key={String(f.id ?? f.path)} className={highlight && f.path === highlight ? "hl" : ""}>
            <div>
              <b>{f.name}</b>
              <span className="hint"> {fmtBytes(f.bytes)}{f.precision ? ` · ${f.precision}` : ""}{f.size_variant ? ` · ${f.size_variant}` : ""}
                {f.kind ? " · " + (f.kind === "lora" ? "LoRA" : f.kind === "checkpoint" ? t("image model") : f.kind.replace("_", " ")) : ""}
                {f.sha256 ? "" : " · " + t("no checksum published")}</span>
              {f.why && <span className="hint d-why">{ok ? t("Why: ") : t("Can't install: ")}{f.why}</span>}
              {f.format && f.format !== "safetensors" && <span className="hint d-why">{t("Can't install: {format} files can run code when loaded; Wumin only installs .safetensors.", { format: f.format })}</span>}
              {f.note && <span className="hint d-why">{f.note}</span>}
            </div>
            {f.installed_as ? <span className="badge on">{t("You have it ({installed_as})", { installed_as: f.installed_as })}</span>
              : <button className="btn small" disabled={!ok} onClick={() => onPick(f)}>{t("Download…")}</button>}
          </li>
        );
      })}
    </ul>
  );
}

/** What exactly will be downloaded, where it goes, and whether there's room; nothing starts until "Download". */
export function DownloadDialog({ body, onClose, onStarted }: { body: Record<string, unknown>; onClose: () => void; onStarted: () => void }) {
  const { client, downloads } = useEngine();
  const w = useWorkspace();
  const [p, setP] = useState<DownloadPlan | null>(null);
  const [err, setErr] = useState<{ msg: string; code: string; reason?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!client) return;
    let alive = true;
    client.planDownload(body).then((r) => alive && setP(r)).catch((e) => {
      if (!alive) return;
      const reason = (e as EngineRequestError).details && typeof (e as EngineRequestError).details === "object"
        ? ((e as EngineRequestError).details as { details?: { reason?: string } }).details?.reason : undefined;
      setErr({ msg: e instanceof EngineRequestError ? e.friendly : String(e), code: (e as EngineRequestError).code ?? "", reason });
    });
    return () => { alive = false; };
  }, [client]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async () => {
    if (!client || !p) return;
    setBusy(true);
    try {
      downloads.apply(await client.startDownload(body));
      w.toast(t("Downloading {v}.", { v: p.file_name }), "ok");
      onStarted();
    } catch (e) {
      setErr({ msg: e instanceof EngineRequestError ? e.friendly : String(e), code: (e as EngineRequestError).code ?? "" });
    } finally {
      setBusy(false);
    }
  };
  const authHelp = err && (err.reason === "auth_required" || err.reason === "auth_failed" || err.reason === "gated");
  return (
    <Dialog title={t("Download")} onClose={onClose} className="download-dialog"
      footer={<>
        <button className="btn quiet" onClick={onClose}>{t("Cancel")}</button>
        {authHelp && <button className="btn" onClick={() => { onClose(); w.setSettingsOpen(true); }}>{t("Open Settings")}</button>}
        {p && <button className="btn primary" disabled={busy || !p.enough_space || !!p.duplicate_of} onClick={() => void start()} data-autofocus>
          {busy ? t("Starting…") : t("Download {v}", { v: fmtBytes(p.total) })}</button>}
      </>}>
      {!p && !err && <div className="info-loading" aria-busy="true"><span className="hint">{t("Checking the file…")}</span></div>}
      {err && <p className="inline-error">{err.msg}</p>}
      {p && (
        <div className="plan">
          <dl className="ii-facts">
            <div className="wide"><dt>{t("File")}</dt><dd>{p.file_name}</dd></div>
            <div><dt>{t("Size")}</dt><dd>{fmtBytes(p.total)}</dd></div>
            <div><dt>{t("What it is")}</dt><dd>{p.kind === "lora" ? "LoRA" : p.kind === "checkpoint" ? t("Image model") : p.kind}, {p.architecture_label}
              {p.detected ? " " + t("(read from the file itself)") : ""}</dd></div>
            <div className="wide"><dt>{t("Goes to")}</dt><dd>{t("Forge's {destination}", { destination: p.destination })}</dd></div>
            <div className="wide"><dt>{t("Free space")}</dt><dd>{t("{v} now, {v2} after (Wumin always keeps {v3} free)", { v: fmtBytes(p.free_bytes), v2: fmtBytes(p.free_bytes - p.total), v3: fmtBytes(p.reserve_bytes) })}</dd></div>
            <div className="wide"><dt>{t("Checked by")}</dt><dd>{p.hash_available ? t("the checksum the provider published (SHA-256)") : t("reading the file's model header (no checksum published)")}</dd></div>
            <div className="wide"><dt>{t("If interrupted")}</dt><dd>{p.resumable ? t("It can be paused and resumed.") : t("It starts again.")}</dd></div>
          </dl>
          {p.fit && p.kind === "checkpoint" && <p className={`fit fit-${p.fit.level}`}>{p.fit.label}</p>}
          {p.fit?.notes?.map((n) => <p key={n} className="hint">{n}</p>)}
          {p.duplicate_of && <p className="note">{t("You already have this exact file ({duplicate_of}). There's nothing to download.", { duplicate_of: p.duplicate_of })}</p>}
          {!p.duplicate_of && p.name_taken && <p className="hint">{t("A different file with this name is installed; this one will get a new name. Nothing is replaced.")}</p>}
          {!p.enough_space && <p className="inline-error">{t("There isn't enough free space for this download.")}</p>}
          {p.notes.map((n) => <p key={n} className="hint">{n}</p>)}
          {p.large && <p className="hint">{t("This is a large download. It runs in the background; you can keep working.")}</p>}
          <p className="hint">{t("Once installed it isn't switched on anywhere. You decide when to use it.")}</p>
        </div>
      )}
    </Dialog>
  );
}
