import { useEffect, useState } from "react";
import type { AppSettingsPatch } from "@contracts/engine-api";
import { EngineRequestError } from "../engine/client";
import type { CredentialStatus } from "@contracts/engine-api";
import { useEngine } from "../engine/EngineContext";
import { Dialog, Segmented, Switch } from "./controls";
import { STEP_META, stepTone } from "./onboarding/Onboarding";
import { useSetup } from "./onboarding/SetupContext";

import { t } from "../i18n";
import { LanguagePicker } from "../i18n/LanguagePicker";

/** App preferences stored by the engine (not in the window), so they survive reinstalling the interface. */
type Sec = "appearance" | "pictures" | "engines" | "accounts" | "downloads" | "storage" | "setup";

export function SettingsDialog({ onClose, initialSection }: { onClose: () => void; initialSection?: Sec }) {
  const { client, settings, setSettings, status, refreshStatus } = useEngine();
  const [err, setErr] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const [sec, setSec] = useState<Sec>(initialSection ?? "appearance");
  const inst = (status?.forge as { instance?: { owned?: boolean } | null } | undefined)?.instance;
  const [loadErr, setLoadErr] = useState<string | null>(null);
  useEffect(() => {
    if (settings || !client) return;
    client.settings().then(setSettings).catch((e) => setLoadErr(e instanceof EngineRequestError ? `${e.friendly} (${e.technical})` : String(e)));
  }, [settings, client, setSettings]);
  if (!settings) {
    return (
      <Dialog title={t("Settings")} onClose={onClose} className="settings-dialog"
              footer={<><div className="spacer" /><button className="btn primary" onClick={onClose}>{t("Close")}</button></>}>
        {loadErr ? <p className="inline-error" role="alert">{t("Wumin couldn't read its settings: {loadErr}", { loadErr })}</p>
          : <div className="info-loading" aria-busy="true"><span className="hint">{t("Reading settings…")}</span></div>}
      </Dialog>
    );
  }
  const save = async (patch: AppSettingsPatch) => {
    if (!client) return;
    setErr(null);
    try {
      setSettings(await client.updateSettings(patch));
    } catch (e) {
      setErr(e instanceof EngineRequestError ? e.friendly : String(e));
    }
  };
  // Not chosen yet means stop (since Stage 4.5): what Wumin started shouldn't keep holding memory after it closes.
  const stop = settings.forge.stop_owned_on_exit !== false;
  const unloadMin = Number(settings.forge.idle_unload_minutes ?? 0);
  const lm = status?.lmstudio;
  const forgeRunning = !!status?.forge?.running;
  const sections: { id: Sec; label: string }[] = [
    { id: "appearance", label: t("Appearance") }, { id: "pictures", label: t("Pictures") }, { id: "engines", label: t("Engines") },
    { id: "accounts", label: t("Accounts") }, { id: "downloads", label: t("Downloads") }, { id: "storage", label: t("Storage") },
    { id: "setup", label: t("Setup and tour") },
  ];
  const theme = settings.ui.theme === "light" ? "light" : "dark";
  return (
    <Dialog title={t("Settings")} onClose={onClose} wide className="settings-dialog"
            footer={<>{err && <p className="inline-error">{err}</p>}<div className="spacer" /><button className="btn primary" onClick={onClose}>{t("Done")}</button></>}>
      <div className="settings-layout">
        <nav className="settings-nav" aria-label={t("Settings sections")}>
          {sections.map((x) => (
            <button key={x.id} aria-current={sec === x.id ? "true" : undefined} onClick={() => setSec(x.id)}>{x.label}</button>
          ))}
        </nav>
        <div className="settings-pane">
          {sec === "appearance" && (
            <>
              <section className="set-block">
                <h3>{t("Language")}</h3>
                <LanguagePicker className="lang-select" />
              </section>
              <section className="set-block">
                <h3>{t("Theme")}</h3>
                <div className="radio-cards" role="radiogroup" aria-label={t("Theme")}>
                  <button role="radio" aria-checked={theme === "dark"} className="radio-card theme-card" onClick={() => void save({ ui: { theme: "dark" } })}>
                    <span className="theme-swatch ink" aria-hidden><i /><i /><i /></span>
                    <b>{t("Ink")}</b>
                    <span>{t("Warm dark surfaces, easy on the eyes for long sessions. The default.")}</span>
                  </button>
                  <button role="radio" aria-checked={theme === "light"} className="radio-card theme-card" onClick={() => void save({ ui: { theme: "light" } })}>
                    <span className="theme-swatch paper" aria-hidden><i /><i /><i /></span>
                    <b>{t("Paper")}</b>
                    <span>{t("Soft paper surfaces and ink, for daylight.")}</span>
                  </button>
                </div>
              </section>
              <section className="set-block">
                <h3>{t("Motion")}</h3>
                <label className="inline-switch">
                  <Switch checked={settings.ui.reduce_motion} label={t("Reduce motion")} onChange={(v) => void save({ ui: { reduce_motion: v } })} />
                  <span>{t("Reduce motion: no transitions or moving progress lines. Windows' own setting is followed too.")}</span>
                </label>
              </section>
            </>
          )}

          {sec === "pictures" && (
            <>
              <section className="set-block" id="content-setting">
                <h3>{t("What images may contain")}</h3>
                <div className="radio-cards" role="radiogroup" aria-label={t("What images may contain")}>
                  <button role="radio" aria-checked={(settings.generation?.content ?? "safe") === "safe"} className="radio-card"
                          onClick={() => void save({ generation: { content: "safe" } })}>
                    <b>{t("Safe")}</b>
                    <span>{t("No nudity or sexual content. Wumin adds the model's own \"safe\" terms, and the prompt assistant is told. Models made mainly for adult content (such as WAI-NSFW) get an extra push.")}</span>
                  </button>
                  <button role="radio" aria-checked={settings.generation?.content === "mature"} className="radio-card"
                          onClick={() => void save({ generation: { content: "mature" } })}>
                    <b>{t("Mature")}</b>
                    <span>{t("Allows adult content when your description asks for it. Nothing is added by itself.")}</span>
                  </button>
                </div>
                <p className="hint">{t("Images of children or teenagers are always made Safe, whatever this says.")}</p>
              </section>
              <DefaultNegative value={settings.prompt?.default_negative ?? ""} onSave={(v) => save({ prompt: { default_negative: v } })} />
              <section className="set-block">
                <h3>{t("Prompt assistant")}</h3>
                <label className="inline-switch">
                  <Switch checked={settings.ui.recommendations_enabled} label={t("Show LoRA suggestions")}
                          onChange={(v) => void save({ ui: { recommendations_enabled: v } })} />
                  <span>{t("Show LoRA suggestions from the assistant. They're never applied without you.")}</span>
                </label>
              </section>
            </>
          )}

          {sec === "engines" && (
            <>
              <section className="set-block">
                <h3>{t("Right now")}</h3>
                <ul className="engine-list">
                  <li>
                    <span className={`dot ${forgeRunning ? "ok" : status?.forge?.error ? "bad" : ""}`} />
                    <div><b>{t("Image engine (Forge Neo)")}</b>
                      <span className="hint">{forgeRunning ? (inst?.owned ? t("Running. Wumin started it.") : t("Running. You started it, so Wumin never stops it."))
                        : status?.forge?.error ? status.forge.error.message : t("Not running. It starts with your next picture, in about a minute.")}</span>
                      {status?.forge?.path && <span className="path">{status.forge.path}</span>}
                    </div>
                    {inst?.owned && (
                      <button className="btn small" disabled={stopping} onClick={async () => {
                        if (!client) return;
                        setStopping(true);
                        try {
                          await client.request("POST", "/forge/stop");
                          await refreshStatus(true);
                        } catch (e) {
                          setErr(e instanceof EngineRequestError ? e.friendly : String(e));
                        } finally {
                          setStopping(false);
                        }
                      }}>{stopping ? t("Stopping…") : t("Stop it now")}</button>
                    )}
                  </li>
                  <li>
                    <span className={`dot ${lm?.server_running ? "ok" : ""}`} />
                    <div><b>{t("Prompt assistant (LM Studio)")}</b>
                      <span className="hint">{lm?.server_running
                        ? (lm.loaded_llms?.length ? t("Running, with {v} loaded.", { v: lm.loaded_llms.join(", ") }) : t("Running. A model loads when the assistant is first needed."))
                        : t("Not running. Pictures are still made; your description is used as written.")}</span>
                      {lm?.url && <span className="path">{lm.url}</span>}
                    </div>
                  </li>
                </ul>
              </section>
              <section className="set-block">
                <h3>{t("When Wumin closes")}</h3>
                <p className="hint">{t("Applies only to what Wumin started itself: its image engine (Forge), and the LM Studio server and text models it loaded. A Forge or LM Studio you opened yourself is never stopped.")}</p>
                <div className="radio-cards" role="radiogroup" aria-label={t("When Wumin closes")}>
                  <button role="radio" aria-checked={stop} className="radio-card"
                          onClick={() => void save({ forge: { stop_owned_on_exit: true }, ui: { exit_choice_made: true } })}>
                    <b>{t("Stop what Wumin started")}</b>
                    <span>{t("Frees the memory as soon as Wumin closes. The first image next time takes about a minute longer while the image engine starts.")}{settings.forge.stop_owned_on_exit == null ? " (Default.)" : ""}</span>
                  </button>
                  <button role="radio" aria-checked={!stop} className="radio-card"
                          onClick={() => void save({ forge: { stop_owned_on_exit: false }, ui: { exit_choice_made: true } })}>
                    <b>{t("Keep the image engine running")}</b>
                    <span>{t("The next image starts in seconds, but after closing Wumin the engine keeps holding several GB of RAM and video memory, which can make other apps (a browser, games) feel slow.")}</span>
                  </button>
                </div>
              </section>
              <section className="set-block">
                <div className="row">
                  <h3>{t("Free video memory when idle")}</h3>
                  <Segmented<string> label={t("Free video memory when idle")} value={String(unloadMin)}
                                     onChange={(v) => void save({ forge: { idle_unload_minutes: Number(v) } })}
                                     options={[{ value: "0", label: t("Never") }, { value: "5", label: "5 min" },
                                               { value: "15", label: "15 min" }, { value: "30", label: "30 min" }]} />
                </div>
                <p className="hint">{t("While Wumin is open and nothing is generating, unload the model from the graphics card after this long. The image engine keeps running, so the next image only waits for the model to load again.")}</p>
              </section>
            </>
          )}

          {sec === "accounts" && <ProviderKeys />}

          {sec === "downloads" && (
            <section className="set-block">
              <h3>{t("Downloads")}</h3>
              <label className="inline-switch">
                <Switch checked={!!settings.downloads?.show_nsfw} label={t("Show NSFW")}
                        onChange={(v) => void save({ downloads: { show_nsfw: v } })} />
                <span>{t("Show NSFW models and pictures from Civitai (what civitai.red shows). Off: only safe-for-work results and previews. The same switch is in Discover.")}</span>
              </label>
              <div className="row">
                <span>{t("Downloads at the same time")}</span>
                <Segmented<string> label={t("Downloads at the same time")} value={String(settings.downloads?.concurrency ?? 1)}
                                   onChange={(v) => void save({ downloads: { concurrency: Number(v) } })}
                                   options={[{ value: "1", label: "1" }, { value: "2", label: "2" }, { value: "3", label: "3" }]} />
              </div>
              <p className="hint">{t("Takes effect the next time Wumin starts. Partial downloads wait in {folder} until they're complete.", { folder: settings.downloads?.temp_dir || t("Wumin's data folder") })}</p>
            </section>
          )}

          {sec === "storage" && (
            <section className="set-block">
              <h3>{t("Where images are saved")}</h3>
              <p className="path">{settings.effective.outputs_dir}</p>
              <p className="hint">{t("Each image is saved with a file describing exactly how it was made.")}</p>
            </section>
          )}

          {sec === "setup" && <SetupSection onClose={onClose} />}
        </div>
      </div>
    </Dialog>
  );
}

