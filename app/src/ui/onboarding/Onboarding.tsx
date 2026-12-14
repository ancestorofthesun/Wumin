import { useMemo, useState, type ReactNode } from "react";
import type { SetupStatus, SetupStep, SetupStepId } from "@contracts/engine-api";
import { useEngine } from "../../engine/EngineContext";
import { Seal } from "../Mark";
import { useSetup } from "./SetupContext";
import { AssistantModelStep, CivitaiStep, ConnectStep, ForgeStep, LmStudioStep, ModelsStep } from "./steps";

import { t } from "../../i18n";
import { LanguagePicker } from "../../i18n/LanguagePicker";

export const STEP_META = (): Record<SetupStepId, { title: string; sub: string }> => ({
  forge: { title: t("Image engine"), sub: t("Forge Neo paints the pictures") },
  lmstudio: { title: "LM Studio", sub: t("Runs the prompt assistant") },
  civitai: { title: "Civitai", sub: t("Where models and LoRAs come from") },
  models: { title: t("Starter models"), sub: t("Anima and Illustrious") },
  assistant_model: { title: t("Assistant model"), sub: t("Reads your descriptions") },
  assistant_server: { title: t("Connect"), sub: t("Wumin talks to LM Studio") },
});
const ORDER: SetupStepId[] = ["forge", "lmstudio", "civitai", "models", "assistant_model", "assistant_server"];

type Stage = "welcome" | SetupStepId | "finish";

export function stepTone(s: SetupStep): "done" | "skipped" | "working" | "repair" | "todo" {
  if (s.needs_repair) return "repair";
  if (s.state === "working") return "working";
  if (s.state === "ready") return "done";
  if (s.saved === "skipped") return "skipped";
  return "todo";
}

/** Setup, shown over the app the first time (and from Settings, or to repair one broken part later). */
export function Onboarding() {
  const s = useSetup();
  if (!s.open) return null;
  // a fresh start each time it opens (a different step may be asked for)
  return <SetupScreen key={`${s.open}:${s.focusStep ?? ""}:${s.status ? 1 : 0}`} />;
}

function SetupScreen() {
  const s = useSetup();
  const { status, open, focusStep } = s;
  const repair = open === "repair";
  const steps = useMemo(() => new Map((status?.steps ?? []).map((x) => [x.id, x])), [status]);
  const visible: SetupStepId[] = repair ? ORDER.filter((id) => status?.attention.includes(id) || id === focusStep) : ORDER;
  const firstTodo = (st: SetupStatus | null): Stage => {
    const todo = ORDER.find((id) => { const x = st?.steps.find((y) => y.id === id); return x && x.state !== "ready" && !x.saved; });
    return todo ?? "finish";
  };
  const [stage, setStage] = useState<Stage>(() => (focusStep ?? (repair ? visible[0] ?? "welcome"
    : status?.started_at ? firstTodo(status) : "welcome")));

  const idx = typeof stage === "string" ? visible.indexOf(stage as SetupStepId) : -1;
  // Forward goes to the next part that still needs something: parts already working are shown as Ready in the list
  // and don't have to be clicked through.
  const next = () => {
    const after = visible.slice(idx + 1).find((id) => { const x = steps.get(id); return x && x.state !== "ready" && !x.saved; });
    setStage(after ?? (repair ? "welcome" : "finish"));
  };
  const back = () => setStage(idx > 0 ? visible[idx - 1] : "welcome");

  return (
    <div className="onboarding" role="dialog" aria-modal="true" aria-label={t("Set up Wumin")}>
      <aside className="ob-rail">
        <div className="ob-brand"><Seal size={26} /><span>{t("Wumin")}</span></div>
        <ol className="ob-steps">
          {!repair && <li><button className={`ob-step${stage === "welcome" ? " current" : ""}`} onClick={() => setStage("welcome")}>
            <StepMark tone="done" n={0} welcome /><span><b>{t("Welcome")}</b></span></button></li>}
          {visible.map((id, i) => {
            const st = steps.get(id);
            const tone = st ? stepTone(st) : "todo";
            return (
              <li key={id}>
                <button className={`ob-step${stage === id ? " current" : ""}`} onClick={() => setStage(id)} aria-current={stage === id ? "step" : undefined}>
                  <StepMark tone={tone} n={i + 1} />
                  <span><b>{STEP_META()[id].title}</b><small>{toneLabel(tone, st)}</small></span>
                </button>
              </li>
            );
          })}
        </ol>
        <div className="ob-rail-foot">
          {repair ? <button className="btn quiet" onClick={s.closeSetup}>{t("Back to Wumin")}</button>
            : <LaterButton />}
        </div>
      </aside>
      <main className="ob-main">
        <div className="ob-pane" key={String(stage)}>
          {!status && <div className="ob-loading" aria-busy="true"><div className="steps-line" role="progressbar" aria-label={t("Looking")}><i /></div>
            <p className="hint">{t("Looking at what's already on this computer…")}</p></div>}
          {status && stage === "welcome" && (repair ? <RepairDone onClose={s.closeSetup} /> : <Welcome status={status} onStart={() => setStage(firstTodo(status) === "finish" ? "forge" : firstTodo(status))} onFinish={() => setStage("finish")} />)}
          {status && stage === "finish" && <Finish status={status} />}
          {status && typeof stage === "string" && steps.get(stage as SetupStepId) && (
            <StepFrame step={steps.get(stage as SetupStepId)!} onNext={next} onBack={back} repair={repair}>
              {stage === "forge" && <ForgeStep step={steps.get("forge")!} onDone={next} />}
              {stage === "lmstudio" && <LmStudioStep step={steps.get("lmstudio")!} />}
              {stage === "civitai" && <CivitaiStep step={steps.get("civitai")!} />}
              {stage === "models" && <ModelsStep step={steps.get("models")!} />}
              {stage === "assistant_model" && <AssistantModelStep step={steps.get("assistant_model")!} />}
              {stage === "assistant_server" && <ConnectStep step={steps.get("assistant_server")!} />}
            </StepFrame>
          )}
        </div>
      </main>
    </div>
  );
}

