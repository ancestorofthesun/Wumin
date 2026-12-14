/**
 * Wumin engine API contract (engine 0.4.x, /api/v1).
 *
 * Hand-maintained mirror of what engine/api/server.py returns. The Python test tests/test_contracts.py checks the
 * engine's real responses against contracts/required-fields.json, which lists the same fields as these types,
 * so the two cannot drift silently.
 */

export type JobState = "queued" | "running" | "completed" | "cancelled" | "failed";
export type JobKind = "generate" | "interpret" | "upscale";
export type JobStage = "forge_ready" | "settings" | "assisting" | "intent" | "prompt_compiled" | "generating" | null;

export interface EngineError {
  code: string;
  message: string;
  hint?: string | null;
  details?: unknown;
}

export interface ProgressData {
  progress?: number;      // 0..1, as reported by Forge
  step?: number;
  steps?: number;
  eta_s?: number | null;
  job?: string;
}

export interface GenerateResult {
  history_id: string;
  image: { path: string; width: number; height: number; bytes: number };
  seed: number;
  positive: string;
  negative: string;
  timings: Record<string, number>;
  safety: Record<string, unknown>;
  warnings: string[];
  recommendations: Array<Record<string, unknown>>;
}

export interface Job {
  id: string;
  kind: JobKind;
  state: JobState;
  stage: JobStage;
  request: Record<string, unknown>;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  progress: ProgressData;
  history_id: string | null;
  result: GenerateResult | Record<string, unknown> | null;
  error: EngineError | null;
  cancel_requested: boolean;
  position: number | null;   // 0 = running, 1.. = place in line, null = finished
}

export type EngineEventType =
  | "state" | "job" | "log" | "forge" | "settings" | "assist" | "intent" | "advice" | "prompt" | "progress" | "done" | "error";

export interface EngineEvent {
  seq: number;
  type: EngineEventType;
  job_id: string;
  job_kind: JobKind;
  t: number;
  data: Record<string, unknown>;
}

export interface EventsReplay {
  instance_id: string;
  last_seq: number;
  events: EngineEvent[];
  complete: boolean;       // false: some events were already dropped; re-read /jobs instead
}

export interface Health {
  ok: boolean;
  version: string;
  pid: number;
  uptime_s: number;
  queue_idle: boolean;
  instance_id: string;
  last_seq: number;
}

export interface Status {
  forge: {
    path?: string;
    running?: boolean;
    instance?: { url: string; port: number; owned: boolean } | null;
    error?: EngineError;
    [k: string]: unknown;
  };
  lmstudio: { url: string; server_running: boolean; loaded_llms?: string[]; installed_llms?: string[] };
  gpu: { memory_used_mib?: number; memory_free_mib?: number; memory_total_mib?: number; [k: string]: unknown } | null;
  arbiter_strategy: string;
  queue: { idle: boolean; jobs: Job[] };
  instance_id: string;
  last_seq: number;
  cached: boolean;
  took_ms: number;
}

export interface UiSettings {
  mode: "simple" | "advanced" | null;
  onboarding_completed: boolean;
  recommendations_enabled: boolean;
  theme: "dark" | "light";
  reduce_motion: boolean;
  reduce_transparency: boolean;
  /** Wumin's interface language; null until the user picks one (then the computer's language is used). */
  language: "en" | "es" | "fr" | "sv" | "zh-CN" | "ja" | "ko" | null;
  exit_choice_made: boolean;     // the user has answered "keep the image engine running after closing?"
}

export interface AppSettings {
  schema_version: number;
  forge: { path: string | null; preferred_port: number; startup_timeout_s: number; idle_stop_minutes: number;
           idle_unload_minutes?: number;
           stop_owned_on_exit: boolean | null; stop_owned_after_job: boolean };
  lmstudio: { url: string | null; model: string | null; context_length: number };
  arbiter: { strategy: "sequential" | "coexist" };
  outputs: { dir: string | null };
  prompt: { default_negative: string };
  generation?: { content: "safe" | "mature" };   // final milestone; children and teenagers are always safe
  downloads: { concurrency: number; temp_dir: string | null; show_mature_previews: boolean; show_nsfw: boolean };
  ui: UiSettings;
  effective: { outputs_dir: string; data_dir: string };
}

