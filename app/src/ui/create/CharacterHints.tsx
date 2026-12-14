import { useEffect, useRef, useState } from "react";
import type { DiscoveryCandidate, DiscoveryResult } from "@contracts/engine-api";
import { fmtBytes } from "../../engine/downloads";
import { useEngine } from "../../engine/EngineContext";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { InstallButton } from "./Styles";

import { t } from "../../i18n";

const WAIT_MS = 1500;

/**
 * Character discovery: when the description names a character, a quiet line under it offers that character's LoRA:
 * "Add" when it is installed, "Install" (after you confirm) when it isn't. Choosing it saves the character in
 * Characters with its LoRA, places them in the picture and turns the LoRA on. Nothing happens without a click.
 */
export function CharacterHints() {
  const { client } = useEngine();
  const w = useWorkspace();
  const text = w.draft.prompt;
  const arch = w.arch?.id;
  const [found, setFound] = useState<DiscoveryCandidate[]>([]);
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const last = useRef("");
  useEffect(() => {
    if (!client || !arch || text.trim().length < 3) { setFound([]); return; }
    const key = `${arch}|${text}`;
    const tmp = window.setTimeout(async () => {
      if (last.current === key) return;
      last.current = key;
      try {
        const r = await client.discoverCharacters(text, arch);
        if (last.current === key) setFound(r.candidates);
      } catch { /* discovery is a convenience: never in the way */ }
    }, WAIT_MS);
    return () => window.clearTimeout(tmp);
  }, [client, arch, text]);

  const add = async (cand: DiscoveryCandidate, loraId: string) => {
    if (!client) return;
    const prof = w.catalog?.loras.find((l) => l.id === loraId);
    const weight = prof?.weight.default ?? 0.8;
    const existing = (await client.characters()).find((c) => c.name.toLowerCase() === cand.name.toLowerCase());
    const ch = existing ?? await client.createCharacter({
      name: cand.name.slice(0, 60), kind: "", appearance: "", hair: "", eyes: "", skin: "", build: "", clothing: "",
      accessories: "", features: "", notes: cand.series ? t("From {series}. Found through Civitai.", { series: cand.series }) : t("Found through Civitai."),
      custom: [], loras: [{ id: loraId, weight }], reference_history_id: null,
    });
    w.dispatch({ type: "sceneAdd", id: ch.id });
    w.dispatch({ type: "loraAdd", id: loraId, weight });
    setDismissed((d) => new Set(d).add(cand.name.toLowerCase()));
    w.toast(t("{name} is in Characters and placed in this picture, with their LoRA on.", { name: cand.name }), "ok");
  };

  const shown = found.filter((c) => !dismissed.has(c.name.toLowerCase()) && c.results.length);
  if (!shown.length) return null;
  return (
    <div className="char-hints" aria-live="polite">
      {shown.map((c) => {
        const r: DiscoveryResult = c.results[0];
        const inUse = r.installed_id && w.draft.loras.some((l) => l.id === r.installed_id && l.enabled);
        if (inUse) return null;
        return (
          <div className="char-hint" key={c.name}>
            <span><b>{c.name}</b>{" "}
              <span className="hint">{r.installed_id ? t("has a LoRA you already have") : t("has a LoRA on Civitai: {name}{v}", { name: r.name, v: r.bytes ? `, ${fmtBytes(r.bytes)}` : "" })}</span>
            </span>
            {r.installed_id
              ? <button className="btn small" onClick={() => void add(c, r.installed_id!)}>{t("Add to Characters")}</button>
              : r.version_id && <InstallButton small label={t("Install")} items={[{ versionId: r.version_id, name: r.name, bytes: r.bytes }]}
                                               onDone={(ids) => { if (ids[0]) void add(c, ids[0]); }} />}
            <button className="link" aria-label={t("Hide the suggestion for {name}", { name: c.name })}
                    onClick={() => setDismissed((d) => new Set(d).add(c.name.toLowerCase()))}>{t("Not now")}</button>
          </div>
        );
      })}
    </div>
  );
}
