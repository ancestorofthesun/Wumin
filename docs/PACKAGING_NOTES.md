# Packaging notes (Windows release)

Wumin 1.0.0 ships for Windows only, as one installer, `WuminSetup.exe`. macOS and Linux are out of scope for this
release.

## Building the installer

On a Windows PC, from the repository root (full steps in [BUILDING.md](BUILDING.md)):

```
python tools\build_release.py
```

Output: `dist\WuminSetup.exe`. The script prints its size and SHA-256. It:

1. Downloads the python.org **embeddable Python 3.13.17** (pinned with its SHA-256 in
   `tools/python_runtime.lock.json`) and checks the hash.
2. Assembles `app/src-tauri/resources/runtime/`: `python/` (the embeddable runtime, `._pth` extended with `..`) and
   `engine/` (the engine's source, without caches or logs), then pre-compiles it with relative paths (`-p wumin`) so
   no development path is written into the `.pyc` files.
3. Imports the engine with the bundled runtime in a minimal environment (no PATH Python, no PYTHON* variables).
4. Runs `tools/audit_release.py` on the runtime. The build stops on any audit problem (`--probe` keeps going).
5. Runs `npm run tauri -- build --bundles nsis` and copies the result to `dist\WuminSetup.exe`.

Requirements on the build PC: Node and npm, Rust (stable), Python 3.11+ to run the build script. Tauri's bundler
downloads NSIS and the WebView2 bootstrapper on the first build. None of these are needed on users' PCs.

## What the installer is

| | |
|---|---|
| File | `dist\WuminSetup.exe` |
| Size | about 14 MB (each release lists its exact size and SHA-256) |
| Installs to | `%LOCALAPPDATA%\Wumin` (per user, no administrator rights) |
| Installed size | about 29.5 MB, 260 files |
| Contents | `wumin.exe` (Tauri app with the UI), `runtime\python` (embeddable Python 3.13.17), `runtime\engine`, `uninstall.exe` |
| Shortcuts | Start menu `Wumin\Wumin`, desktop `Wumin` |
| Uninstall entry | Settings → Apps: "Wumin", version 1.0.0 |
| Installer languages | English, Spanish, French, Swedish, Chinese (Simplified), Japanese, Korean (picked at the start) |
| WebView2 | Bootstrapper embedded: installed only if Windows doesn't have it (Windows 10/11 normally do) |

The installed app needs no Python, Git or uv on the PC: the engine runs on the bundled Python with `-I -X utf8`, and
the app removes `PYTHON*` variables before starting it. Release builds never look at the development folder.

## Where user data lives (kept across upgrade, repair and uninstall)

- `%LOCALAPPDATA%\com.wumin.desktop\`: settings, history database, profiles, downloads, logs, caches, the app's
  WebView data.
- `Pictures\Wumin\`: generated images.
- Windows Credential Manager: provider keys (Civitai, Hugging Face).

The install folder holds only program files, so an upgrade (running a newer `WuminSetup.exe`), a repair (running the
same one again) or an uninstall never touches the data. The uninstaller has an unticked "delete app data" box;
it deletes the data folder only when you tick it.

## Never ship personal LoRAs

The installer contains no LoRA or model files, and the build never reads Forge's `models\Lora` folder.

- `engine/profiles/builtin/loras/` holds exactly the 15 profiles the curated presets and adjustment controls need
  (table below). `tests/test_release_content.py` fails if any other profile, preset or trait is shipped.
- Test-only LoRA profiles (invented names), two test presets and their traits live in
  `tests/fixtures/dev_profiles/`. Only the tests load them (`LIS_EXTRA_PROFILES_DIR`); they are not in the runtime.
- `tools/audit_release.py` checks the runtime and an installed copy for: `data`/`tests` folders, databases, logs,
  settings and credential files, any LoRA name from the test fixtures, development paths (any `C:\Users\<name>\` folder,
  `C:\Projects`, cloud paths), and that the shipped LoRA set equals what the presets and adjustments use.

## The 11 curated style presets

Each preset's LoRA is downloaded from its original page when the user clicks Install. Nothing is bundled.

| Family | Model | LoRA profile | Civitai version |
|---|---|---|---|
| Anime Through the Lens | Anima | Anima_in_real_update_v2_epoch_20 | 3202009 |
| Flat Color | Anima | anima-base-1-flat-color-v3 | 2947255 |
| Madruga3D | Anima | madruga3d_style_Anima_v1_animab_resume-000019 | 2947300 |
| MeMaAni | Anima | MeMaAni V2 C | 3309374 |
| Painterly (Chiaroscuro, Impasto, Impressionism) | Anima | anima-base-1-painterly-v2 | 2955844 |
| Wumin's Enhanced | Anima | anima-highres-aesthetic-boost (weight 0.6) | 2855073 |
| Marvel Rivals | Illustrious | AMarvelRivals_style-06 | 1279391 |
| Xu Er Thick Paint | Illustrious | 绪儿 厚涂构图光影质感增强V3 | 1278054 |
| Disney Golden Age | Illustrious | Golden_Age_StyleIllustV1 | 2165461 |
| Breath of the Wild | Illustrious | ZeldaBotWXL_Style-12 | 1461900 |
| Pixel Art | Illustrious | pixel-Illustrius + Pixel-Art Style v4 (Skormino) | 1352325 + 1936862 |

Painterly ships as three preset files (Chiaroscuro, Impasto, Impressionism), so the 11 curated styles are 13 preset
files. The plain "Anima Default" and "Illustrious Default" presets use the starter models with no LoRA. Four more
plain defaults (SDXL, Pony, NoobAI, SD 1.5) apply only when you add a checkpoint of that family yourself. In total
`engine/profiles/builtin/presets/` holds 19 presets: 13 style presets and 6 plain defaults.

Adjustment controls: Light (Anima, `Dark_Slider_Anima`), Age (Illustrious, `StS_Age_Slider_Illustrious_v1`), Skin tone
(Illustrious, `Skin color slider - Illustrious`).

## What Wumin installs on demand (downloaded, never bundled)

- **Forge Neo** from GitHub (`Haoming02/sd-webui-forge-classic`, branch `neo`) into `C:\Wumin\Forge-Neo` by default
  (the user can pick another folder). Wumin uses its own portable MinGit and uv, downloaded into its data folder
  (`tools\`), and falls back to the PC's Git and uv only if that download fails. Because Forge exits at start without
  Git, Wumin puts its portable MinGit on Forge's PATH (or tells GitPython to stay quiet).
- **Face & Hands (ADetailer)** with Forge Neo: `Haoming02/ADetailer-Neo` pinned at commit `af228eb`, fetched into
  Forge's `extensions/adetailer`. Its own `install.py` adds `ultralytics` and `mediapipe` to Forge's Python on the
  first launch. The four detectors (`face_yolov8n/s.pt`, `hand_yolov8n/s.pt`) come from Hugging Face `Bingsu/adetailer`
  into `models/adetailer` and are checked against their published SHA-256. Forge is then started once and must list
  ADetailer among its scripts before the step counts as done. Installs made earlier get **Add Face & Hands**.
  Wumin changes one line of the extension (`lib_adetailer/ui.py`): ADetailer-Neo builds a dropdown from
  `checkpoints_list[0]`, which raises `IndexError` on a fresh Forge with no checkpoint yet, and Forge then skips the
  extension's controls for that session. The guard is the same as upstream's open PR #8; remove it (`ADETAILER_PATCH`
  in `engine/setup/forge_installer.py`) once upstream fixes it. The setup check reports extension, initialization,
  detectors, Forge's script list and the controls separately.
- **Style LoRAs** for the curated styles are offered on the starter-models step (on by default, listed separately
  from the models with their sizes) and checked against Forge's own LoRA list, not just "the download finished".
- **Starter models:** Anima (Civitai 2945208, with its text encoder and VAE from Hugging Face
  `circlestone-labs/Anima`) and WAI-Illustrious v17 (Civitai 2883731).
- **Prompt assistant model** in LM Studio, by hardware: `lmstudio-community/Qwen3.5-9B-GGUF` or `Qwen3.5-4B-GGUF`,
  Q4_K_M.
- **LM Studio** is not bundled or silently installed: it has its own installer and terms. Onboarding opens its
  download page and shows every click with real screenshots (LM Studio 0.4.31).

## Code signing and antivirus

The installer and `wumin.exe` are **not code-signed**. On first run, Windows SmartScreen shows "Windows protected
your PC" until the file builds reputation; users choose "More info" → "Run anyway". Options for a public release:

- An OV or EV code-signing certificate (EV gives SmartScreen reputation immediately), set in
  `tauri.conf.json` → `bundle.windows.certificateThumbprint` / `signCommand`, signing both `wumin.exe` and the
  installer.
- Azure Trusted Signing (lower cost, needs an identity-verified Azure account).

Antivirus notes: the installer is a standard NSIS package; the app starts `python.exe` (bundled) with no console
window and talks to it on `127.0.0.1` with a random token. Unsigned NSIS installers are sometimes flagged by
heuristic engines; signing is the fix. Submitting the signed build to Microsoft's malware analysis portal before
release is recommended.

## Guide images

Onboarding's guide screenshots are in `app/public/guide/`. Each is a real capture of the external site or program,
annotated, with personal details removed. The LM Studio pictures show version 0.4.31 (December 2026). Retake them if LM Studio's or Civitai's pages change.

## Licences

Wumin is MIT-licensed. Bundled third-party components: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
