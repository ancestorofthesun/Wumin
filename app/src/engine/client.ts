import type {
  AppSettings, AppSettingsPatch, Catalog, CredentialStatus, DiscoverDetail, DiscoverPage, Download, DownloadPlan,
  EventsReplay, GenerateRequest, Health, HistoryItem, HistoryPage, HistoryRecord, InspectedFile, Job, Library,
  ModelKind, PresetSummary, ResolvePreview, Status, CommunityPage, PostResource, ResolvedResource,
  Character, CharacterInput, DiscoveryCandidate, SetupStatus, SetupStepId, ForgeInstallState, AssistantDownload,
  TutorialState,
} from "@contracts/engine-api";
import { friendlyError } from "./messages";

export interface EngineEndpoint {
  url: string;          // http://127.0.0.1:<port>
  token: string;
  mediaToken: string;
}

/** A failed engine call, carrying both a calm message for people and the technical detail for "Show details". */
export class EngineRequestError extends Error {
  constructor(
    public readonly status: number,          // HTTP status, 0 = no response at all
    public readonly code: string,
    public readonly friendly: string,
    public readonly technical: string,
    public readonly details?: unknown,
  ) {
    super(friendly);
  }
}

type FetchLike = typeof fetch;

export class EngineClient {
  constructor(private readonly ep: EngineEndpoint, private readonly fetchImpl: FetchLike = fetch.bind(globalThis)) {}

  get endpoint(): EngineEndpoint {
    return this.ep;
  }

