# Third-party notices

Wumin is released under the [MIT License](../LICENSE). This file lists the third-party software that is part of
`WuminSetup.exe`.

Wumin bundles no image models, text encoders, VAEs, LoRAs or language models, and doesn't bundle Forge Neo or
LM Studio. Those are downloaded by you, from their own sources, during setup or when you install something, and come
with their own terms. The same goes for the ADetailer-Neo extension and its detector models, which setup adds to
Forge Neo for Face & Hands.

## Components in the installer

| Component | Use in Wumin | Licence |
|---|---|---|
| [Tauri](https://tauri.app) 2 and `tauri-plugin-single-instance` | Desktop app shell | MIT or Apache-2.0 |
| [serde](https://serde.rs), serde_json, getrandom and other Rust crates | App internals | MIT or Apache-2.0 (most crates) |
| [React](https://react.dev) and React DOM | Interface | MIT |
| `@tauri-apps/api` | Interface ↔ app bridge | MIT or Apache-2.0 |
| [Figtree](https://github.com/erikdkennedy/figtree), [Geist Mono](https://github.com/vercel/geist-font), [Instrument Serif](https://github.com/Instrument/instrument-serif) via Fontsource | Fonts | SIL Open Font License 1.1 |
| [Python](https://www.python.org) 3.13 embeddable package | Runs Wumin's engine | Python Software Foundation License |
| [NSIS](https://nsis.sourceforge.io) | The installer itself | zlib/libpng licence (parts bzip2/CPL) |
| Microsoft Edge WebView2 bootstrapper | Installs WebView2 if Windows lacks it | Microsoft redistributable terms |

Wumin's engine uses only the Python standard library, so no other Python packages are shipped.

The table lists direct dependencies. `cargo license` (in `app/src-tauri`) and `npx license-checker --production`
(in `app`) print every transitive dependency with its licence.

## Screenshots of other programs

The setup guide in `app/public/guide/` contains annotated screenshots of LM Studio's installer and app (version 0.4.31)
and of Civitai's website, used to show where to click. LM Studio is a trademark of Element Labs, Inc.; Civitai is a
trademark of Civitai, Inc. Wumin isn't affiliated with or endorsed by either.