/** The negative prompt new images start with. Changing it doesn't touch the one you're editing in Create. */
function DefaultNegative({ value, onSave }: { value: string; onSave: (v: string) => Promise<void> }) {
  const [text, setText] = useState(value);
  const [saved, setSaved] = useState(false);
  useEffect(() => setText(value), [value]);
  return (
    <section className="set-block">
      <h3>{t("Default things to avoid")}</h3>
      <p className="hint">{t("The negative prompt every new image starts with. \"Restore default\" in Create goes back to this.")}</p>
      <textarea className="textarea small neg" value={text} spellCheck={false} onChange={(e) => { setText(e.target.value); setSaved(false); }} />
      <div className="row">
        <span className="hint">{saved ? "Saved." : text !== value ? t("Not saved yet.") : ""}</span>
        <button className="btn small" disabled={text === value} onClick={async () => { await onSave(text); setSaved(true); }}>{t("Save default")}</button>
      </div>
    </section>
  );
}

/** Optional API keys. Stored in Windows Credential Manager; Wumin only ever shows whether one is saved. */
function ProviderKeys() {
  const { client } = useEngine();
  const [st, setSt] = useState<CredentialStatus | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<Record<string, { ok: boolean; text: string }>>({});
  useEffect(() => { client?.credentials().then(setSt).catch(() => {}); }, [client]);
  if (!st) return null;
  const rows: Array<{ p: "civitai" | "huggingface"; name: string; why: string; where: string }> = [
    { p: "civitai", name: t("Civitai API key"), why: t("Optional. Browsing works without it; some creators only allow downloads by signed-in users."),
      where: t("Create one on civitai.com under Account settings → API keys.") },
    { p: "huggingface", name: t("Hugging Face token"), why: t("Optional. Needed only for gated or private models (after accepting their terms on the website)."),
      where: t("Create a read token on huggingface.co under Settings → Access Tokens.") },
  ];
  const act = async (p: "civitai" | "huggingface", what: "save" | "remove" | "test") => {
    if (!client) return;
    try {
      if (what === "test") {
        const r = await client.testCredential(p);
        setMsg((m) => ({ ...m, [p]: { ok: r.ok, text: r.message } }));
        return;
      }
      setSt(await client.setCredential(p, what === "save" ? (draft[p] ?? "") : ""));
      setDraft((d) => ({ ...d, [p]: "" }));
      setMsg((m) => ({ ...m, [p]: { ok: true, text: what === "save" ? t("Saved in Windows Credential Manager.") : "Removed." } }));
    } catch (e) {
      setMsg((m) => ({ ...m, [p]: { ok: false, text: e instanceof EngineRequestError ? e.friendly : String(e) } }));
    }
  };
  return (
    <section className="set-block">
      <h3>{t("Accounts for downloads")}</h3>
      {rows.map((r) => (
        <div key={r.p} className="key-row">
          <b>{r.name}</b>
          <p className="hint">{r.why} {r.where}
            {r.p === "civitai" && <> <button className="btn small quiet" onClick={() => void client?.setupOpen("civitai_keys")}>{t("Open Civitai's API key page")}</button></>}</p>
          <div className="row">
            <input className="input" type="password" autoComplete="off" spellCheck={false} aria-label={r.name}
                   placeholder={st[r.p].set ? t("Saved ({v}). Paste a new one to replace it.", { v: st[r.p].hint ?? "hidden" }) : t("Paste it here")}
                   value={draft[r.p] ?? ""} onChange={(e) => setDraft((d) => ({ ...d, [r.p]: e.target.value }))} />
            <button className="btn small" disabled={!(draft[r.p] ?? "").trim()} onClick={() => void act(r.p, "save")}>{t("Save")}</button>
            {st[r.p].set && <button className="btn small quiet" onClick={() => void act(r.p, "test")}>{t("Test")}</button>}
            {st[r.p].set && <button className="btn small quiet" onClick={() => void act(r.p, "remove")}>{t("Remove")}</button>}
          </div>
          {msg[r.p] && <p className={msg[r.p].ok ? "hint" : "inline-error"}>{msg[r.p].text}</p>}
        </div>
      ))}
    </section>
  );
}