export type AppSettingsPatch = {
  [S in keyof Omit<AppSettings, "schema_version" | "effective">]?: Partial<AppSettings[S]>;
};

export interface PresetSummary {
  id: string;
  name?: string;
  description?: string;
  architecture?: string;
  source: "builtin" | "user";
}

export interface HistoryItem {
  id: string;
  created_at: string;
  status: string;
  description: string | null;
  preset: string | null;
  width: number | null;
  height: number | null;
  seed: number | null;
  image_path: string | null;
  checkpoint?: string | null;
  sampler?: string | null;
  scheduler?: string | null;
  steps?: number | null;
  cfg_scale?: number | null;
  shift?: number | null;
  loras?: LoraOverride[] | null;
  positive?: string | null;
  negative?: string | null;
  /** Stage 4: what the entry is, and which image it was made from. */
  kind?: "generated" | "import" | "img2img" | "inpaint" | "upscale" | null;
  source_id?: string | null;
}

/** GET /history?paged=1&status=done&q=&limit=&offset= */
export interface HistoryPage { items: HistoryItem[]; offset: number; limit: number; total: number }

/** GET /history/{id}: the full record (settings holds resolved settings, provenance and Stage 2 options). */
export interface HistoryRecord extends HistoryItem {
  updated_at: string;
  intent: Record<string, unknown> | null;
  recommendations: LoraRecommendation[] | null;
  settings: {
    settings?: Record<string, unknown>;
    provenance?: Record<string, string>;
    warnings?: string[];
    mode?: string;
    source_history_id?: string | null;
    denoise?: number | null;
    hires?: HiresOptions | null;
    dynamic?: boolean;
    dynamic_mode?: DynamicMode | null;
    dynamic_tags?: string[];
    refine?: RefineOptions | null;
    negative_user?: string | null;      // the user's negative prompt, verbatim
    negative_added?: string[];          // appended from the description ("no hat")
    phases?: { groups: Array<{ name: string; areas: number }>; hires_pass: boolean; seconds: Record<string, number> };
    inpaint?: { full_res: boolean; mask_blur: number } | null;
    upscale?: { upscaler: string; scale: number; from: [number, number] };
    [k: string]: unknown;
  } | null;
  infotext: string | null;
  timings: Record<string, number> | null;
  error: EngineError | null;
}

export type DynamicMode = "action" | "neutral" | "scenery" | "calm";
export interface RefineOptions { faces: boolean; hands: boolean }
export interface HiresOptions { scale?: number; upscaler?: string; denoise?: number; steps?: number }

/** Advice from the prompt assistant. Never applied by the engine; the app adds a LoRA only when the user approves. */
export interface LoraRecommendation {
  type: "suggest_lora" | "possible_conflict" | "weight_change" | "note";
  lora_id: string | null;
  suggested_weight: number | null;
  reason: string;
  applied: false;
}

export interface ArchitectureInfo {
  id: string;
  display_name: string;
  defaults: Record<string, string | number>;
  ranges: Record<string, [number, number]>;
  aspect_buckets: Record<string, [number, number]>;
  dimension_multiple: number;
  dialect_notes?: string;
  has_shift: boolean;
}

export interface CheckpointInfo {
  id: string; display_name: string; architecture: string; file: string;
  installed: boolean | null;    // null: Forge folder not readable
}

export interface LoraInfo {
  id: string;
  file: string | null;
  display_name: string;
  architecture: string | null;  // null: no profile, compatibility unknown
  category: string;
  triggers: string[];
  weight: { default: number; min: number; max: number };
  training_tags: string[];
  composition_hint: string | null;
  example_settings: Record<string, unknown>;
  notes: string[];
  description: string;
  civitai: { modelId?: number; versionId?: number; version?: string };
  content_rating: Record<string, unknown>;
  evidence: Record<string, string>;
  installed: boolean | null;
  bytes: number | null;
  profiled: boolean;
}

