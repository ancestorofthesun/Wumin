# Building Wumin on Windows

Wumin is built and released for Windows 10/11 (64-bit) only.

## What you need

| Tool | Version | Used for |
|---|---|---|
| [Git](https://git-scm.com) | any recent | cloning |
| [Python](https://www.python.org) | 3.11 or newer (3.13 recommended) | the engine in development, the tests, the build script |
| [Node.js](https://nodejs.org) with npm | current LTS | the interface (Vite, React, TypeScript) |
| [Rust](https://rustup.rs) (stable, MSVC toolchain) | 1.80 or newer | the Tauri desktop shell |
| Microsoft C++ Build Tools | with "Desktop development with C++" | needed by Rust on Windows |
| WebView2 | built into Windows 10/11 | the app window |

The engine uses only the Python standard library, so there is nothing to `pip install`.
Tauri's bundler downloads NSIS and the WebView2 bootstrapper the first time you build the installer.

## Get the code

```bat
git clone <repository URL> wumin
cd wumin
```

## Run the tests

```bat
tools\run_tests.bat
:: or: python -X utf8 -m unittest discover -s tests -t .

cd app
npm ci
npx tsc -b --noEmit
npm test
node scripts\i18n-extract.mjs --check
cd ..
python tools\i18n_engine_extract.py --check

:: the Rust tests need the bundled runtime folder; assemble it once first
python tools\build_release.py --runtime
cd app\src-tauri
cargo test
cd ..\..
```

All engine tests run offline against fake Forge, LM Studio, Civitai and Hugging Face servers on 127.0.0.1.
The browser UI tests in `tests\ui` need Playwright and Chrome and are skipped when they aren't installed.

## Run the app in development

```bat
cd app
npm ci
npx tauri dev
```

In development the app starts the engine from this folder with your own Python, and keeps its data in `data\`
(ignored by Git).

## Build the installer

```bat
python tools\build_release.py
```

The script:

1. downloads the python.org embeddable Python 3.13 pinned in `tools\python_runtime.lock.json` and checks its SHA-256;
2. assembles `app\src-tauri\resources\runtime\` (that Python plus the engine) and pre-compiles it with relative paths;
3. imports the engine with the bundled Python in a clean environment;
4. runs `tools\audit_release.py` on the runtime and stops on any problem;
5. runs `npm run tauri -- build --bundles nsis` and copies the result to `dist\WuminSetup.exe`, printing its size and
   SHA-256.

`python tools\build_release.py --probe` reports audit problems without stopping the build.

To look inside the installer without running it, list it with 7-Zip (`7z l dist\WuminSetup.exe`). After installing,
`python tools\audit_release.py --installed "%LOCALAPPDATA%\Wumin"` checks the installed copy the same way.

## Code signing

Release builds are not signed yet. To sign, set `bundle.windows.certificateThumbprint` or `signCommand` in
`app\src-tauri\tauri.conf.json`; see [PACKAGING_NOTES.md](PACKAGING_NOTES.md#code-signing-and-antivirus).

## Where things go

| Path | What |
|---|---|
| `dist\WuminSetup.exe` | the installer |
| `build\` | downloaded Python runtime cache |
| `app\src-tauri\target\` | Rust build output (several GB; safe to delete) |
| `app\src-tauri\resources\runtime\` | the assembled runtime (recreated each build) |

All of these are ignored by Git.
