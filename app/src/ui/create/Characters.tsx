import { useCallback, useEffect, useState } from "react";
import type { Character, CharacterInput, CharacterKind, ScenePosition } from "@contracts/engine-api";
import { EngineRequestError } from "../../engine/client";
import { useEngine } from "../../engine/EngineContext";
import { MAX_SCENE_CHARACTERS } from "../../workspace/draft";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Dialog, EmptyState, IconButton, Section, Select, type SelectOption } from "../controls";

import { t } from "../../i18n";

const POSITIONS = (): Array<{ value: ScenePosition; label: string }> => ([
  { value: "", label: t("Anywhere") }, { value: "left", label: t("Left") }, { value: "center", label: t("Middle") },
  { value: "right", label: t("Right") }, { value: "foreground", label: t("In front") }, { value: "background", label: t("Behind") },
]);
const KINDS = (): Array<{ value: CharacterKind; label: string }> => ([
  { value: "woman", label: t("Woman") }, { value: "man", label: t("Man") }, { value: "girl", label: t("Girl") },
  { value: "boy", label: t("Boy") }, { value: "other", label: t("Other") },
]);

/** Saved characters, loaded once and refreshed after any change. */
function useCharacters() {
  const { client } = useEngine();
  const [list, setList] = useState<Character[] | null>(null);
  const refresh = useCallback(async () => {
    if (!client) return;
    try { setList(await client.characters()); } catch { setList((l) => l ?? []); }
  }, [client]);
  useEffect(() => { void refresh(); }, [refresh]);
  return { list: list ?? [], loaded: list !== null, refresh };
}

/** "Characters" in Create: who is in this picture, where they stand, what they do. */
/** "black" + "{v} hair" -> "black hair"; "long black hair in a ponytail" stays as written (no "hair" twice). */
export function withWord(value: string, phrase: (v: string) => string): string {
  const word = phrase("").trim().toLowerCase();
  // Chinese and Japanese: the noun's last character is enough ("黑色长发" already says hair; "の髪" -> "髪")
  const core = /[\u3040-\u9fff]/.test(word) ? word.slice(-1) : word;
  return core && value.toLowerCase().includes(core) ? value : phrase(value);
}

