# Wumin: known issues and limitations (1.0.0)

Severity:
- **High:** a core workflow is broken. None are open in 1.0.0.
- **Medium:** a malfunction or limitation with a workaround.
- **Low:** minor or cosmetic.

Found something else? See [CONTRIBUTING.md](../CONTRIBUTING.md#reporting-a-bug).

## Release and platform

| ID | Sev | Issue | Notes |
|---|---|---|---|
| W-060 | Medium | `WuminSetup.exe` and `wumin.exe` are not code-signed. Windows SmartScreen warns on first run, and some antivirus heuristics may flag the installer | Choose **More info → Run anyway**. Signing options are in [PACKAGING_NOTES.md](PACKAGING_NOTES.md#code-signing-and-antivirus). |
| W-061 | Low | Windows only. There are no macOS or Linux builds | Forge Neo and the setup flow are built and tested for Windows. |
| W-013 | Low | The interface was checked at 1100 × 700 to 1440 × 900 and up to 125 % display scaling. Higher scaling wasn't tested | Reports with a screenshot are welcome. |
| W-062 | Low | Translations were written for this release and checked for placeholders and layout, but not proofread by native speakers | Model, product, LoRA and file names stay in English by design, and so do prompts sent to the image model (the models are trained on English tags). 67 developer-only strings stay English on purpose (`tools/i18n/keep_english.json`). |
| W-063 | Low | Text from other sites (Civitai descriptions, Hugging Face pages, community prompts) is shown as written | Not Wumin's text. |

## Setup

| ID | Sev | Issue | Notes |
|---|---|---|---|
| W-052 | Low | Forge Neo's installer was tested live in parts: the portable Git and uv downloads, and the Forge install itself. A full run on a fresh Windows PC with neither Git nor uv is part of the release check | Each phase is resumable: if anything fails, **Continue** picks up where it stopped. |
| W-065 | Low | There is no "repair" for a finished Forge Neo install. If a working install breaks later, choose a new empty folder in setup and install again | An interrupted install does resume where it stopped. |
| W-053 | Low | Wumin doesn't install LM Studio itself. LM Studio has its own installer and terms, so setup opens its download page and shows each click with screenshots (taken from LM Studio 0.4.31) | Wumin notices LM Studio as soon as it's installed. If LM Studio's screens change, the clicks may look different. |
| W-021 | Medium | Many Civitai creators allow downloads only to signed-in users, so both starter models and most style LoRAs need a free Civitai API key. Downloads with a key were tested with automated tests, not against Civitai in this release's final check | Add the key in setup or Settings → Accounts. It is kept in Windows Credential Manager and only its last 4 characters are ever shown. |
| W-056 | Low | Starter model sizes shown before downloading are approximate | The exact size and free space are checked before each file starts. |
| W-042 | Low | If Wumin had to start LM Studio's server while LM Studio wasn't open, LM Studio's app keeps running in the tray after Wumin closes (about 400 MB of memory; the server and models Wumin loaded are stopped) | Quit it from LM Studio's tray icon. |

## Generating

| ID | Sev | Issue | Notes |
|---|---|---|---|
| W-007 | Medium | The first picture after Forge starts can take about 45 seconds with no percentage, because Forge reports none while it loads | Later pictures show progress. |
| W-066 | Low | **Face & Hands** needs Forge's ADetailer extension (ADetailer-Neo, pinned) and its face and hand detector models. Setup installs and checks them with Forge Neo; an older Forge Neo install made before 1.0.0's final build may lack them | The option explains what's missing and offers **Add Face & Hands**, which installs and verifies them. If the Python packages can't be installed (no internet), the step says so and can be retried. |
| W-011 | Low | Face & Hands and hires fix run as extra Forge passes, each with its own step counter, so the bar restarts for each pass | The progress card names each pass and shows elapsed time. Forge doesn't know how many faces it will find in advance, so there's no overall percentage. |
| W-016 | Low | With both Faces and Hands on, if no face is found, the hands passes are labelled "Improving faces" | Times and counts are still right. |
| W-012 | Low | The prompt assistant can pick a framing (such as "upper body") that you didn't ask for | Say the framing in your description. |
| W-045 | Low | The prompt assistant may give "a person" a gender | Say the gender in your description if it matters. |
| W-031 | Low | WAI-Illustrious can draw men fairly androgynous | A model bias. Tags such as "1boy, male" help on Illustrious models. |
| W-033 | Medium | With several characters in one picture, looks can still mix (hair colour, clothing) | A single prompt can't pin a description to part of the picture without a regional-prompting extension. Each character gets its own sentence. |
| W-034 | Low | No pose guidance | Forge's ControlNet doesn't support Anima. |
| W-036 | Low | A character's reference image can't be chosen in the app yet | |
| W-035 | Low | The Light slider (Anima) also shifts pose and clothing a little at strong settings | The bright end stops at the tested +1.5; you can type any weight in LoRAs. |
| W-043 | Low | No Skin tone control on Anima: no suitable skin-tone LoRA for Anima was found | Describing the skin tone in words works with Anima's text encoder. |
| W-044 | Low | Age is backed by a slider LoRA only on Illustrious. On Anima it's wording only | Anima's age LoRA changed the art style at every weight that changed age. |
| W-049 | Low | On Illustrious, "Middle-aged" tends to come out as a young face with grey hair | Describe visible age in your own words ("lines around the eyes"). |
| W-046 | Low | Safe mode steers with the model's own rating tags and negative terms. It isn't a classifier and can't guarantee a model never produces something revealing | Safe is the default. Images of children or teenagers are always generated as Safe, whatever the setting. |
| W-048 | Low | The creator of the Painterly LoRA suggests removing "low quality" from the negative prompt; Wumin leaves your negative prompt as you set it | Remove it in Things to avoid for the creator's exact setup. |
| W-050 | Low | A Forge you start yourself may fail (HTTP 500) on LoRAs with Chinese, Japanese or emoji file names, because its console can't print the request | The Forge that Wumin starts uses UTF-8. For your own Forge window, set `PYTHONIOENCODING=utf-8` first, or rename the file. |
| W-023 | Low | Checkpoints from families Wumin can't drive yet (Flux, SD3, Qwen-Image, Chroma, …) are shown as Unsupported and aren't offered in Create | |

## Editing and upscaling

| ID | Sev | Issue | Notes |
|---|---|---|---|
| W-018 | Low | Inpainting in "Marked area" mode at a high change value can keep the old object | **Automatic** (the default) uses the whole picture when the source is at the model's working size. For imported pictures, choose "Whole picture" for a bigger change. |
| W-026 | Low | The "latent noise" fill isn't offered: it was far too slow on 8 GB graphics cards | |
| W-014 | Low | Upscaling can't be stopped part-way and shows no progress (Forge offers neither) | Cancel takes effect when Forge returns, and the result is discarded. |
| W-015 | Low | Only the upscalers your Forge has are offered (Lanczos, Nearest, and any ESRGAN-type models you add) | |

## Library, LoRAs and community

| ID | Sev | Issue | Notes |
|---|---|---|---|
| W-054 | Low | A LoRA's preview is its first Civitai picture within your preview rating, which isn't always the most telling one | Pictures are kept on disk after the first look. |
| W-024 | Low | Hugging Face search shows the first 50 results | Pasting a repository link works for anything else. |
| W-028 | Low | "Use prompt & settings" on a community post copies the prompt, negative prompt, seed, steps, CFG, sampler, scheduler and size, but not clip skip, hires settings, the model or LoRAs | By design: each model and LoRA has its own button, so nothing is switched on for you. |
| W-029 | Low | Some community posts share no prompt, and some list resources Civitai can't resolve | Shown on each post. |
| W-030 | Low | To mark "You have it", Wumin checksums installed files it hasn't seen before, one at a time, only while nothing else is running | Cached afterwards. Until then a file isn't marked on search cards. |
| W-047 | Low | Character discovery looks for capitalised names and "name (series)" patterns, so a lowercase name on its own isn't detected | Nothing is installed without your click. Real people (Civitai's "person of interest" flag) are never offered. |
| W-010 | Low | Gallery thumbnails are the full images scaled down by the app | Fine for hundreds of images; very large libraries may scroll slower. |
| W-025 | Low | Changing "downloads at the same time" or the temporary download folder takes effect after Wumin restarts | Settings says so. |
| W-055 | Info | Tour step 8 ("Make a style your own") moves on with Next rather than waiting for a style to be saved | Saving a style is optional there. |
