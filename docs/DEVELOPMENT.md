# Wumin developer guide

This is the technical reference for the engine, its local API and the desktop app. Users start with the
[README](../README.md). The engine uses the Python standard library only; in development it runs on any Python 3.13,
and the installed app ships its own copy.

## Quick start (Windows)

```bat
tools\engine.bat doctor        :: read-only environment report
tools\engine.bat status        :: Forge / LM Studio / GPU state
tools\engine.bat models        :: what Forge and LM Studio offer
tools\engine.bat generate "A young martial artist standing beneath a moonlit forest canopy" --preset anima-default
```

Images and metadata go to `data\outputs\YYYY\YYYY-MM-DD\<job>.png` + `.json`; history lives in `data\history.sqlite3`.

## Commands

| Command | Purpose |
|---|---|
| `doctor` | Read-only environment diagnostics |
| `status` | Running Forge (attached or engine-owned), stale Forge processes, LM Studio, VRAM |
| `models [--start-forge]` | Checkpoints, modules, LoRAs, samplers, schedulers, upscalers, LLMs |
| `generate "text" [--preset id] [--lora name:w] [--steps/--width/--height/--seed/--cfg/--shift/--sampler/--scheduler] [--assist auto/on/off]` | Full job |
| `intent "text" [--lora ..]` | LLM intent + advisory recommendations only |
| `config show [--preset id] [...]` | Resolved settings with the layer each value came from |
| `forge status/start/stop/cleanup [--yes]` | Manage Forge; `cleanup` stops leftover, unresponsive Forge processes only after `--yes` |
| `llm list/load/unload` | LM Studio models |
| `llm plan <publisher/repo> [--quant Q4_K_M]` | Show what a Hugging Face download would fetch (sizes, disk space) |
| `llm download <publisher/repo> --yes` | Resumable, SHA-256 verified download into LM Studio's models folder |
| `llm fallback <publisher/repo> --yes` | Let LM Studio's own downloader fetch it |
| `presets list/show/duplicate/delete/save` | Workflow presets (built-ins are read-only) |
| `defaults show/set/unset key value [--architecture anima]` | Your persistent defaults |
| `history list/show <id>` | Generation history |
| `serve [--port N]` | Local HTTP + WebSocket API (127.0.0.1 only; random port by default) |
| `llm verify <publisher/repo>` | Re-hash an engine-downloaded model against Hugging Face's SHA-256 |
| `llm profile <key> [--cycle]` | Measure load time, VRAM/RAM, speed; `--cycle` also tests the arbiter round trip |
| `llm bench --models a,b [--repeats 2]` | Same golden prompts through each model, scored |
| `calibrate <lora>/all [--weights ..]` | Fixed-seed LoRA weight sweep into `data\calibration\` |
| `selftest interrupt` | Live check that interrupting a generation works |
| `selftest api [--llm key]` | Live API test: guards, queue, WebSocket, cancel, safety |
| `selftest workflows` | Live txt2img, hires fix, img2img, inpaint, upscale |

## Local API

Start it with `tools\start_api.bat` (or `tools\engine.bat serve`). It listens on `127.0.0.1` only, on a random port.
The URL and a per-session token are written to `data\run\api.json` while it runs; the file is deleted on shutdown.
Every request needs `Authorization: Bearer <token>`. The WebSocket takes `?token=` because browsers cannot set
headers on one. The Host header must be the loopback address (DNS-rebinding guard), and an `Origin` is accepted only
from loopback or Tauri. Bodies are capped at 1 MiB. No endpoint takes a file path or runs a command.

| Method | Path (`/api/v1` + …) | |
|---|---|---|
| GET | `/health`, `/status` | liveness; Forge/LM Studio/GPU/queue state |
| GET / POST | `/forge`, `/forge/start`, `/forge/stop` | stop only affects a Forge the engine launched |
| GET / POST | `/lmstudio`, `/lmstudio/unload` | |
| GET | `/models[?start_forge=1]`, `/profiles` | enumeration; LoRA catalogue |
| GET / PUT | `/defaults` | `{key, value, architecture?}`; `value: null` unsets |
| GET / POST / DELETE | `/presets`, `/presets/{id}`, `/presets/{id}/duplicate` | built-ins are read-only |
| POST | `/prompt/compile` | deterministic preview: settings + provenance, LoRA check, prompts, Forge payload. No GPU |
| POST | `/prompt/interpret[?wait=s]` | LLM intent via the GPU queue; recommendations are never applied |
| POST | `/jobs` | `kind: generate` (txt2img / img2img / inpaint / hires) or `kind: upscale` → 202 + job |
| GET / POST | `/jobs`, `/jobs/{id}[?events=1]`, `/jobs/{id}/cancel` | state, stage, progress, position |
| GET | `/history`, `/history/{id}`, `/history/{id}/image` | images only from the app's outputs folder |
| GET | `/ws?token=` | WebSocket: every job event (`state`, `progress`, `intent`, `prompt`, `done`, `error`…); send `{"subscribe": job_id}` to filter |
| POST | `/shutdown` | |

Generate body: `{description, preset?, overrides?, assist: auto|on|off, llm_model?, mode: txt2img|img2img|inpaint,
source_history_id? | init_image_b64?, mask_b64?, denoise?, hires?: {scale, upscaler, denoise, steps}}`.

**Job queue.** One GPU job at a time, in order, with these states: `queued → running → completed | cancelled | failed`.
- Cancelling a queued job removes it.
- Cancelling a running job interrupts Forge. No image is kept, and history records the job as `cancelled`.
- Each job has a timeout. A timed-out job is interrupted and marked `failed` (`timeout`).
- A job that crashes never stops the worker.
- On start-up, history rows left half-way by a killed process are marked `interrupted`.
- The engine-owned Forge stays running between jobs. Two optional settings in `app_settings.json`, both off by
  default: `forge.idle_stop_minutes` and `forge.stop_owned_on_exit`. A Forge you started yourself is never stopped.

## Behaviour guarantees

* **One Forge.** Attaches to a running Forge API if there is one. Otherwise launches its own with
  `--nowebui --api --no-prompt-history --api-server-stop` (no browser, no `params.txt` writes) on a free port.
  It never launches a second copy, and only ever stops a Forge it started itself.
* **No Forge settings writes.** Checkpoint and modules go through per-request `override_settings`;
  `POST /sdapi/v1/options` is never called.
* **params.txt:** never read, written, snapshotted or restored by the engine (see `engine/jobs/generate.py`).
* **LLM is advisory.** It extracts the intent of your description. LoRA suggestions come back as separate
  `recommendations` and are never applied. A deterministic compiler builds the prompt.
* **Presets outrank the LLM.** A preset's `intent_locks` (e.g. composition, setting, lighting) make the compiler ignore
  those intent fields and drop matching LLM tags.
* **VRAM arbiter (`sequential`).** It unloads Forge's checkpoint if the LLM needs room, and unloads the LLM
  before every generation.
* **Your files are safe.** Outputs are created with exclusive mode, so nothing is ever overwritten.
  Downloads never overwrite a different existing file.

## Configuration precedence

`engine fallbacks < architecture profile < checkpoint profile < user defaults (global < per-architecture) < preset < per-generation override`,
then constraints (required modules, value ranges, dimension multiples) are enforced.

Files: `data\config\app_settings.json`, `data\config\user_defaults.json`, `data\config\presets\*.json`,
`data\profiles\<kind>\*.json` (user overrides of built-in profiles in `engine\profiles\builtin`).

## Release build and languages

See [BUILDING.md](BUILDING.md) for the Windows installer and [PACKAGING_NOTES.md](PACKAGING_NOTES.md) for what it
contains. Localization (seven languages) is described in [CONTRIBUTING.md](../CONTRIBUTING.md#translations).

## Tests

`tools\run_tests.bat` (or `python -m unittest discover -s tests -t .`) runs the offline suite against fake
Forge / LM Studio / Hugging Face servers. Tests never reach the internet (only 127.0.0.1).

## Layout

```
engine/
  api/service.py        facade used by CLI (and later the desktop app)
  config/               layered settings, presets, user defaults
  diagnostics/          doctor
  forge/                install detection, process manager (attach/launch/cleanup), client, payload
  hardware/             system, gpu (nvidia-smi), dev tools, VRAM arbiter
  api/server.py         local HTTP + WebSocket API (validate.py: request checks, smoke.py: live self-tests)
  jobs/generate.py      end-to-end pipeline (txt2img, hires fix, img2img, inpaint)
  jobs/queue.py         single-GPU job queue (+ interpret and upscale runners)
  jobs/preview.py       deterministic compile preview
  calibration.py        LoRA weight sweeps
  lmstudio/             detection, client, Hugging Face downloader, profile (hardware), benchmark
  profiles/             registry + built-in architecture/checkpoint/LoRA/preset profiles
  prompting/            intent schema + extraction, compiler, LoRA validation
  storage/              history (SQLite), PNG verification
tools/                  doctor.py, engine.bat, runners
tests/                  offline test suite
docs/                   user and developer documentation
data/                   (created at runtime) config, outputs, history, logs
```

## Desktop app

`app/` holds the Tauri 2 + React/TypeScript desktop app; `contracts/` the shared API types.
The app starts the engine itself as a hidden process (`python -m engine serve --ready-json --parent-pid …`):
- the token is created by the app and passed in an environment variable;
- the port comes back on one JSON line;
- the engine stops by itself if the app disappears;
- only one engine runs per data folder.

| | |
|---|---|
| `cd app && npm ci && npm test` | install the frontend and run its unit tests |
| `cd app && npx tauri dev` | run the desktop app against the engine in this folder |
| `tools\run_tests.bat` | engine test suite |
| `python tools\build_release.py` | the Windows installer (see [BUILDING.md](BUILDING.md)) |
