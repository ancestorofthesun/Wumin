# Contributing to Wumin

Thanks for helping. Bug reports, fixes, translations and well-scoped features are all welcome.

## Reporting a bug

Open an issue with the **Bug report** template and include:

- the Wumin version (Windows Settings → Apps → Wumin) and your Windows version;
- your graphics card and how much video memory and RAM you have;
- whether Wumin installed Forge Neo or you pointed it at your own;
- what you did, what you expected, and what happened;
- a screenshot if the problem is visible;
- the relevant lines from the log in `%LOCALAPPDATA%\com.wumin.desktop\logs`.

**Before you paste a log or screenshot,** remove anything private: API keys (Wumin never writes them to logs, but
check anyway), your Windows user name in paths, and prompts you'd rather not share.

Security problems (for example a way for a web page to reach Wumin's local engine) should not be posted publicly.
Use GitHub's private vulnerability reporting on this repository instead.

## Suggesting a feature

Use the **Feature request** template. Say what you're trying to make and where Wumin gets in the way; that's more
useful than a finished design.

## Working on the code

See [docs/BUILDING.md](docs/BUILDING.md) to set up, test and build, and [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)
for how the engine, its local API and the app fit together.

Ground rules that keep Wumin trustworthy:

- **Windows only.** Don't add code paths for other systems.
- **The engine stays standard-library only.** No `pip` dependencies in `engine/`.
- **Never change a user's Forge settings.** Wumin passes settings per request; it never calls
  `POST /sdapi/v1/options` and never writes Forge's `params.txt`.
- **Only stop what Wumin started.** A Forge or LM Studio server the user started stays running.
- **No secrets in logs, screenshots or the interface.** API keys live in Windows Credential Manager; tests use a
  throwaway key file (`WUMIN_CREDENTIALS_FILE`).
- **Tests stay offline.** They talk only to the fake servers in `tests/fakes.py` on 127.0.0.1.
- **Ship no personal content.** No LoRA or model files, no personal LoRA profiles, no generated images.
  `tests/test_release_content.py` and `tools/audit_release.py` enforce this; don't weaken them.

Before opening a pull request, run the full test list in [BUILDING.md](docs/BUILDING.md#run-the-tests) and say in the
PR what you tested by hand. Keep pull requests focused on one change.

## Translations

Wumin's interface and engine messages come in English, Spanish, French, Swedish, Chinese (Simplified), Japanese and
Korean. English text is the key.

- The interface uses `t()`, `tp()` (plurals) and `tx()` from `app/src/i18n`; catalogs are
  `app/src/i18n/locales/<lang>.json`. The engine translates its replies at the API boundary (`engine/i18n.py`,
  catalogs in `engine/locales/<lang>.json`).
- Write whole sentences in `t()`, never sentences glued from pieces, so every language can order the words.
- After changing text, run `node app/scripts/i18n-extract.mjs` and `python tools/i18n_engine_extract.py`, then add
  the new strings to all six catalogs. The tests fail if a catalog misses a string, changes a `{placeholder}` or keeps
  a stale entry.
- Strings meant to stay English (developer-only API errors) are listed in `tools/i18n/keep_english.json`.
- Model, product, LoRA and file names are never translated. Button names of other programs (LM Studio, Civitai) stay
  as those programs show them.
- The current translations haven't been proofread by native speakers. Corrections are very welcome.

## Licence of contributions

Wumin is MIT-licensed. By contributing you agree that your contribution is released under the same licence.