export interface PresetInfo extends PresetSummary { settings: Record<string, unknown>; checkpoint?: string | null; style?: StyleInfo;
  /** Phase 3: an example picture exists (curated styles, and plain presets that have one) */
  has_example?: boolean }

/** Final milestone: a style preset's extra information (curated or the user's own). */
export interface StyleInfo {
  family: string; family_name: string; variant?: string | null; summary: string; llm: string; source?: string | null;
  has_example: boolean; lora_ids: string[];
  missing: Array<{ lora: string; civitai_version_id: number | string | null; weight: number; name?: string; bytes?: number }>;
}

export interface RefineCapability {
  available: boolean;
  reason: string | null;
  faces: string | null;         // detector model file, or null when not installed
  hands: string | null;
}

export interface ForgeOptions {
  samplers: string[]; schedulers: string[]; upscalers: string[];
  source: "live" | "cached" | "none";
  saved_at?: number;
}

/** GET /catalog: everything the workspace needs, without starting Forge. */
export interface Catalog {
  default_negative: string;     // Settings > prompt > default_negative: what "Things to avoid" starts from
  architectures: Record<string, ArchitectureInfo>;
  checkpoints: CheckpointInfo[];
  unprofiled_checkpoints: string[];
  presets: PresetInfo[];
  loras: LoraInfo[];
  forge_options: ForgeOptions;
  refine: RefineCapability;
  user_defaults: Record<string, unknown>;
  /** Stage 4.5: slider controls backed by an installed, tested slider LoRA. */
  adjustments?: Adjustment[];
}

export interface Adjustment {
  id: string; label: string; architecture: string; lora: string | null;   // null: works by wording alone
  control?: "age" | "skin_tone";                   // appearance controls; absent for Light
  stops?: Array<{ id: string; label: string; weight: number; tags: string[] }>;
  installed?: boolean;                             // false: the LoRA exists for this family but isn't installed yet
  civitai_version_id?: number; name?: string; bytes?: number;
  low_label: string; high_label: string;           // what the two ends do, in plain words
  weights: { low_end: number; high_end: number };  // LoRA weight at the control's -1 and +1 (tested)
  activation: string[];                            // words the creator recommends adding, if any (never added by Wumin)
  confidence: "tested" | "published";
  evidence: string[];
}

/** POST /resolve {preset, overrides}: the settings a preset + model start from. */
export interface ResolvePreview {
  settings: Record<string, any>;
  provenance: Record<string, string>;
  required_modules: string[];
  architecture: string;
  warnings: string[];
  checkpoint_profile: string;
  /** Stage 4: the preset actually used (another family's model switches to that family's default preset). */
  preset_used?: string;
}

export interface LoraOverride { id: string; weight?: number }

export interface GenerateRequest {
  kind?: "generate";
  description: string;
  preset?: string | null;
  overrides?: Record<string, unknown> & { loras?: LoraOverride[] };
  assist?: "auto" | "on" | "off";
  llm_model?: string | null;
  mode?: "txt2img" | "img2img" | "inpaint";
  source_history_id?: string;
  init_image_b64?: string;
  mask_b64?: string;
  denoise?: number;
  hires?: HiresOptions;
  inpaint_full_res?: boolean | "auto";      // inpaint: repaint the marked area at full detail and paste it back
  mask_blur?: number;                // inpaint: edge softness in pixels (0-64)
  dynamic?: boolean;                 // "Dynamic composition"
  refine?: RefineOptions | null;     // "Face & Hands"
  scene?: SceneRequest;              // Stage 4.5: saved characters placed in the picture
  appearance?: { age?: string; skin_tone?: string } | null;   // final milestone: appearance controls (stop ids)
  inpaint_mode?: InpaintMode;        // Stage 4.5: how the marked area is repainted
}