/** Phase 3: where setup and the tour live after the first run. Each part is checked live, not remembered. */
function SetupSection({ onClose }: { onClose: () => void }) {
  const s = useSetup();
  useEffect(() => { void s.refresh(true); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const st = s.status;
  return (
    <>
      <section className="set-block">
        <h3>{t("Setup")}</h3>
        <p className="hint">{t("Checked just now on this computer.")}</p>
        {!st && <div className="info-loading" aria-busy="true" />}
        {st && (
          <ul className="engine-list setup-list">
            {st.steps.map((x) => {
              const tone = stepTone(x);
              return (
                <li key={x.id}>
                  <span className={`dot ${tone === "done" ? "ok" : tone === "repair" ? "bad" : tone === "working" ? "busy" : ""}`} />
                  <div><b>{STEP_META()[x.id].title}</b><p className="hint">{x.summary}</p></div>
                  {tone !== "done" && tone !== "working" && (
                    <button className="btn small" onClick={() => { onClose(); s.openSetup(x.needs_repair ? "repair" : "full", x.id); }}>
                      {x.needs_repair ? t("Fix") : t("Set up")}</button>)}
                </li>
              );
            })}
          </ul>
        )}
        <div className="ob-row"><button className="btn" onClick={() => { onClose(); s.openSetup("full"); }}>
          
          {t("Open setup")}</button></div>
      </section>
      <section className="set-block">
        <h3>{t("The first-picture tour")}</h3>
        <p className="hint">{t("A short walk through making a picture, pointing at the real controls. You can leave it at any step.")}</p>
        <div className="ob-row"><button className="btn" onClick={() => { onClose(); s.startTour(0); }}>{t("Start the tour")}</button></div>
      </section>
    </>
  );
}
