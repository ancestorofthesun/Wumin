<h1 align="center">Wumin</h1>

<p align="center">
  <b>Make anime-style pictures on your own Windows PC by describing them in plain words.</b><br>
  Wumin sets up the free tools it needs, runs them for you in the background, and keeps everything on your computer.
</p>

<p align="center">
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-c0392b?style=flat-square">
  <img alt="NVIDIA graphics card" src="https://img.shields.io/badge/GPU-NVIDIA-555?style=flat-square">
  <img alt="Runs locally" src="https://img.shields.io/badge/runs-on%20your%20PC-c0392b?style=flat-square">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

<p align="center">
  <b>English</b> ·
  <a href="docs/readme/README.es.md">Español</a> ·
  <a href="docs/readme/README.fr.md">Français</a> ·
  <a href="docs/readme/README.sv.md">Svenska</a> ·
  <a href="docs/readme/README.zh-CN.md">简体中文</a> ·
  <a href="docs/readme/README.ja.md">日本語</a> ·
  <a href="docs/readme/README.ko.md">한국어</a>
</p>

<!-- SCREENSHOT: docs/screenshots/create.png — the Create screen with a finished picture, a description and a curated style selected -->

---

## What Wumin is

Wumin is a desktop app for local AI image generation. You write what you want to see ("a swordswoman resting under a
plum tree at dusk"), pick a style, and Wumin paints it on your graphics card. Nothing is sent to an online image
service.

Under the hood Wumin drives two free programs:

- **[Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo)** paints the pictures. Wumin installs it
  for you, starts it when needed and stops it when you're done.
- **[LM Studio](https://lmstudio.ai)** (optional) runs a small language model that turns your description into a
  prompt the image model understands. Without it, Wumin builds the prompt from your words and the style's own tags.

Wumin is Windows only.

## Features

- **Describe, don't tag.** Write in ordinary sentences; the prompt assistant works out subject, setting, framing and
  mood and builds the prompt. Each picture's details show the exact prompt Wumin sent.
- **11 curated styles** for two model families: on **Anima**, Anime Through the Lens, Flat Color, Madruga3D, MeMaAni,
  Painterly and Wumin's Enhanced; on **Illustrious XL**, Marvel Rivals, Xu Er Thick Paint, Disney Golden Age, Breath of
  the Wild and Pixel Art. Plus a plain default for each model. Save any style as your own.
- **Simple controls** for things that usually need tags or LoRAs: light (Anima), age and skin tone (Illustrious).
- **Characters** you can save and reuse, with each character described in its own sentence.
- **Gallery** with full settings for every picture, image-to-image, inpainting (paint over a part to change it) and
  upscaling.
- **Library and Discover:** see your models and LoRAs, search Civitai and Hugging Face, and install files into the
  right Forge folder with checksums verified. Community posts show how other people made their pictures.
- **Face & Hands** fixing (ADetailer), installed together with Forge Neo during setup.
- **Safe by default.** Safe mode is on from the start, and pictures of children or teenagers are always made Safe.
- **Seven languages:** English, Español, Français, Svenska, 简体中文, 日本語 and 한국어, plus dark and light themes.
- A guided **tour** of the app after setup.

<!-- SCREENSHOT: docs/screenshots/gallery.png — the Gallery with a picture open and its settings panel -->
<!-- SCREENSHOT: docs/screenshots/library.png — Discover showing Civitai results for a style search -->

## Requirements

| | |
|---|---|
| System | Windows 10 or 11, 64-bit |
| Graphics card | NVIDIA (Forge Neo needs one). Wumin was developed and measured on an RTX 4060 with 8 GB; cards with less memory weren't tested |
| Memory | Tested with 32 GB of RAM. The larger prompt-assistant model is suggested from 15 GB of RAM and 7.5 GB of video memory |
| Disk space | About 20 GB free for Forge Neo, plus 5.6 GB for Anima, 6.9 GB for WAI-Illustrious and 2.7–5.6 GB for the prompt-assistant model |
| Internet | Needed during setup and when you install models or styles. Making pictures works offline |
| Accounts | A free Civitai account and API key for the starter models and most styles (see below) |

## Install

1. Download **`WuminSetup.exe`** from this repository's Releases page.
2. Run it. It installs for your Windows user only, so no administrator rights are needed. Pick the installer's
   language on the first screen.
3. Windows may show **"Windows protected your PC"**, because the installer isn't code-signed yet. Choose
   **More info → Run anyway**.
4. Start Wumin from the Start menu or the desktop shortcut. Setup opens the first time.

### What the installer contains, and what it doesn't

The installer is small (about 14 MB) because it carries only Wumin itself:

| In the installer | Downloaded during setup, from the official source |
|---|---|
| The Wumin app (`wumin.exe`) | Forge Neo, from GitHub |
| Its own Python 3.13 (embeddable), used only by Wumin's engine | Portable Git and uv, used to install Forge Neo |
| Wumin's engine | PyTorch and Forge's other packages (Forge's own setup installs them) |
| The 11 curated style presets and 15 LoRA profiles (settings only, no model files) | Starter models: Anima (with its text encoder and VAE) and WAI-Illustrious v17 |
| | The prompt-assistant model (Qwen3.5 9B or 4B), into LM Studio's models folder |
| | Each style's LoRA, when you install that style |

LM Studio itself is not downloaded by Wumin: it has its own installer and terms, so setup walks you through it.
No Python, Git or uv needs to be on your PC beforehand, and Wumin doesn't change the ones you have.

## First-run setup

Setup is a list of steps you can do in order, skip and come back to later (Settings → Setup and tour).

1. **Language.** Chosen on the first screen, or follows Windows.
2. **Forge Neo.** Wumin finds an existing Forge Neo, or installs its own copy into `C:\Wumin\Forge-Neo` (you can pick
   another empty folder). Expect 6–10 GB and 15–40 minutes. If it's interrupted, **Continue** picks up where it
   stopped.
3. **LM Studio** (optional). Wumin opens LM Studio's download page and shows each click of its installer with
   screenshots.
4. **Civitai key.** Paste your API key (see the next section).
5. **Starter models.** Download Anima, Illustrious or both. Wumin downloads them into Forge's folders and verifies them.
6. **Prompt-assistant model.** Wumin suggests Qwen3.5 9B or 4B for your hardware and downloads it into LM Studio.
7. **Connect.** Wumin starts LM Studio's local server and checks that the assistant answers.

A short tour of the app follows.

<!-- SCREENSHOT: docs/screenshots/setup.png — the setup screen during the Forge Neo step -->

## Civitai API key

Civitai hosts the starter models and the style LoRAs, and many creators only allow downloads by signed-in users.
Wumin uses your own key to download them, the same way your browser would.

1. Sign in at [civitai.com](https://civitai.com) (an account is free).
2. Open your **Account settings**, then **Security & Apps**, and under **API Keys** choose **Add API key**.
3. Give it a name, create it and copy it.
4. Paste it into Wumin's setup, or later into **Settings → Accounts**.

The key is stored in Windows Credential Manager, never in a settings file or log, and Wumin only ever shows its last
four characters. You can delete it in Settings at any time. Browsing Civitai in Wumin works without a key.

## LM Studio and the prompt assistant

The prompt assistant is optional but recommended: it reads your plain sentences and turns them into the tag-style
English prompt the image models are trained on.

- **Model:** Wumin suggests **Qwen3.5 9B** (Q4_K_M, 5.6 GB) when your graphics card has 7.5 GB or more and your
  PC 15 GB of RAM or more, and **Qwen3.5 4B** (Q4_K_M, 2.7 GB) otherwise. On an RTX 4060 the 9B model needed about 5.4 s per
  description and the 4B about 2.8 s ([measurements](docs/LLM_HARDWARE_PROFILES.md)).
- **Memory:** Wumin unloads the language model while a picture is painted, so both fit on one graphics card.
- **Server:** Wumin starts LM Studio's local server when it needs the assistant. If you started the server yourself,
  Wumin leaves it running.

## Privacy and your files

Wumin has no account, no telemetry and no analytics. It connects to the internet only to download what you choose
(Forge Neo, models, LoRAs, previews) and to search Civitai and Hugging Face when you use Library or Discover. Your
descriptions and pictures stay on your PC.

| What | Where |
|---|---|
| The app | `%LOCALAPPDATA%\Wumin` |
| Settings, history, profiles, downloads, logs and caches | `%LOCALAPPDATA%\com.wumin.desktop` |
| Your pictures | `Pictures\Wumin` |
| Forge Neo, its models and LoRAs (if Wumin installed it) | `C:\Wumin\Forge-Neo`, or the folder you chose |
| The prompt-assistant model | LM Studio's models folder |
| API keys | Windows Credential Manager |

Wumin and its engine talk to each other only on `127.0.0.1`, with a random port and a fresh token each session.

## Updating and uninstalling

- **Update:** run a newer `WuminSetup.exe`. Your settings, history and pictures are kept.
- **Uninstall:** Windows Settings → Apps → **Wumin**. The uninstaller keeps your data unless you tick
  "delete app data". Your pictures in `Pictures\Wumin`, Forge Neo and its models, and LM Studio are separate and
  stay until you delete them yourself.

## Troubleshooting

| Problem | What to try |
|---|---|
| "Windows protected your PC" | The installer isn't code-signed yet. Choose **More info → Run anyway**. |
| Forge Neo install stops | Check your internet connection and free disk space, then choose **Continue**. It resumes where it stopped. |
| A download fails with "sign in required" (401/403) | Add or check your Civitai API key in **Settings → Accounts**. |
| The first picture takes a long time with no percentage | Forge is loading the model; it reports no progress during that (about 45 s on the reference PC). |
| The prompt assistant doesn't answer | Check that LM Studio is installed and the model is downloaded, then open **Settings → Setup and tour** and run the Connect step again. |
| Face & Hands is greyed out | Forge's ADetailer extension or its detector models are missing. Choose **Add Face & Hands** under the option (or in setup) and Wumin installs them. |
| A LoRA with a Chinese, Japanese or emoji file name fails in a Forge you started yourself | Let Wumin start Forge, or set `PYTHONIOENCODING=utf-8` before starting your own. |
| Something else | See [known issues](docs/KNOWN_ISSUES.md). Logs are in `%LOCALAPPDATA%\com.wumin.desktop\logs`. |

## Reporting bugs and contributing

Bug reports and pull requests are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) first: it explains what to
put in a bug report (Wumin version, Windows version, graphics card, steps, and the relevant log lines with any keys
removed), how to run the tests and how translations work. Use the issue templates on GitHub.

## Building from source

See [docs/BUILDING.md](docs/BUILDING.md) for building `WuminSetup.exe` on Windows, and
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the engine, its local API and the desktop app.

## Why Wumin is Free & Open Source

I used Claude as a tool to help me build this application. I am not pro-AI or anti-AI; I am pro-consumer. I want
companies to own nothing and for users to own everything. You shouldn't have to rent your creativity or be gatekept
from the tools you need to create. This project is open-source because the power belongs in the hands of the
creators.

<sub><i>Disclaimer: This project was built with the assistance of Claude (Anthropic) as a coding tool.</i></sub>

### A note on forking

Wumin is free and open source, and it is meant to be built on: fork it, change it, make it yours. If you do, please
keep the original copyright notice (`© 2026 Aden`) in the code, keep the Wumin name on what is still Wumin, and leave
the attribution in place. I made this for the community, not for someone to put their own name on and sell back to
you.

## Acknowledgements

Wumin stands on the work of others: Forge Neo by Haoming02 (built on lllyasviel's Forge and AUTOMATIC1111's
Stable Diffusion WebUI), LM Studio, the Anima model by CircleStone Labs, WAI-Illustrious by WAI0731 (built on
Illustrious XL by OnomaAI), Qwen by Alibaba's Qwen team, Tauri, React and Python, and every LoRA creator whose style
is curated here.

Licences of the components bundled in the installer: [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md).

## License

MIT. See [LICENSE](LICENSE).

© 2026 Aden. All rights reserved.