// ---- Stage 4.5: characters, inpaint modes ------------------------------------------------------------------
export type CharacterKind = "" | "woman" | "man" | "girl" | "boy" | "other";
export interface Character {
  id: string; name: string; kind: CharacterKind; appearance: string; hair: string; eyes: string; skin: string;
  build: string; clothing: string; accessories: string; features: string; notes: string;
  custom: Array<{ label: string; value: string }>;
  loras: Array<{ id: string; weight: number }>;
  reference_history_id: string | null;
  created_at?: number; updated_at?: number;
}
export type CharacterInput = Omit<Character, "id" | "created_at" | "updated_at">;
export type ScenePosition = "" | "left" | "right" | "center" | "foreground" | "background";
export interface SceneRequest {
  characters: Array<{ id: string; position: ScenePosition; action: string; expression: string }>;
  interaction: string;
}
export type InpaintMode = "auto" | "precise" | "soft" | "regenerate";

/** Error body of every non-2xx response. */
export interface ErrorBody { error: { code: string; message: string; details?: unknown } }

// ---- Stage 4: library, discovery, downloads ---------------------------------------------------------------
export type ModelKind = "checkpoint" | "lora" | "vae" | "text_encoder" | "upscaler" | "embedding";

export interface HardwareFit {
  level: "good" | "slow" | "heavy" | "unknown";
  label: string;
  estimate: true;
  need_gb?: number;
  vram_gb?: number;
  notes?: string[];
}

export interface LibraryCheckpoint {
  id: string | null;                 // profile id (null until identified)
  file: string;
  bytes: number | null;
  display_name: string;
  architecture: string;
  architecture_label: string;
  format?: string;
  evidence?: string;
  notes: string[];
  status: "ready" | "needs_identify" | "unsupported" | "missing" | "missing_parts";
  why: string | null;
  civitai: { modelId?: number | null; versionId?: number | null; version?: string | null; base_model?: string | null };
  description?: string;
  preview?: string | null;
  source?: string | null;
  loaded: boolean;
  fit: HardwareFit | null;
}

export interface Library {
  checkpoints: LibraryCheckpoint[];
  components: Record<"vae" | "text_encoder" | "upscaler", Array<{ file: string; bytes: number | null; architecture: string }>>;
  forge_loaded: string | null;
  hardware: { vram_bytes: number | null; gpu: string | null; ram_bytes: number | null };
  folders: Record<ModelKind, string>;
  pending_forge_refresh: string[];
}

export interface DiscoverImage { url: string; width?: number; height?: number }

export interface DiscoverItem {
  provider: "civitai" | "huggingface";
  id: string;
  name: string;
  type: string;
  creator: string;
  tags: string[];
  architecture: string;
  architecture_guess?: string;
  base_model?: string | null;
  downloads?: number | null;
  likes?: number | null;
  nsfw?: boolean;
  real_person?: boolean;
  gated?: boolean | string;
  cover: DiscoverImage | null;
  latest_version?: { id: string; name: string; base_model: string | null; architecture: string; bytes: number | null } | null;
  url: string;
  compat?: { ok: boolean | null; label: string };
  /** Installed files that are exact copies of one of this model's files (by checksum). */
  installed?: string[];
}

export interface DiscoverFile {
  id?: number | string;
  name: string;
  path?: string;
  bytes: number;
  format?: string;
  precision?: string | null;
  size_variant?: string | null;
  primary?: boolean;
  sha256?: string | null;
  usable?: boolean;
  kind?: ModelKind | null;
  why?: string;
  note?: string;
  installed_as?: string | null;
}

export interface CivitaiVersion {
  id: string;
  name: string;
  base_model: string | null;
  architecture: string;
  published?: string;
  trained_words: string[];
  description: string;
  files: DiscoverFile[];
  images: DiscoverImage[];
  hidden_images: number;
  early_access?: boolean;
}

export interface DiscoverDetail extends DiscoverItem {
  description?: string;
  versions?: CivitaiVersion[];
  files?: DiscoverFile[];
  readme?: string;
  license?: string | null;
  skipped_files?: number;
  diffusers_layout?: boolean;
  revision?: string | null;
}

export interface DiscoverPage { items: DiscoverItem[]; next_cursor: string | null; nsfw?: boolean }

