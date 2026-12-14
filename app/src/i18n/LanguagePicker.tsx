import { useEngine } from "../engine/EngineContext";
import { Select } from "../ui/controls";
import { LANGUAGES, setLanguage, t, useLanguage, type Lang } from "./index";

/** Choose Wumin's language. Applied at once; saved in Wumin's settings so it survives restarts. */
export function LanguagePicker({ className }: { className?: string }) {
  const lang = useLanguage();
  const { client, setSettings } = useEngine();
  const change = async (v: string) => {
    setLanguage(v as Lang);
    if (!client) return;
    try { setSettings(await client.updateSettings({ ui: { language: v as Lang } })); } catch { /* kept locally; saved next time */ }
  };
  return (
    <Select label={t("Language")} value={lang} className={className} onChange={(v) => void change(v)}
            options={LANGUAGES.map((l) => ({ value: l.code, label: l.name, note: l.english }))} />
  );
}
