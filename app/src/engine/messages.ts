import { t, tx } from "../i18n";
/**
 * What people read when something goes wrong. Calm, specific, never blaming; the technical text stays available
 * under "Show details". Keyed by the engine's error codes (engine/errors.py and engine/api/server.py).
 */
const MESSAGES: Record<string, string> = {
  unreachable: tx("Wumin lost its connection to the engine. It will try again in a moment."),
  timeout: tx("That took longer than expected. You can try again."),
  unauthorized: tx("Wumin's engine didn't recognise this window. Restarting the engine usually fixes this."),
  busy: tx("Wumin is busy with another image. Try again when it has finished."),
  validation_error: tx("Something in those settings isn't quite right."),
  config_error: tx("One of Wumin's settings needs attention."),
  forge_not_found: tx("Wumin couldn't find Forge on this PC. Let's check the installation."),
  forge_error: tx("Wumin couldn't connect to Forge. Let's check the installation."),
  forge_launch_error: tx("Forge didn't start. Wumin can show you what it reported."),
  service_unavailable: tx("A part of Wumin isn't available right now."),
  lmstudio_error: tx("The prompt assistant (LM Studio) isn't responding. You can still generate without it."),
  model_not_available: tx("That model isn't installed."),
  structured_output_error: tx("The prompt assistant gave an answer Wumin couldn't use. Try again, or generate without it."),
  generation_error: tx("The image couldn't be finished."),
  not_found: tx("Wumin couldn't find that anymore."),
  cancelled: tx("Stopped."),
  shutdown: tx("Wumin was closing before this could start."),
  engine_already_running: tx("Wumin is already running in another window."),
  engine_exited: tx("Wumin's engine stopped unexpectedly."),
  python_not_found: tx("Wumin couldn't find the Python runtime it needs."),
  engine_start_timeout: tx("Wumin's engine is taking unusually long to start."),
  unexpected: tx("Something unexpected happened."),
};

/** Engine errors whose message is already written for people (Stage 4): shown as the engine wrote it. */
const AS_WRITTEN = new Set(["user_error", "provider_error", "download_error", "insufficient_disk_space", "duplicate",
  "has_dependents", "preview_unavailable", "busy"]);

export function friendlyError(code: string, fallback?: string): string {
  if (AS_WRITTEN.has(code) && fallback && fallback.length < 400) return fallback;
  const m = MESSAGES[code];
  return m ? t(m) : (fallback && fallback.length < 140 ? fallback : t("Something didn't go as planned."));
}