/** A resource named in someone's post (model, LoRA, embedding), as they listed it. */
export interface PostResource { name: string | null; type: string | null; weight: number | null; version_id: string | null; hash: string | null }

/** The generation data someone shared with their picture. Plain, bounded values from an untrusted source. */
export interface PostMeta {
  prompt: string;
  negative: string | null;
  seed: number | null;
  steps: number | null;
  cfg: number | null;
  sampler: string | null;
  scheduler: string | null;
  clip_skip: number | null;
  width: number | null;
  height: number | null;
  model: string | null;
  hires: { upscaler: string | null; scale: number | null; steps: number | null; denoise: number | null } | null;
  resources: PostResource[];
  face_fix: boolean;
  more: [string, string][];
}

export interface CommunityImage {
  id: string;
  thumb: string;
  full: string | null;
  width: number | null;
  height: number | null;
  user: string | null;
  level: number;
  reactions: number;
  page: string;
  meta: PostMeta | null;
}

export interface CommunityPage { items: CommunityImage[]; hidden: number; next_cursor: string | null; nsfw: boolean }

/** A post's resource looked up on Civitai, with whether you already have it. */
export interface ResolvedResource {
  name: string | null;
  weight: number | null;
  found: boolean;
  why?: string;
  version_id?: string;
  model_id?: string;
  model_name?: string;
  version_name?: string;
  type?: string;
  architecture?: string;
  installed_as?: string | null;
  lora_id?: string | null;
  checkpoint_id?: string | null;
  bytes?: number | null;
  downloadable?: boolean;
  trained_words?: string[];
}

export interface DownloadPlan {
  source: "civitai" | "huggingface" | "local";
  kind: ModelKind;
  title: string;
  file_name: string;
  total: number;
  expected_sha256: string | null;
  architecture: string | null;
  architecture_label: string;
  destination: string;
  free_bytes: number;
  reserve_bytes: number;
  enough_space: boolean;
  hash_available: boolean;
  resumable: boolean;
  duplicate_of: string | null;
  name_taken: boolean;
  fit: HardwareFit | null;
  usable_in_wumin?: boolean;
  large: boolean;
  notes: string[];
  detected?: { kind: string; architecture: string; evidence: string } | null;
  provider: Record<string, string>;
}

export type DownloadState = "queued" | "downloading" | "copying" | "verifying" | "installing" | "paused" | "completed" | "failed" | "cancelled";

export interface Download {
  id: string;
  source: "civitai" | "huggingface" | "local";
  kind: ModelKind;
  title: string;
  file_name: string;
  state: DownloadState;
  bytes_done: number;
  total: number;
  rate_bps: number | null;
  eta_s: number | null;
  error: { message: string; reason: string } | null;
  created: number;
  updated: number;
  resumable: boolean;
  notes: string[];
  result: { path?: string | null; file?: string; sha256?: string; duplicate_of?: string | null; profile_id?: string | null } | null;
  architecture: string | null;
  provider: Record<string, string>;
  delete_original: boolean;
  verified: "sha256" | "header" | null;
  expected_sha256: string | null;
}

export interface InspectedFile {
  path: string | null;
  name: string;
  bytes?: number;
  format?: string;
  kind?: ModelKind | "unknown";
  architecture?: string;
  architecture_label?: string;
  evidence?: string;
  notes?: string[];
  error?: string | null;
  status: "ok" | "choose_kind" | "unsupported" | "already_installed" | "missing";
  destination?: string;
  name_taken?: boolean;
  enough_space?: boolean;
  fit?: HardwareFit;
}

export interface CredentialStatus {
  backend: string;
  civitai: { set: boolean; hint: string | null; error?: string };
  huggingface: { set: boolean; hint: string | null; error?: string };
}

/** Events without a sequence number: downloads and library changes (not part of the job replay log). */
export type SideEvent =
  | { type: "download"; download: Download }
  | { type: "library_changed"; kind?: string; file?: string; forge_refreshed?: string[] }
  | { type: "history_deleted"; id: string }
  | ({ type: "setup_forge" } & ForgeInstallState)
  | ({ type: "setup_llm" } & AssistantDownload);

