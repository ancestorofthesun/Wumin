"""Read-only release check: every download source Wumin's onboarding and curated styles use is still reachable.
Downloads nothing large. Usage: python tools/probe_sources.py"""
import json
import subprocess
import urllib.error
import urllib.request

UA = {"User-Agent": "Wumin/1.0 release check"}
CIVITAI = {"Anima (checkpoint)": 2945208, "WAI-Illustrious v17 (checkpoint)": 2883731,
           "Anime Through the Lens": 3202009, "Light slider (Anima)": 3078972, "Marvel Rivals": 1279391,
           "Disney Golden Age": 2165461, "MeMaAni": 3309374, "Pixel Art (Skormino)": 1936862,
           "Skin tone slider": 1961346, "Age slider": 1150298, "Breath of the Wild": 1461900, "Flat Color": 2947255,
           "Painterly": 2955844, "Wumin's Enhanced (detail boost)": 2855073, "Madruga3D": 2947300,
           "Pixel Art (pixel-Illustrius)": 1352325, "Xu Er Thick Paint": 1278054}
HEAD = ["https://huggingface.co/circlestone-labs/Anima/resolve/main/split_files/text_encoders/qwen_3_06b_base.safetensors",
        "https://huggingface.co/circlestone-labs/Anima/resolve/main/split_files/vae/qwen_image_vae.safetensors",
        "https://huggingface.co/lmstudio-community/Qwen3.5-9B-GGUF/resolve/main/Qwen3.5-9B-Q4_K_M.gguf",
        "https://huggingface.co/lmstudio-community/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf",
        "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip",
        "https://lmstudio.ai/download/latest/win32/x64"]


def get(url, method="GET"):
    req = urllib.request.Request(url, headers=UA, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, (r.read() if method == "GET" else b""), r.headers
    except urllib.error.HTTPError as e:
        return e.code, b"", e.headers
    except Exception as e:  # noqa: BLE001
        return -1, repr(e).encode(), {}


print("== Forge Neo:", subprocess.run(["git", "ls-remote", "https://github.com/Haoming02/sd-webui-forge-classic", "neo"],
                                       capture_output=True, text=True).stdout.strip()[:60] or "NOT REACHABLE")
s, b, _ = get("https://api.github.com/repos/git-for-windows/git/releases/latest")
mingit = [a["name"] for a in json.loads(b).get("assets", []) if a["name"].startswith("MinGit-") and a["name"].endswith("-64-bit.zip")] if s == 200 else []
print("== MinGit:", s, mingit[:2])
for u in HEAD:
    s, _, h = get(u, "HEAD")
    print("== HEAD", s, h.get("Content-Length") or h.get("x-linked-size"), u)
for label, vid in CIVITAI.items():
    s, b, _ = get(f"https://civitai.com/api/v1/model-versions/{vid}")
    name = json.loads(b).get("name") if s == 200 else None
    s3, _, _ = get(f"https://civitai.com/api/download/models/{vid}", "HEAD")
    # 401/403 without a key is expected for files the creator shares only with signed-in users
    print(f"== civitai {vid} {label}: version {s} ({name}), download without key {s3}")