function toneLabel(tone: ReturnType<typeof stepTone>, st?: SetupStep): string {
  if (tone === "done") return t("Ready");
  if (tone === "repair") return t("Needs a fix");
  if (tone === "working") return t("Working…");
  if (tone === "skipped") return t("Skipped");
  if (st?.state === "blocked") return t("Waiting on an earlier step");
  return st?.required ? t("Needed") : t("Optional");
}

function StepMark({ tone, n, welcome }: { tone: ReturnType<typeof stepTone>; n: number; welcome?: boolean }) {
  if (welcome) return <span className="ob-mark seal-mark" aria-hidden><Seal size={14} color="currentColor" /></span>;
  return (
    <span className={`ob-mark ${tone}`} aria-hidden>
      {tone === "done" ? <svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" /></svg>
        : tone === "repair" ? "!" : tone === "skipped" ? <svg viewBox="0 0 16 16"><path d="M4 8h8" /></svg> : n}
    </span>
  );
}

function LaterButton() {
  const s = useSetup();
  const { client } = useEngine();
  const [ask, setAsk] = useState(false);
  if (!ask) return <button className="btn quiet" onClick={() => setAsk(true)}>{t("Set up later")}</button>;
  return (
    <div className="ob-later">
      <p className="hint">{t("Wumin remembers what's done. You can come back from Settings → Setup and tour at any time.")}</p>
      <div className="row">
        <button className="btn small" onClick={() => setAsk(false)}>{t("Stay")}</button>
        <button className="btn small primary" onClick={() => { void client?.setupComplete().then((st) => s.setStatus(st)).catch(() => {}); s.closeSetup(); }}>
          
          {t("Close setup")}</button>
      </div>
    </div>
  );
}