// ---- final milestone: character discovery ----------------------------------------------------------------------
export interface DiscoveryResult {
  installed_id?: string | null; model_id?: string; version_id?: string; name: string; version?: string;
  trained_words: string[]; bytes?: number; downloads?: number; page?: string;
}
export interface DiscoveryCandidate { name: string; series: string | null; why: string; results: DiscoveryResult[]; error: string | null }

// ---- Phase 3: onboarding ------------------------------------------------------------------------------------------
export type SetupStepId = "forge" | "lmstudio" | "civitai" | "models" | "assistant_model" | "assistant_server";
export type SetupState = "ready" | "missing" | "attention" | "working" | "blocked";

export interface ForgeInstallState {
  status: "idle" | "running" | "failed" | "done" | "cancelled" | "interrupted";
  target?: string; phase?: string | null; message?: string; detail?: string; error?: string | null; hint?: string | null;
  log?: string; done?: string[]; running: boolean; started?: number; finished?: number;
  /** set when only some phases run (adding Face & Hands to a Forge that is already set up) */
  only?: string[] | null;
  phases: Array<{ id: string; label: string; done: boolean }>;
  check?: { ok: boolean; why: string | null; free_bytes?: number; needs_bytes?: number; resume?: boolean };
}

export interface AssistantModelChoice {
  key: string; label: string; repo: string; quant: string; approx_bytes: number; vram_gib: number; summary: string;
}

export interface AssistantDownload {
  status: "idle" | "running" | "done" | "failed"; key?: string; label?: string; bytes?: number; total?: number;
  rate_bps?: number | null; message?: string; hint?: string | null;
}

export interface StarterFile {
  id: string; label: string; kind: string; file_name: string; approx_bytes: number; source: "civitai" | "huggingface";
  state: "installed" | "missing" | "queued" | "downloading" | "verifying" | "installing" | "paused" | "failed";
  installed_as: string | null;
  /** style LoRAs: the curated styles or sliders that use this file */
  uses?: string[] | null;
  job: { id: string; state: string; bytes_done: number; total: number; rate_bps: number | null; eta_s: number | null;
         error: { message: string } | null } | null;
}

export interface StarterModel {
  id: string; label: string; family: string; summary: string;
  state: "installed" | "missing" | "partial" | "working" | "paused" | "failed"; files: StarterFile[];
  /** the LoRA files its curated styles and sliders use (the style presets themselves are always installed) */
  styles: { state: StarterModel["state"]; files: StarterFile[]; presets: string[] };
}

export interface SetupStep {
  id: SetupStepId; required: boolean; state: SetupState; summary: string;
  saved: "done" | "skipped" | null; saved_at: number | null; needs_repair: boolean;
  // forge
  path?: string | null; version?: string | null; default_target?: string; configured?: boolean;
  found?: Array<{ path: string; is_neo: boolean; set_up: boolean; version: string | null }>; install?: ForgeInstallState;
  face_hands?: { available: boolean; reason: string | null; faces: string | null; hands: string | null };
  // lmstudio
  download_url?: string; app_path?: string | null; cli?: boolean; opened_once?: boolean;
  // civitai
  hint?: string | null; verified?: boolean; keys_url?: string;
  // models
  models?: StarterModel[];
  // assistant
  recommendation?: { choice: AssistantModelChoice; why: string; alternatives: AssistantModelChoice[];
                     hardware: { vram_gib: number | null; ram_gib: number | null } };
  job?: AssistantDownload; installed?: string[]; model?: string | null; url?: string;
}

export interface TutorialState { step: number; completed_at: number | null; dismissed_at: number | null; started_at: number | null }

export interface SetupStatus {
  steps: SetupStep[]; completed_at: number | null; started_at: number | null; tutorial: TutorialState;
  choices: Record<string, unknown>; can_make_images: boolean; attention: SetupStepId[]; show_onboarding: boolean;
}