export function CharactersSection({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  const { draft, dispatch, catalog } = useWorkspace();
  const { list, refresh } = useCharacters();
  const [managing, setManaging] = useState<false | { edit?: string }>(false);
  const byId = new Map(list.map((c) => [c.id, c]));
  const placed = draft.scene.characters;
  const addOpts: SelectOption[] = list.filter((c) => !placed.some((p) => p.id === c.id))
    .map((c) => ({ value: c.id, label: c.name, note: c.appearance || undefined }));
  const draftLoras = new Set(draft.loras.filter((l) => l.enabled).map((l) => l.id));
  const loraName = (id: string) => catalog?.loras.find((l) => l.id === id)?.display_name ?? id;

  return (<>
    <Section title={t("Characters")} open={open} onToggle={onToggle}
             tip={t("Saved characters in this picture. Your description sets the scene; each character is described on their own.")}
             action={<button className="link" onClick={() => setManaging({})}>{t("Manage")}</button>}
             summary={placed.length
               ? <>{placed.map((p) => <span key={p.id} className="chip-s">{byId.get(p.id)?.name ?? t("Missing")}</span>)}</>
               : <span className="sum-muted">{t("None: your description says who is in the picture")}</span>}>
      {placed.map((p) => {
        const c = byId.get(p.id);
        return (
          <div className="char-row" key={p.id}>
            <div className="char-row-top">
              <b>{c?.name ?? t("Character not found")}</b>
              <Select label={c?.name ? t("Where {v} is", { v: c.name }) : t("Where this character is")} value={p.position} className="char-pos"
                      options={POSITIONS().map((o) => ({ value: o.value, label: o.label }))}
                      onChange={(v) => dispatch({ type: "sceneSet", id: p.id, patch: { position: v as ScenePosition } })} />
              <IconButton label={t("Take out of this picture")} className="tiny" onClick={() => dispatch({ type: "sceneRemove", id: p.id })}>
                <path d="M4 4l8 8M12 4l-8 8" />
              </IconButton>
            </div>
            <input className="input" placeholder={t("Doing what? (drawing a sword, sitting on a wall)")} value={p.action} maxLength={200}
                   aria-label={t("What {v} is doing", { v: c?.name ?? "the character" })}
                   onChange={(e) => dispatch({ type: "sceneSet", id: p.id, patch: { action: e.target.value } })} />
            <input className="input" placeholder={t("Expression (optional)")} value={p.expression} maxLength={100}
                   aria-label={c?.name ? t("{v}'s expression", { v: c.name }) : t("The character's expression")}
                   onChange={(e) => dispatch({ type: "sceneSet", id: p.id, patch: { expression: e.target.value } })} />
            {c && c.loras.length > 0 && (
              <div className="char-loras">
                {c.loras.map((l) => draftLoras.has(l.id)
                  ? <span key={l.id} className="chip-s" data-tip={t("In this picture's LoRAs")}>{t("{v} (in use)", { v: loraName(l.id) })}</span>
                  : <button key={l.id} className="btn small" data-tip={t("Adds {v} at {weight} to this picture's LoRAs", { v: loraName(l.id), weight: l.weight })}
                            onClick={() => dispatch({ type: "loraAdd", id: l.id, weight: l.weight })}>{t("Use {v}", { v: loraName(l.id) })}</button>)}
              </div>
            )}
          </div>
        );
      })}
      {placed.length >= 2 && (
        <input className="input" placeholder={t("How they interact (optional): facing each other, back to back")} maxLength={300}
               value={draft.scene.interaction} aria-label={t("How the characters interact")}
               onChange={(e) => dispatch({ type: "sceneInteraction", text: e.target.value })} />
      )}
      <div className="row">
        {addOpts.length > 0 && placed.length < MAX_SCENE_CHARACTERS
          ? <Select label={t("Add a character")} value={null} placeholder={t("Add a character")} options={addOpts}
                    onChange={(id) => dispatch({ type: "sceneAdd", id })} />
          : <span className="hint">{list.length === 0 ? t("No characters yet.") : placed.length >= MAX_SCENE_CHARACTERS ? t("Up to {MAX_SCENE_CHARACTERS} per picture.", { MAX_SCENE_CHARACTERS }) : ""}</span>}
        <button className="btn small" onClick={() => setManaging({ edit: "new" })}>{t("New character")}</button>
      </div>
      {placed.length >= 2 && (
        <p className="hint">{t("Each character gets their own sentence in the prompt. The image engine can't pin a description to one part of the picture, so looks can still mix between characters, more often the more alike they are.")}</p>
      )}
    </Section>
    {/* outside the Section: "Manage" works while the section is collapsed too */}
    {managing && <CharactersDialog initialEdit={managing.edit} list={list} onChanged={refresh} onClose={() => setManaging(false)} />}
  </>);
}

const EMPTY: CharacterInput = {
  name: "", kind: "woman", appearance: "", hair: "", eyes: "", skin: "", build: "", clothing: "", accessories: "",
  features: "", notes: "", custom: [], loras: [], reference_history_id: null,
};

/** Create, edit, duplicate and delete saved characters. */
function CharactersDialog({ list, initialEdit, onChanged, onClose }: {
  list: Character[]; initialEdit?: string; onChanged: () => Promise<void>; onClose: () => void;
}) {
  const { client } = useEngine();
  const { catalog, dispatch, draft } = useWorkspace();
  const [editing, setEditing] = useState<{ id: string | null; data: CharacterInput } | null>(
    initialEdit === "new" ? { id: null, data: { ...EMPTY } } : null);
  const [err, setErr] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try { await fn(); await onChanged(); } catch (e) { setErr(e instanceof EngineRequestError ? e.friendly : String(e)); }
  };
  const save = () => editing && run(async () => {
    if (editing.id) await client!.updateCharacter(editing.id, editing.data);
    else await client!.createCharacter(editing.data);
    setEditing(null);
  });
  const set = (patch: Partial<CharacterInput>) => setEditing((e) => (e ? { ...e, data: { ...e.data, ...patch } } : e));
  const loraOpts: SelectOption[] = (catalog?.loras ?? []).map((l) => ({ value: l.id, label: l.display_name, note: l.category }));

  if (editing) {
    const d = editing.data;
    const text = (k: keyof CharacterInput, label: string, ph: string, max = 200) => (
      <label className="field">
        <span className="label">{label}</span>
        <input className="input" value={d[k] as string} placeholder={ph} maxLength={max}
               onChange={(e) => set({ [k]: e.target.value } as Partial<CharacterInput>)} />
      </label>
    );
    return (
      <Dialog title={editing.id ? (d.name ? t("Edit {name}", { name: d.name }) : t("Edit character")) : t("New character")} onClose={() => setEditing(null)} wide
              footer={<><button className="btn" onClick={() => setEditing(null)}>{t("Cancel")}</button><div className="spacer" />
                <button className="btn primary" disabled={!d.name.trim()} onClick={() => void save()}>{t("Save character")}</button></>}>
        <div className="char-form">
          {text("name", t("Name"), "Mei", 60)}
          <div className="field">
            <span className="label">{t("Who")}</span>
            <Select label={t("Who")} value={d.kind || "other"} options={KINDS()} onChange={(v) => set({ kind: v as CharacterKind })} />
          </div>
          <label className="field wide">
            <span className="label">{t("Appearance")}</span>
            <input className="input" value={d.appearance} maxLength={400} placeholder={t("a young swordswoman, tall and lean")}
                   onChange={(e) => set({ appearance: e.target.value })} />
          </label>
          {text("hair", t("Hair"), t("long black hair in a high ponytail"))}
          {text("eyes", t("Eyes"), t("red"))}
          {text("skin", t("Skin"), t("pale, light brown, dark brown…"))}
          {text("build", t("Build"), t("slender, muscular…"))}
          {text("clothing", t("Clothing"), t("a white hanfu with red trim"))}
          {text("accessories", t("Accessories"), t("a jade hairpin, a sword at her hip"))}
          <label className="field wide">
            <span className="label">{t("Other features")}</span>
            <input className="input" value={d.features} maxLength={200} placeholder={t("a thin scar on her left cheek, freckles")}
                   onChange={(e) => set({ features: e.target.value })} />
          </label>
          <div className="field wide">
            <span className="label">{t("Your own attributes")}</span>
            {d.custom.map((c, i) => (
              <div className="row" key={i}>
                <input className="input" value={c.label} placeholder={t("Label")} maxLength={40} aria-label={t("Attribute name")}
                       onChange={(e) => set({ custom: d.custom.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) })} />
                <input className="input" value={c.value} placeholder={t("What the prompt says")} maxLength={200} aria-label={t("Attribute text")}
                       onChange={(e) => set({ custom: d.custom.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)) })} />
                <IconButton label={t("Remove attribute")} className="tiny" onClick={() => set({ custom: d.custom.filter((_, j) => j !== i) })}>
                  <path d="M4 4l8 8M12 4l-8 8" />
                </IconButton>
              </div>
            ))}
            {d.custom.length < 12 && <button className="btn small" onClick={() => set({ custom: [...d.custom, { label: "", value: "" }] })}>{t("Add attribute")}</button>}
          </div>
          <div className="field wide">
            <span className="label">{t("LoRAs for this character")}</span>
            <p className="hint">{t("Saved with the character. They're only added to a picture when you press \"Use\" next to the character in Create.")}</p>
            {d.loras.map((l, i) => (
              <div className="row" key={l.id}>
                <span className="grow">{catalog?.loras.find((x) => x.id === l.id)?.display_name ?? l.id}</span>
                <input className="input num" type="number" step={0.05} min={-5} max={5} value={l.weight} aria-label={t("Weight")}
                       onChange={(e) => set({ loras: d.loras.map((x, j) => (j === i ? { ...x, weight: Number(e.target.value) } : x)) })} />
                <IconButton label={t("Remove LoRA")} className="tiny" onClick={() => set({ loras: d.loras.filter((_, j) => j !== i) })}>
                  <path d="M4 4l8 8M12 4l-8 8" />
                </IconButton>
              </div>
            ))}
            {d.loras.length < 6 && (
              <Select label={t("Add a LoRA")} value={null} placeholder={t("Add a LoRA")} options={loraOpts.filter((o) => !d.loras.some((l) => l.id === o.value))}
                      onChange={(id) => {
                        const w = catalog?.loras.find((x) => x.id === id)?.weight.default ?? 0.8;
                        set({ loras: [...d.loras, { id, weight: w }] });
                      }} />
            )}
          </div>
          <label className="field wide">
            <span className="label">{t("Notes (not used in prompts)")}</span>
            <textarea className="textarea small" value={d.notes} maxLength={1000} onChange={(e) => set({ notes: e.target.value })} />
          </label>
        </div>
        {err && <p className="inline-error">{err}</p>}
      </Dialog>
    );
  }

  return (
    <Dialog title={t("Characters")} onClose={onClose} wide
            footer={<>{list.length > 0 && <button className="btn" onClick={() => setEditing({ id: null, data: { ...EMPTY } })}>{t("New character")}</button>}
              <div className="spacer" /><button className="btn primary" onClick={onClose}>{t("Done")}</button></>}>
      {list.length === 0 && (
        <EmptyState title={t("No characters yet")} action={<button className="btn primary" onClick={() => setEditing({ id: null, data: { ...EMPTY } })}>{t("Create a character")}</button>}>
          
          {t("A character keeps someone's look (face, hair, clothes, even their own LoRA), so they can come back in other pictures and stay recognisable.")}
        </EmptyState>
      )}
      <div className="char-list">
        {list.map((c) => (
          <div className="char-card" key={c.id}>
            <div className="grow">
              <b>{c.name}</b>
              <span className="hint">{[c.appearance, c.hair && withWord(c.hair, (v) => t("{v} hair", { v })), c.eyes && withWord(c.eyes, (v) => t("{v} eyes", { v })), c.clothing].filter(Boolean).join(", ") || t("No details yet")}</span>
            </div>
            <button className="btn small" disabled={draft.scene.characters.some((p) => p.id === c.id) || draft.scene.characters.length >= MAX_SCENE_CHARACTERS}
                    onClick={() => dispatch({ type: "sceneAdd", id: c.id })}>{t("Add to picture")}</button>
            <button className="btn small" onClick={() => {
              const { id: _id, created_at: _c, updated_at: _u, ...data } = c;
              setEditing({ id: c.id, data: { ...EMPTY, ...data } });
            }}>{t("Edit")}</button>
            <button className="btn small" onClick={() => void run(() => client!.duplicateCharacter(c.id))}>{t("Duplicate")}</button>
            {confirmDelete === c.id
              ? <button className="btn small danger" onClick={() => void run(async () => {
                  await client!.deleteCharacter(c.id);
                  dispatch({ type: "sceneRemove", id: c.id });
                  setConfirmDelete(null);
                })}>{t("Delete {name}?", { name: c.name })}</button>
              : <button className="btn small quiet" onClick={() => setConfirmDelete(c.id)}>{t("Delete")}</button>}
          </div>
        ))}
      </div>
      {err && <p className="inline-error">{err}</p>}
    </Dialog>
  );
}