function StepFrame({ step, children, onNext, onBack, repair }: { step: SetupStep; children: ReactNode; onNext: () => void; onBack: () => void; repair: boolean }) {
  const { client } = useEngine();
  const s = useSetup();
  const [busy, setBusy] = useState(false);
  const meta = STEP_META()[step.id];
  const ready = step.state === "ready";
  const markAnd = async (status: "done" | "skipped") => {
    if (!client) return;
    setBusy(true);
    try {
      s.setStatus(await client.setupStep(step.id, status));
      onNext();
    } catch (e) {
      s.setStatus((await s.refresh(true)) ?? s.status!);
      if (status === "done") onNext();
      void e;
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="ob-step-pane">
      <header className="ob-head">
        <p className="ob-kicker">{step.required ? t("Needed to make pictures") : t("Optional, recommended")}</p>
        <h1>{meta.title}</h1>
        <p className={`ob-state ${ready ? "ok" : step.needs_repair || step.state === "attention" ? "bad" : ""}`} role="status">
          <span className="dot" />{step.summary}
        </p>
      </header>
      <div className="ob-body">{children}</div>
      <footer className="ob-foot">
        {!repair && <button className="btn quiet" onClick={onBack}>{t("Back")}</button>}
        <div className="spacer" />
        {!step.required && !ready && <button className="btn quiet" disabled={busy} onClick={() => void markAnd("skipped")}>{t("Skip for now")}</button>}
        {step.required && !ready && step.state !== "working" && (
          <button className="btn quiet" disabled={busy} onClick={onNext} data-tip={t("You can come back to this. Wumin can't make pictures until it's done.")}>{t("Not now")}</button>)}
        {step.state === "working" && <button className="btn" onClick={onNext}>{t("Carry on while it works")}</button>}
        {ready && <button className="btn primary" disabled={busy} onClick={() => void markAnd("done")} data-autofocus>{repair ? t("Done") : t("Continue")}</button>}
      </footer>
    </section>
  );
}

function Welcome({ status, onStart, onFinish }: { status: SetupStatus; onStart: () => void; onFinish: () => void }) {
  const ready = status.steps.filter((x) => x.state === "ready");
  const all = ready.length === status.steps.length;
  return (
    <section className="ob-welcome">
      <div className="ob-lang"><LanguagePicker /></div>
      <Seal size={56} className="ob-welcome-seal" />
      <h1>{t("Welcome to Wumin")}</h1>
      <p className="ob-lead">{t("Wumin paints pictures on your own computer from a sentence you write. Nothing is sent to a server, and nothing costs per picture.")}</p>
      <p className="ob-lead dim">{t("First it needs a few programs and models. Wumin installs and checks most of them itself, and shows you the rest step by step.")}</p>
      <ul className="ob-glance">
        {status.steps.map((x) => (
          <li key={x.id} className={x.state === "ready" ? "ok" : ""}>
            <StepMark tone={stepTone(x)} n={ORDER.indexOf(x.id) + 1} />
            <span><b>{STEP_META()[x.id].title}</b> <span className="dim">{x.state === "ready" ? t("Already here") : STEP_META()[x.id].sub}</span></span>
          </li>
        ))}
      </ul>
      <div className="ob-welcome-actions">
        {all ? (
          <><button className="btn primary large" onClick={onFinish} data-autofocus>{t("Everything's here. Continue")}</button>
            <button className="btn quiet" onClick={onStart}>{t("Look through the steps anyway")}</button></>
        ) : (
          <><button className="btn primary large" onClick={onStart} data-autofocus>{ready.length ? t("Set up the remaining {v}", { v: status.steps.length - ready.length }) : t("Start setting up")}</button>
            {ready.length > 0 && <span className="hint">{t("{length} of {length2} are already set up on this computer.", { length: ready.length, length2: status.steps.length })}</span>}</>
        )}
      </div>
    </section>
  );
}

function Finish({ status }: { status: SetupStatus }) {
  const s = useSetup();
  const { client } = useEngine();
  const can = status.can_make_images;
  const close = async (tour: boolean) => {
    try { s.setStatus(await client!.setupComplete()); } catch { /* the next look picks it up */ }
    if (tour) s.startTour(0);
    else {
      try { await client?.tutorial({ dismissed_at: Date.now() / 1000 }); } catch { /* the tour just stays available */ }
      s.closeSetup();
    }
  };
  return (
    <section className="ob-welcome ob-finish">
      <Seal size={56} className="ob-welcome-seal" />
      <h1>{can ? t("Ready to paint") : t("Almost there")}</h1>
      <ul className="ob-glance">
        {status.steps.map((x) => (
          <li key={x.id} className={x.state === "ready" ? "ok" : ""}>
            <StepMark tone={stepTone(x)} n={ORDER.indexOf(x.id) + 1} />
            <span><b>{STEP_META()[x.id].title}</b> <span className="dim">{x.summary}</span></span>
          </li>
        ))}
      </ul>
      {!can && <p className="ob-lead dim">{t("Pictures need the image engine and at least one starter model. Downloads that are still running finish in the background.")}</p>}
      <div className="ob-welcome-actions">
        <button className="btn primary large" onClick={() => void close(true)} data-autofocus>{t("Show me how to make a picture")}</button>
        <button className="btn quiet" onClick={() => void close(false)}>{t("I'll explore on my own")}</button>
      </div>
      <p className="hint">{t("The short tour and this setup are always in Settings → Setup and tour.")}</p>
    </section>
  );
}

function RepairDone({ onClose }: { onClose: () => void }) {
  return (
    <section className="ob-welcome ob-finish">
      <Seal size={48} className="ob-welcome-seal" />
      <h1>{t("All fixed")}</h1>
      <p className="ob-lead dim">{t("Everything that needed attention is working again.")}</p>
      <div className="ob-welcome-actions"><button className="btn primary large" onClick={onClose} data-autofocus>{t("Back to Wumin")}</button></div>
    </section>
  );
}