  async request<T>(method: string, path: string, body?: unknown, timeoutMs = 30_000): Promise<T> {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    let res: Response;
    try {
      res = await this.fetchImpl(`${this.ep.url}/api/v1${path}`, {
        method,
        headers: {
          Authorization: `Bearer ${this.ep.token}`,
          ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: ctrl.signal,
      });
    } catch (e) {
      const aborted = (e as Error)?.name === "AbortError";
      const code = aborted ? "timeout" : "unreachable";
      throw new EngineRequestError(0, code, friendlyError(code), `${method} ${path}: ${(e as Error)?.message ?? e}`);
    } finally {
      clearTimeout(timer);
    }
    const text = await res.text();
    let data: unknown = undefined;
    try {
      data = text ? JSON.parse(text) : undefined;
    } catch {
      /* non-JSON body */
    }
    if (!res.ok && res.status !== 202) {
      const err = (data as { error?: { code?: string; message?: string; details?: unknown } } | undefined)?.error;
      const code = err?.code ?? `http_${res.status}`;
      throw new EngineRequestError(res.status, code, friendlyError(code, err?.message),
        `${method} ${path} → ${res.status} ${err?.message ?? text.slice(0, 300)}`, err?.details);
    }
    return data as T;
  }

  health() { return this.request<Health>("GET", "/health", undefined, 5_000); }
  status(fresh = false) { return this.request<Status>("GET", `/status${fresh ? "?fresh=1" : ""}`); }
  settings() { return this.request<AppSettings>("GET", "/settings/app"); }
  updateSettings(patch: AppSettingsPatch) { return this.request<AppSettings>("PUT", "/settings/app", patch); }
  presets() { return this.request<PresetSummary[]>("GET", "/presets"); }
  // Stage 4.5: saved characters, and the prompt a request would compile to (no LLM, nothing generated)
  characters() { return this.request<{ characters: Character[] }>("GET", "/characters").then((r) => r.characters); }
  createCharacter(c: CharacterInput) { return this.request<Character>("POST", "/characters", c); }
  updateCharacter(id: string, c: CharacterInput) { return this.request<Character>("PUT", `/characters/${encodeURIComponent(id)}`, c); }
  duplicateCharacter(id: string) { return this.request<Character>("POST", `/characters/${encodeURIComponent(id)}/duplicate`); }
  discoverCharacters(text: string, architecture: string) {
    return this.request<{ candidates: DiscoveryCandidate[] }>("POST", "/characters/discover", { text, architecture }, 30_000);
  }
  deleteCharacter(id: string) { return this.request<{ deleted: string }>("DELETE", `/characters/${encodeURIComponent(id)}`); }
  compilePreview(req: GenerateRequest) {
    return this.request<{ compiled: { positive: string; negative: string; lora_tags: string[]; notes: string[]; character_text: string };
      lora_check: { errors: string[]; warnings: string[] } }>("POST", "/prompt/compile", req);
  }
  jobs(limit = 50) { return this.request<Job[]>("GET", `/jobs?limit=${limit}`); }
  job(id: string) { return this.request<Job>("GET", `/jobs/${encodeURIComponent(id)}`); }
  history(limit = 24) { return this.request<HistoryItem[]>("GET", `/history?limit=${limit}`); }
  /** Any job kind (generate, upscale): the engine validates the body. */
  async submitJob(body: Record<string, unknown>): Promise<Job> {
    return (await this.request<{ job: Job }>("POST", "/jobs", body)).job;
  }
  historyPage(opts: { limit?: number; offset?: number; q?: string; status?: "all" | "done" } = {}) {
    const p = new URLSearchParams({ paged: "1", limit: String(opts.limit ?? 60), offset: String(opts.offset ?? 0),
      status: opts.status ?? "done" });
    if (opts.q) p.set("q", opts.q);
    return this.request<HistoryPage>("GET", `/history?${p.toString()}`);
  }
  historyRecord(id: string) { return this.request<HistoryRecord>("GET", `/history/${encodeURIComponent(id)}`); }
  reveal(id: string) { return this.request<{ revealed: boolean; path: string }>("POST", `/history/${encodeURIComponent(id)}/reveal`); }
  catalog() { return this.request<Catalog>("GET", "/catalog", undefined, 60_000); }
  resolve(preset: string | null, overrides: Record<string, unknown> = {}) {
    return this.request<ResolvePreview>("POST", "/resolve", { preset, overrides });
  }
  savePreset(id: string, data: Record<string, unknown>) {
    return this.request<{ saved: string }>("POST", "/presets", { id, data, overwrite: false });
  }
  eventsAfter(seq: number) { return this.request<EventsReplay>("GET", `/events?after=${seq}`, undefined, 10_000); }

  async submit(req: GenerateRequest): Promise<Job> {
    const r = await this.request<{ job: Job }>("POST", "/jobs", { kind: "generate", ...req });
    return r.job;
  }

  cancel(id: string) { return this.request<Job>("POST", `/jobs/${encodeURIComponent(id)}/cancel`); }

  // ---- Stage 4 ------------------------------------------------------------------------------------------
  library() { return this.request<Library>("GET", "/library", undefined, 60_000); }
  refreshLibrary() { return this.request<{ refreshed: boolean; forge_refreshed: string[]; forge_refresh_waiting: boolean }>("POST", "/library/refresh"); }
  identify(kind: "checkpoint" | "lora", file: string) {
    return this.request<{ profile_id: string | null; created: boolean; architecture?: string }>("POST", "/library/identify", { kind, file }, 600_000);
  }
  /** Show an installed model or LoRA file in Windows Explorer (looked up by name among Forge's files). */
  revealLibraryFile(kind: "checkpoint" | "lora", file: string) {
    return this.request<{ revealed: boolean; path: string }>("POST", "/library/files/reveal", { kind, file });
  }
  /** Delete an installed model or LoRA file from Forge's folder. */
  deleteLibraryFile(kind: "checkpoint" | "lora", file: string) {
    return this.request<{ deleted: string; kind: string; bytes: number }>("POST", "/library/files/delete", { kind, file });
  }
  discoverCivitai(o: { q?: string; kind: "lora" | "checkpoint"; arch?: string; sort?: string; cursor?: string | null }) {
    const p = new URLSearchParams({ kind: o.kind, sort: o.sort ?? "popular" });
    if (o.q) p.set("q", o.q);
    if (o.arch) p.set("arch", o.arch);
    if (o.cursor) p.set("cursor", o.cursor);
    return this.request<DiscoverPage>("GET", `/discover/civitai?${p}`, undefined, 45_000);
  }
  civitaiModel(id: string) { return this.request<DiscoverDetail>("GET", `/discover/civitai/models/${encodeURIComponent(id)}`, undefined, 45_000); }
  civitaiImages(versionId: string, o: { sort?: string; cursor?: string | null } = {}) {
    const p = new URLSearchParams({ sort: o.sort ?? "reactions" });
    if (o.cursor) p.set("cursor", o.cursor);
    return this.request<CommunityPage>("GET", `/discover/civitai/versions/${encodeURIComponent(versionId)}/images?${p}`, undefined, 45_000);
  }
  resolveResources(resources: PostResource[]) {
    return this.request<{ resources: ResolvedResource[] }>("POST", "/discover/civitai/resources", { resources }, 90_000);
  }
  discoverHF(o: { q?: string; kind: "lora" | "checkpoint"; sort?: string }) {
    const p = new URLSearchParams({ kind: o.kind, sort: o.sort ?? "popular" });
    if (o.q) p.set("q", o.q);
    return this.request<DiscoverPage>("GET", `/discover/huggingface?${p}`, undefined, 45_000);
  }
  hfRepo(repo: string) { return this.request<DiscoverDetail>("GET", `/discover/huggingface/repo?repo=${encodeURIComponent(repo)}`, undefined, 45_000); }
  parseLink(link: string) {
    return this.request<{ provider: "civitai" | "huggingface"; model_id?: string; version_id?: string | null; repo?: string; file?: string | null }>(
      "POST", "/discover/link", { link });
  }
  planDownload(body: Record<string, unknown>) { return this.request<DownloadPlan>("POST", "/downloads/plan", body, 60_000); }
  startDownload(body: Record<string, unknown>) { return this.request<Download>("POST", "/downloads", { ...body, confirm: true }, 60_000); }
  downloads() { return this.request<Download[]>("GET", "/downloads"); }
  downloadAction(id: string, action: "pause" | "resume" | "retry" | "cancel") {
    return this.request<Download>("POST", `/downloads/${encodeURIComponent(id)}/${action}`);
  }
  removeDownload(id: string) { return this.request<{ removed: string }>("DELETE", `/downloads/${encodeURIComponent(id)}`); }
  inspectFiles(paths: string[]) { return this.request<{ files: InspectedFile[]; kinds: Record<ModelKind, string> }>("POST", "/install/inspect", { paths }, 60_000); }
  credentials() { return this.request<CredentialStatus>("GET", "/settings/credentials"); }
  setCredential(provider: "civitai" | "huggingface", key: string) {
    return this.request<CredentialStatus>("PUT", "/settings/credentials", { provider, key });
  }
  testCredential(provider: "civitai" | "huggingface") {
    return this.request<{ ok: boolean; message: string }>("POST", "/settings/credentials/test", { provider }, 30_000);
  }
  importImage(png_b64: string, original: Record<string, unknown>) {
    return this.request<{ item: HistoryRecord; created: boolean }>("POST", "/history/import", { png_b64, original }, 120_000);
  }
  dependents(id: string) { return this.request<{ dependents: Array<{ id: string; kind: string; description: string | null }> }>("GET", `/history/${encodeURIComponent(id)}/dependents`); }
  deleteHistory(id: string, force = false) {
    return this.request<{ id: string; deleted_files: string[]; already_missing: string[]; left_behind: string[] }>(
      "DELETE", `/history/${encodeURIComponent(id)}${force ? "?force=1" : ""}`);
  }
  // ---- Phase 3: onboarding ----------------------------------------------------------------------------------------
  setup(fresh = false) { return this.request<SetupStatus>("GET", `/setup${fresh ? "?fresh=1" : ""}`, undefined, 60_000); }
  setupStep(step: SetupStepId, status: "done" | "skipped" | "reset") {
    return this.request<SetupStatus>("POST", `/setup/steps/${step}`, { status }, 60_000);
  }
  setupComplete() { return this.request<SetupStatus>("POST", "/setup/complete", {}, 60_000); }
  setupReopen() { return this.request<SetupStatus>("POST", "/setup/reopen", {}, 60_000); }
  setupForgeUse(path: string) { return this.request<SetupStatus>("POST", "/setup/forge/use", { path }, 60_000); }
  forgeInstall(check?: string) {
    return this.request<ForgeInstallState>("GET", `/setup/forge/install${check ? `?check=${encodeURIComponent(check)}` : ""}`);
  }
  forgeInstallStart(path: string) { return this.request<ForgeInstallState>("POST", "/setup/forge/install", { path }); }
  forgeInstallCancel() { return this.request<ForgeInstallState>("POST", "/setup/forge/install/cancel", {}); }
  forgeAddAdetailer() { return this.request<ForgeInstallState>("POST", "/setup/forge/adetailer", {}); }
  setupCivitaiTest() { return this.request<{ ok: boolean; message: string; setup: SetupStatus }>("POST", "/setup/civitai/test", {}, 45_000); }
  setupModels(models: string[], styles = true) {
    return this.request<{ started: Array<{ file: string; how: string; bytes?: number }>; skipped: Array<{ file: string; why: string }>;
      problems: Array<{ file: string; message: string; reason?: string | null }>; setup: SetupStatus }>(
      "POST", "/setup/models", { models, styles }, 180_000);
  }
  assistantDownload(key: string) { return this.request<AssistantDownload>("POST", "/setup/assistant/download", { key }, 60_000); }
  assistantUse(key: string) { return this.request<SetupStatus>("POST", "/setup/assistant/use", { key }, 60_000); }
  assistantServer() {
    return this.request<{ test: { ok?: boolean; server: boolean; model: string | null; loaded: boolean; message?: string };
      started: boolean; setup: SetupStatus }>("POST", "/setup/assistant/server", {}, 240_000);
  }
  setupOpen(page: "lmstudio" | "civitai_keys" | "civitai_signup") {
    return this.request<{ opened: boolean; url: string }>("POST", "/setup/open", { page });
  }
  tutorial(patch: Partial<TutorialState>) { return this.request<TutorialState>("PUT", "/setup/tutorial", patch); }
  loraThumbUrl(id: string): string {
    return `${this.ep.url}/api/v1/loras/${encodeURIComponent(id)}/thumb?mt=${encodeURIComponent(this.ep.mediaToken)}`;
  }

  previewUrl(url: string): string {
    return `${this.ep.url}/api/v1/preview?u=${encodeURIComponent(url)}&mt=${encodeURIComponent(this.ep.mediaToken)}`;
  }

  /** URL usable directly in <img src>: the media token only opens image routes. */
  presetExampleUrl(presetId: string): string {
    return `${this.ep.url}/api/v1/presets/${encodeURIComponent(presetId)}/example?mt=${encodeURIComponent(this.ep.mediaToken)}`;
  }

  imageUrl(historyId: string): string {
    return `${this.ep.url}/api/v1/history/${encodeURIComponent(historyId)}/image?mt=${encodeURIComponent(this.ep.mediaToken)}`;
  }

  wsUrl(): string {
    return `${this.ep.url.replace(/^http/, "ws")}/api/v1/ws?token=${encodeURIComponent(this.ep.token)}`;
  }
}
