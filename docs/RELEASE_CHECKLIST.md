# Release checklist

Work through this for every public release. Tick each line in the release's tracking issue.

## 1. Code and content

- [ ] Version is the same in `app/package.json`, `app/package-lock.json`, `app/src-tauri/Cargo.toml`,
      `app/src-tauri/Cargo.lock`, `app/src-tauri/tauri.conf.json` and `engine/__init__.py`.
- [ ] `git status` is clean; nothing from `data/`, `dist/`, `build/` or `target/` is tracked.
- [ ] No personal data in the tree: API keys, user names in paths, personal LoRA names, generated pictures.
      (`tests/test_release_content.py` and `tools/audit_release.py` check the shipped files; review the rest by eye.)
- [ ] [KNOWN_ISSUES.md](KNOWN_ISSUES.md) is current, and no High issue is open.
- [ ] [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) still matches what the installer bundles.
- [ ] `python tools/probe_sources.py` reaches every download source (Forge Neo, portable Git and uv, starter models,
      assistant models, LM Studio).
- [ ] Onboarding's guide screenshots (`app/public/guide/`) still match LM Studio's and Civitai's current screens.

## 2. Automated checks (Windows)

- [ ] `tools\run_tests.bat` (engine suite) passes.
- [ ] `npx tsc -b --noEmit`, `npm test` and `node scripts\i18n-extract.mjs --check` pass in `app\`.
- [ ] `python tools\i18n_engine_extract.py --check` passes.
- [ ] `cargo test` passes in `app\src-tauri\` (after `python tools\build_release.py --runtime` or a full build).
- [ ] Any skipped tests are listed in the release notes with the reason.

## 3. Build

- [ ] From a clean checkout: `python tools\build_release.py` finishes with no audit problems.
- [ ] Record the size and SHA-256 of `dist\WuminSetup.exe` for the release notes.
- [ ] If a code-signing certificate is available: sign `wumin.exe` and the installer, then check the signature.

## 4. Manual test on a clean Windows user (or PC)

Use a Windows account that has never run Wumin, ideally without Python, Git or uv.

- [ ] Install with `WuminSetup.exe` (note the SmartScreen prompt if unsigned). Start menu and desktop shortcuts work.
- [ ] Setup: language, Forge Neo install into `C:\Wumin\Forge-Neo`, LM Studio guide, Civitai key, both starter
      models, the suggested assistant model, Connect.
- [ ] Make a picture with each model family and with at least one curated style per family.
- [ ] Prompt assistant on and off; image-to-image, inpaint and upscale once each.
- [ ] Switch the language and the theme; restart and check they stick.
- [ ] Close Wumin: no Wumin-started Forge or engine process is left, and video memory is released.
- [ ] Run `python tools\audit_release.py --installed "%LOCALAPPDATA%\Wumin"`.
- [ ] Install the same build again (repair), then uninstall: settings and pictures stay unless "delete app data" is
      ticked.

## 5. Publish

- [ ] `.github/ISSUE_TEMPLATE/` (bug report, feature request) is in the repository.
- [ ] README screenshots captured from the release build and saved in `docs/screenshots/` (see the
      `<!-- SCREENSHOT -->` markers in the READMEs): `create.png`, `gallery.png`, `library.png`, `setup.png`.
- [ ] Release notes: what's new, the SHA-256, the SmartScreen note if unsigned, known issues link.
- [ ] Attach `WuminSetup.exe` to the GitHub release.
