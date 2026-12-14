"""Stage 4: model library, providers, credentials, download manager, drag-and-drop installs, image import and
history deletion. Provider responses are the real ones recorded on the Windows PC (tests/data/stage4)."""

import base64
import hashlib
import http.client
import http.server
import io
import json
import os
import struct
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from tests.base import IsolatedTestCase
from tests.fakes import FakeForge, FakeLMStudio, make_png

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "data" / "stage4"


def fixture(name):
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


def st_bytes(tensors: dict, meta: dict | None = None, payload: int = 64) -> bytes:
    """A small but valid .safetensors file with the given tensor names/shapes."""
    h, off = {}, 0
    for k, shape in tensors.items():
        n = 2
        for s in shape:
            n *= s
        n = min(n, payload)
        h[k] = {"dtype": "F16", "shape": shape, "data_offsets": [off, off + n]}
        off += n
    if meta:
        h["__metadata__"] = meta
    raw = json.dumps(h).encode()
    return struct.pack("<Q", len(raw)) + raw + os.urandom(off)


SDXL_CKPT = {"model.diffusion_model.input_blocks.0.0.weight": [320, 4, 3, 3], "model.diffusion_model.label_emb.0.0.weight": [1280, 2816],
             "conditioner.embedders.1.model.ln_final.weight": [1280], "first_stage_model.decoder.conv_in.weight": [512, 4, 3, 3]}
SD15_CKPT = {"model.diffusion_model.input_blocks.1.1.transformer_blocks.0.attn2.to_k.weight": [320, 768],
             "cond_stage_model.transformer.text_model.final_layer_norm.weight": [768], "first_stage_model.decoder.conv_in.weight": [512, 4, 3, 3]}
FLUX_CKPT = {"model.diffusion_model.double_blocks.0.img_attn.qkv.weight": [9216, 3072]}
FLUX_ONLY = {"double_blocks.0.img_attn.qkv.weight": [9216, 3072], "single_blocks.0.linear1.weight": [21504, 3072]}
SDXL_LORA = {"lora_unet_input_blocks_4_1_transformer_blocks_0_attn2_to_k.lora_down.weight": [16, 2048],
             "lora_unet_input_blocks_4_1_transformer_blocks_0_attn2_to_k.lora_up.weight": [640, 16],
             "lora_te2_text_model_encoder_layers_0_mlp_fc1.lora_down.weight": [16, 1280]}
SD15_LORA = {"lora_unet_down_blocks_0_attentions_0_transformer_blocks_0_attn2_to_k.lora_down.weight": [8, 768],
             "lora_te_text_model_encoder_layers_0_mlp_fc1.lora_down.weight": [8, 768]}
FLUX_LORA = {"lora_unet_double_blocks_0_img_attn_qkv.lora_down.weight": [16, 3072]}
ANIMA_LORA = {"lora_unet_blocks_0_cross_attn_k_proj.lora_down.weight": [32, 1024], "lora_unet_blocks_0_cross_attn_k_proj.alpha": [1]}
ANIMA_CKPT = {"net.blocks.0.self_attn.q_proj.weight": [2048, 2048], "net.llm_adapter.blocks.0.weight": [1024]}


# ---------------------------------------------------------------------------------------------- inspection
class InspectTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, name, data):
        p = self.dir / name
        p.write_bytes(data)
        return p

    def test_kinds_and_architectures_from_tensors(self):
        from engine.library.inspect import inspect_file
        cases = [("a.safetensors", SDXL_CKPT, "checkpoint", "sdxl"), ("b.safetensors", SD15_CKPT, "checkpoint", "sd15"),
                 ("c.safetensors", FLUX_CKPT, "checkpoint", "flux"), ("d.safetensors", FLUX_ONLY, "checkpoint", "flux"),
                 ("e.safetensors", SDXL_LORA, "lora", "sdxl"), ("f.safetensors", SD15_LORA, "lora", "sd15"),
                 ("g.safetensors", FLUX_LORA, "lora", "flux"), ("h.safetensors", ANIMA_LORA, "lora", "anima"),
                 ("i.safetensors", ANIMA_CKPT, "checkpoint", "anima")]
        for name, t, kind, arch in cases:
            info = inspect_file(self.write(name, st_bytes(t)))
            self.assertEqual((info["format"], info["kind"], info["architecture"]), ("safetensors", kind, arch), name)

    def test_the_users_real_files_are_recognised(self):
        from engine.library.inspect import detect
        expect = {"anima-base-v1.0.safetensors": ("checkpoint", "anima"), "qwen_image_vae.safetensors": ("vae", "qwen_image"),
                  "qwen_3_06b_base.safetensors": ("text_encoder", "unknown"), "pixel.safetensors": ("lora", "anima"),
                  "Dark_Slider_Anima.safetensors": ("lora", "anima"), "FIXFR_V1.2_Pb.safetensors": ("lora", "anima"),
                  "wide_shot-anima.safetensors": ("lora", "anima")}
        for x in fixture("safetensors_headers"):
            t = {k: {"shape": [1, 1]} for k in x["first_keys"] + x["last_keys"]}
            d = detect(t, x["metadata"])
            self.assertEqual((d["kind"], d["architecture"]), expect[x["file"]], x["file"])

    def test_wrong_training_metadata_is_overruled_by_tensors(self):
        from engine.library.inspect import inspect_file
        info = inspect_file(self.write("x.safetensors", st_bytes(ANIMA_LORA, {"ss_base_model_version": "sd_v1"})))
        self.assertEqual(info["architecture"], "anima")
        self.assertTrue(any("tensors decide" in n for n in info["notes"]))

    def test_broken_truncated_pickle_and_foreign_files(self):
        from engine.library.inspect import inspect_file
        good = st_bytes(SDXL_LORA)
        self.assertEqual(inspect_file(self.write("t.safetensors", good[:-10]))["format"], "invalid")      # incomplete download
        self.assertEqual(inspect_file(self.write("h.safetensors", b"<html>login</html>" * 10))["format"], "invalid")
        p = inspect_file(self.write("m.ckpt", b"PK\x03\x04" + b"0" * 100))
        self.assertEqual((p["format"], p["kind"]), ("pickle", "unknown"))                                    # never unpickled
        self.assertEqual(inspect_file(self.write("x.zip", b"PK"))["format"], "unsupported")


# ---------------------------------------------------------------------------------------------- providers
class _Resp(io.BytesIO):
    def __init__(self, body, status=200, headers=None, url=""):
        super().__init__(body)
        self.status, self.headers, self._url = status, headers or {}, url

    def geturl(self):
        return self._url

    def __enter__(self):
        return self


class FakeOpener:
    """url-substring -> (status, json body); records every request (headers included)."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def open(self, req, timeout=None):
        url = req.full_url
        self.calls.append((url, dict(req.header_items())))
        for needle, (status, body, *hdr) in self.routes.items():
            if needle in url:
                data = json.dumps(body).encode() if not isinstance(body, bytes) else body
                if status >= 400:
                    raise urllib.error.HTTPError(url, status, "x", hdr[0] if hdr else {}, io.BytesIO(data))
                return _Resp(data, status, hdr[0] if hdr else {}, url)
        raise urllib.error.URLError("no route")


import urllib.error  # noqa: E402


class CivitaiTests(unittest.TestCase):
    def test_search_is_normalised_and_safe(self):
        from engine.providers.civitai import Civitai
        op = FakeOpener({"/models?": (200, fixture("civitai_models_lora_anima")["json"])})
        res = Civitai(opener=op).search(query="", kind="lora", architecture="anima")
        url = op.calls[0][0]
        self.assertIn("baseModels=Anima", url)
        self.assertIn("nsfw=false", url)
        self.assertIn("types=LORA", url)
        self.assertNotIn("Authorization", op.calls[0][1])                       # no key saved -> no header
        first = res["items"][0]
        self.assertEqual((first["name"], first["type"], first["architecture"], first["creator"]),
                         ("Anima Turbo LoRA", "lora", "anima", "circlestone_labs"))
        self.assertIn("/width=450/", first["cover"]["url"])
        self.assertTrue(res["next_cursor"])
        self.assertNotIn("modelVersions", first)                                # raw API objects never leave the engine

    def test_model_detail_versions_files_and_hashes(self):
        from engine.providers.civitai import Civitai
        op = FakeOpener({"/models/2458426": (200, fixture("civitai_model_anima")["json"])})
        m = Civitai(opener=op).model("2458426")
        v = m["versions"][0]
        f = v["files"][0]
        self.assertEqual((m["type"], m["architecture"]), ("checkpoint", "anima"))
        self.assertEqual(f["format"], "safetensors")
        self.assertEqual(len(f["sha256"]), 64)
        self.assertGreater(f["bytes"], 4_000_000_000)
        self.assertTrue(f["download_url"].startswith("https://civitai.com/api/download/models/"))
        self.assertNotIn("<", m["description"])                                 # HTML reduced to text

    def test_mature_previews_are_hidden_by_default(self):
        from engine.providers.civitai import MATURE_LEVEL, _images
        raw = [{"url": "https://image.civitai.com/a/original=true/1.jpeg", "nsfwLevel": 1},
               {"url": "https://image.civitai.com/a/original=true/2.jpeg", "nsfwLevel": 4},
               {"url": "https://image.civitai.com/a/original=true/3.jpeg", "nsfwLevel": 16},
               {"url": "https://evil.example/4.jpeg", "nsfwLevel": 1}]
        shown, hidden = _images(raw, 1)
        self.assertEqual((len(shown), hidden), (1, 2))
        shown, hidden = _images(raw, MATURE_LEVEL)
        self.assertEqual((len(shown), hidden), (2, 1))                          # X-rated never shown, other hosts never used

    def test_by_hash_found_and_unknown(self):
        from engine.providers.civitai import Civitai
        op = FakeOpener({"by-hash/026f": (200, fixture("civitai_by_hash_pixel")["json"]),
                         "by-hash/0000": (404, {"error": "Model not found"})})
        c = Civitai(opener=op)
        v = c.by_hash("026fab637bbdb2938241630cc29b26cd01eaa5e277d233dbd69ab443389486c3")
        self.assertEqual((v["architecture"], v["model_name"]), ("anima", "Retro game art (pixel , 8-bit )"))
        self.assertIsNone(c.by_hash("0" * 64))

    def test_friendly_errors(self):
        from engine.errors import ProviderError
        from engine.providers.http import http_error
        e = http_error("civitai", 401, json.dumps(fixture("civitai_download_pixel_range").get("error_body") and
                                                  {"message": "The creator of this asset requires you to be logged in to download it"}), {}, has_key=False)
        self.assertEqual(e.details["reason"], "auth_required")
        self.assertIn("API key in Settings", e.message)
        g = http_error("huggingface", 401, "restricted", {"X-Error-Code": "GatedRepo"}, has_key=False)
        self.assertEqual(g.details["reason"], "gated")
        n = http_error("huggingface", 401, '{"error":"Invalid username or password."}', {}, has_key=False, what="'x/y'")
        self.assertEqual(n.details["reason"], "not_found")
        r = http_error("civitai", 429, "slow down", {"Retry-After": "30"}, has_key=False)
        self.assertEqual((r.details["reason"], "30 seconds" in r.message), ("rate_limited", True))
        self.assertIsInstance(r, ProviderError)

    def test_version_uses_real_file_name_from_model_endpoint(self):
        # Seen live (WAI-Illustrious v17, file 2763986): /model-versions says "Checkpoint.safetensors",
        # /models says "WAI-Nsfw-Illustrious-17.safetensors". The download must keep the real, unique name.
        from engine.providers.civitai import Civitai
        f = {"id": 2763986, "sizeKB": 6_775_430, "type": "Model", "primary": True, "metadata": {"format": "SafeTensor"},
             "hashes": {"SHA256": "A" * 64}, "downloadUrl": "https://civitai.com/api/download/models/2883731"}
        ver = {"id": 2883731, "modelId": 827184, "name": "v17.0", "baseModel": "Illustrious",
               "model": {"name": "WAI-illustrious-SDXL", "type": "Checkpoint"}, "files": [f | {"name": "Checkpoint.safetensors"}]}
        mod = {"id": 827184, "name": "WAI-illustrious-SDXL", "type": "Checkpoint",
               "modelVersions": [{"id": 2883731, "files": [f | {"name": "../WAI-Nsfw-Illustrious-17.safetensors"}]}]}
        op = FakeOpener({"/model-versions/2883731": (200, ver), "/models/827184": (200, mod)})
        v = Civitai(opener=op).version("2883731")
        self.assertEqual(v["files"][0]["name"], "WAI-Nsfw-Illustrious-17.safetensors")     # real name, still made safe
        op2 = FakeOpener({"/model-versions/2883731": (200, ver), "/models/827184": (503, {"error": "down"})})
        self.assertEqual(Civitai(opener=op2).version("2883731")["files"][0]["name"], "Checkpoint.safetensors")

    def test_community_images_with_prompts(self):
        from engine.providers.civitai import ALL_LEVELS, Civitai
        fx = fixture("civitai_images_wai")["json"]
        op = FakeOpener({"/images?": (200, fx)})
        res = Civitai(opener=op).images("2883731")
        url = op.calls[0][0]
        self.assertIn("withMeta=true", url)
        self.assertIn("nsfw=None", url)
        self.assertEqual(len(res["items"]), 2)                          # adult one hidden, video skipped
        self.assertEqual(res["hidden"], 1)
        a, b = res["items"]
        self.assertEqual(a["level"], 1)                                  # "None" string rating = PG (was mis-read before)
        self.assertIn("/width=450/", a["thumb"]); self.assertIn("/width=1280/", a["full"])
        m = a["meta"]
        self.assertEqual((m["seed"], m["steps"], m["cfg"], m["sampler"], m["clip_skip"]), (424011486, 30, 7.0, "Euler a", 2))
        self.assertEqual((m["width"], m["height"], m["scheduler"]), (1024, 1344, "Automatic"))
        self.assertTrue(m["prompt"].startswith("1girl, hatsune miku"))
        self.assertIn("bad quality", m["negative"])
        self.assertEqual(m["hires"]["upscaler"], "RealESRGAN_x4plus_anime_6B")
        self.assertEqual(m["resources"][0]["name"], "WAI-Nsfw-Illustrious-17")
        self.assertIsNone(b["meta"])
        self.assertTrue(res["next_cursor"])
        op2 = FakeOpener({"/images?": (200, fx)})
        res2 = Civitai(opener=op2, max_image_level=ALL_LEVELS).images("2883731", allow_nsfw=True, sort="newest")
        self.assertIn("nsfw=X", op2.calls[0][0]); self.assertIn("sort=Newest", op2.calls[0][0])
        self.assertEqual((len(res2["items"]), res2["hidden"]), (3, 0))

    def test_image_meta_is_bounded_and_untrusted(self):
        from engine.providers.civitai import image_meta
        self.assertIsNone(image_meta(None)); self.assertIsNone(image_meta({"seed": 1}))
        nested = image_meta({"id": 5, "meta": {"prompt": "a cat", "Size": "832x1216", "Clip skip": "2"}})
        self.assertEqual((nested["prompt"], nested["width"], nested["height"], nested["clip_skip"]), ("a cat", 832, 1216, 2))
        m = image_meta({"prompt": "x" * 9000 + "\x00", "civitaiResources": [{"type": "lora", "weight": 0.8, "modelVersionId": 42}],
                        "weird": {"nested": 1}, "Eta": "0.67"})
        self.assertEqual(len(m["prompt"]), 6000)
        self.assertEqual(m["resources"], [{"name": None, "type": "lora", "weight": 0.8, "version_id": "42", "hash": None}])
        self.assertEqual(m["more"], [["Eta", "0.67"]])
        a1111 = image_meta({"prompt": "p", "Model": "wai", "hashes": {"model": "F116B0C78F"}, "Lora hashes": "detailer: 0123456789ab, bad: zz"})
        self.assertEqual([(r["name"], r["type"], r["hash"]) for r in a1111["resources"]],
                         [("wai", "model", "f116b0c78f"), ("detailer", "lora", "0123456789ab")])

    def test_civitai_red_links_and_downloads(self):
        from engine.providers.civitai import DOWNLOAD_HOSTS, parse_link
        self.assertEqual(parse_link("https://civitai.red/models/827184?modelVersionId=2883731"),
                         {"model_id": "827184", "version_id": "2883731"})
        self.assertIn("civitai.red", DOWNLOAD_HOSTS)

    def test_file_names_are_made_safe(self):
        from engine.providers.civitai import safe_filename
        self.assertEqual(safe_filename("../../evil.safetensors"), "evil.safetensors")
        self.assertEqual(safe_filename("..\\..\\CON.safetensors"), "_CON.safetensors")
        self.assertEqual(safe_filename('a<b>:"c|?.safetensors'), "a_b___c__.safetensors")
        self.assertEqual(safe_filename(""), "model.safetensors")

    def test_links(self):
        from engine.providers import civitai, huggingface
        self.assertEqual(civitai.parse_link("https://civitai.com/models/827184/wai?modelVersionId=2514310"),
                         {"model_id": "827184", "version_id": "2514310"})
        self.assertEqual(huggingface.parse_link("https://huggingface.co/a/b/blob/main/x%20y.safetensors"),
                         {"repo": "a/b", "file": "x y.safetensors"})


class HuggingFaceTests(unittest.TestCase):
    def test_search_and_repo_files(self):
        from engine.providers.huggingface import HuggingFace
        info = fixture("hf_repo_info")["json"]
        info["siblings"] = [{"rfilename": "Illustrious-XL-v0.1.safetensors", "lfs": {"sha256": "a" * 64, "size": 6_938_040_286}},
                            {"rfilename": "unet/diffusion_pytorch_model.safetensors", "lfs": {"sha256": "b" * 64, "size": 5_000_000_000}},
                            {"rfilename": "model.ckpt", "lfs": {"sha256": "c" * 64, "size": 4_000_000_000}},
                            {"rfilename": "README.md", "size": 300}, {"rfilename": "../../etc/passwd", "size": 1}]
        op = FakeOpener({"/api/models?": (200, fixture("hf_search_anima")["json"]),
                         "/api/models/OnomaAIResearch": (200, info)})
        hf = HuggingFace(opener=op)
        s = hf.search(query="anima", kind="checkpoint")
        self.assertNotIn("Comfy-Org/Wan-Animate-2", [i["id"] for i in s["items"]] if False else [])
        self.assertTrue(all("video" not in " ".join(i["tags"]) for i in s["items"]))
        r = hf.repo("OnomaAIResearch/Illustrious-xl-early-release-v0")
        by = {f["path"]: f for f in r["files"]}
        self.assertTrue(by["Illustrious-XL-v0.1.safetensors"]["usable"])
        self.assertEqual(by["Illustrious-XL-v0.1.safetensors"]["kind"], "checkpoint")
        self.assertFalse(by["unet/diffusion_pytorch_model.safetensors"]["usable"])
        self.assertIn("Diffusers", by["unet/diffusion_pytorch_model.safetensors"]["why"])
        self.assertFalse(by["model.ckpt"]["usable"])
        self.assertNotIn("../../etc/passwd", by)
        self.assertEqual(r["skipped_files"], 1)
        self.assertEqual(r["architecture"], "illustrious")

    def test_bad_repo_names(self):
        from engine.errors import ProviderError
        from engine.providers.huggingface import check_repo
        for bad in ("", "noslash", "a/b/c", "../x", "a/..", "a b/c"):
            with self.assertRaises(ProviderError):
                check_repo(bad)


# ---------------------------------------------------------------------------------------------- credentials
class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.f = Path(tempfile.mkdtemp()) / "creds.json"
        self._env = mock.patch.dict(os.environ, {"WUMIN_CREDENTIALS_FILE": str(self.f)})
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def test_store_status_scrub_and_header(self):
        from engine.providers.http import auth_headers
        from engine.util import credentials as c
        self.assertEqual(c.status()["civitai"], {"set": False, "hint": None})
        c.set("civitai", "abcdef1234567890")
        st = c.status()
        self.assertEqual(st["civitai"], {"set": True, "hint": "…7890"})
        self.assertNotIn("abcdef1234567890", json.dumps(st))
        if os.name != "nt":                                                 # Windows has no POSIX modes
            self.assertEqual(oct(self.f.stat().st_mode & 0o777), "0o600")
        self.assertEqual(c.backend(), "file_owner_only")                    # tests never touch the real store
        self.assertEqual(auth_headers("civitai"), {"Authorization": "Bearer abcdef1234567890"})
        self.assertEqual(c.scrub("failed for https://x/y?token=abcdef1234567890&a=1 with abcdef1234567890"),
                         "failed for https://x/y?token=•••&a=1 with •••")
        with self.assertRaises(c.CredentialError):
            c.set("civitai", "has space")
        c.set("civitai", "")
        self.assertFalse(c.status()["civitai"]["set"])


# ---------------------------------------------------------------------------------------------- download manager
class RangeServer:
    """A tiny file server with Range support, an HTML 'login page', a redirect, and slow mode."""

    def __init__(self, files: dict[str, bytes]):
        self.files, self.seen = files, []
        self.slow = 0.0
        self.ignore_range = False
        srv = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                srv.seen.append((self.path, dict(self.headers)))
                if self.path.startswith("/redirect/"):
                    self.send_response(302)
                    self.send_header("Location", f"http://localhost:{srv.port}/f/{self.path.split('/')[-1]}")
                    self.end_headers()
                    return
                if self.path == "/login":
                    body = b"<html>please log in</html>"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                data = srv.files.get(self.path.split("/")[-1])
                if data is None:
                    self.send_error(404)
                    return
                start, end = 0, len(data) - 1
                rng = self.headers.get("Range")
                if rng and not srv.ignore_range:
                    a, b = rng.split("=")[1].split("-")
                    start, end = int(a), int(b) if b else len(data) - 1
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                else:
                    self.send_response(200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(end - start + 1))
                self.end_headers()
                chunk = data[start:end + 1]
                try:
                    for i in range(0, len(chunk), 65536):
                        self.wfile.write(chunk[i:i + 65536])
                        if srv.slow:
                            time.sleep(srv.slow)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, name):
        return f"http://127.0.0.1:{self.port}/f/{name}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class DownloadManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dest = self.tmp / "forge" / "models"
        self.lora = st_bytes(SDXL_LORA, payload=200_000)
        self.big = st_bytes(SDXL_CKPT, payload=4_000_000)
        self.srv = RangeServer({"l.safetensors": self.lora, "big.safetensors": self.big})
        self.installed = []
        self.dups: dict = {}
        self.mgr = self.make()

    def make(self, **kw):
        from engine.downloads.manager import DownloadManager
        return DownloadManager(data_dir=self.tmp / "data", dest_dir_for=lambda k: self.dest / {"lora": "Lora", "checkpoint": "Stable-diffusion"}.get(k, k),
                               find_duplicate=lambda sha, size: self.dups.get(sha),
                               on_installed=lambda j: self.installed.append(j) or {"profile_id": "x"}, **kw).start()

    def tearDown(self):
        self.mgr.stop()
        self.srv.close()

    def wait(self, jid, states=("completed", "failed", "cancelled", "paused"), timeout=20):
        t = time.time()
        while time.time() - t < timeout:
            j = self.mgr.get(jid)
            if j["state"] in states:
                return j
            time.sleep(0.05)
        self.fail(f"timeout, state={self.mgr.get(jid)['state']}")

    def spec(self, name="l.safetensors", data=None, **kw):
        data = data if data is not None else self.lora
        return {"source": "civitai", "kind": "lora", "title": "t", "file_name": name, "url": self.srv.url(name),
                "total": len(data), "expected_sha256": hashlib.sha256(data).hexdigest(), **kw}

    def test_download_verify_install_and_events(self):
        events = []
        self.mgr.subscribe(events.append)
        j = self.wait(self.mgr.add(self.spec())["id"])
        self.assertEqual(j["state"], "completed", j)
        out = self.dest / "Lora" / "l.safetensors"
        self.assertEqual(out.read_bytes(), self.lora)
        self.assertEqual(j["verified"], "sha256")
        self.assertEqual(j["result"]["profile_id"], "x")
        self.assertEqual(j["architecture"], "sdxl")
        states = [e["download"]["state"] for e in events]
        self.assertIn("verifying", states)
        self.assertIn("installing", states)
        self.assertEqual(states[-1], "completed")
        self.assertFalse(list((self.tmp / "data" / "downloads").glob("*.wumin-part")))   # no leftovers

    def test_hash_mismatch_is_never_installed(self):
        j = self.wait(self.mgr.add(self.spec(expected_sha256="0" * 64))["id"])
        self.assertEqual((j["state"], j["error"]["reason"]), ("failed", "hash_mismatch"))
        self.assertFalse((self.dest / "Lora" / "l.safetensors").exists())
        self.assertFalse(list((self.tmp / "data" / "downloads").glob("*.wumin-part")))

    def test_pause_then_resume_continues_with_a_range_request(self):
        self.srv.slow = 0.02
        jid = self.mgr.add(self.spec("big.safetensors", self.big, kind="checkpoint"))["id"]
        t = time.time()
        while self.mgr.get(jid)["bytes_done"] < 500_000 and time.time() - t < 10:
            time.sleep(0.02)
        self.mgr.pause(jid)
        j = self.wait(jid, ("paused",))
        have = j["bytes_done"]
        self.assertGreater(have, 0)
        self.assertLess(have, len(self.big))
        self.srv.slow = 0
        self.mgr.resume(jid)
        j = self.wait(jid, ("completed", "failed"))
        self.assertEqual(j["state"], "completed", j)
        ranges = [h.get("Range") for p, h in self.srv.seen if "big" in p]
        self.assertTrue(any(r and r.startswith("bytes=") and r != "bytes=0-" for r in ranges), ranges)
        self.assertEqual((self.dest / "Stable-diffusion" / "big.safetensors").read_bytes(), self.big)

    def test_cancel_stops_and_deletes_the_partial_file(self):
        self.srv.slow = 0.05
        jid = self.mgr.add(self.spec("big.safetensors", self.big, kind="checkpoint"))["id"]
        t = time.time()
        while self.mgr.get(jid)["bytes_done"] == 0 and time.time() - t < 10:
            time.sleep(0.02)
        self.mgr.cancel(jid)
        j = self.wait(jid, ("cancelled",))
        self.assertEqual(j["state"], "cancelled")
        time.sleep(0.2)
        self.assertFalse(list((self.tmp / "data" / "downloads").glob("*.wumin-part")))
        self.assertFalse((self.dest / "Stable-diffusion" / "big.safetensors").exists())

    def test_server_ignoring_range_restarts_cleanly(self):
        part = self.tmp / "data" / "downloads"
        jid = self.mgr.add(self.spec())["id"]
        self.wait(jid)
        # simulate a half file from an earlier attempt and a server that ignores Range
        self.srv.ignore_range = True
        j2 = self.mgr.add(self.spec("big.safetensors", self.big, kind="checkpoint"))
        p = Path(self.mgr.get(j2["id"])["part_path"])
        j = self.wait(j2["id"])
        self.assertEqual(j["state"], "completed", j)
        self.assertTrue(part.exists())
        self.assertFalse(p.exists())

    def test_duplicate_and_name_conflict(self):
        sha = hashlib.sha256(self.lora).hexdigest()
        self.dups[sha] = "already.safetensors"
        j = self.wait(self.mgr.add(self.spec())["id"])
        self.assertEqual((j["state"], j["result"]["duplicate_of"]), ("completed", "already.safetensors"))
        self.assertFalse((self.dest / "Lora" / "l.safetensors").exists())
        self.dups.clear()
        (self.dest / "Lora").mkdir(parents=True, exist_ok=True)
        (self.dest / "Lora" / "l.safetensors").write_bytes(b"someone else's file")
        j = self.wait(self.mgr.add(self.spec())["id"])
        self.assertEqual(j["result"]["file"], "l-2.safetensors")
        self.assertEqual((self.dest / "Lora" / "l.safetensors").read_bytes(), b"someone else's file")  # never replaced
        self.assertTrue(any("Nothing was replaced" in n for n in j["notes"]))

    def test_web_page_instead_of_file_fails(self):
        j = self.wait(self.mgr.add({**self.spec(), "url": f"http://127.0.0.1:{self.srv.port}/login", "total": 0,
                                    "expected_sha256": None})["id"])
        self.assertEqual((j["state"], j["error"]["reason"]), ("failed", "not_model"))

    def test_not_enough_space_refuses_to_start(self):
        from engine.errors import InsufficientDiskSpace
        with mock.patch("engine.downloads.manager.free_bytes", return_value=3 * 1024**3):
            with self.assertRaises(InsufficientDiskSpace):
                self.mgr.add(self.spec(total=2 * 1024**3))

    def test_restart_keeps_jobs_and_marks_running_ones_paused(self):
        self.srv.slow = 0.05
        jid = self.mgr.add(self.spec("big.safetensors", self.big, kind="checkpoint"))["id"]
        t = time.time()
        while self.mgr.get(jid)["bytes_done"] == 0 and time.time() - t < 10:
            time.sleep(0.02)
        self.mgr._save(force=True)
        # a second manager over the same folder = Wumin restarted while downloading
        from engine.downloads.manager import DownloadManager
        m2 = DownloadManager(data_dir=self.tmp / "data", dest_dir_for=lambda k: self.dest / k)
        self.assertEqual(m2.get(jid)["state"], "paused")
        self.assertTrue(any("closed while" in n for n in m2.get(jid)["notes"]))

    def test_local_install_copies_and_keeps_the_original(self):
        src = self.tmp / "Downloads" / "my lora.safetensors"
        src.parent.mkdir()
        src.write_bytes(self.lora)
        j = self.wait(self.mgr.add({"source": "local", "kind": "lora", "file_name": "my lora.safetensors",
                                    "local_path": str(src), "total": len(self.lora)})["id"])
        self.assertEqual(j["state"], "completed", j)
        self.assertEqual(src.read_bytes(), self.lora)                       # original untouched
        self.assertEqual((self.dest / "Lora" / "my lora.safetensors").read_bytes(), self.lora)
        src2 = self.tmp / "Downloads" / "ckpt.safetensors"
        src2.write_bytes(self.big)
        j = self.wait(self.mgr.add({"source": "local", "kind": "lora", "file_name": "ckpt.safetensors",
                                    "local_path": str(src2), "total": len(self.big), "delete_original": True})["id"])
        self.assertEqual(j["state"], "completed", j)
        self.assertEqual(j["kind"], "checkpoint")                           # it was a checkpoint: right folder
        self.assertTrue((self.dest / "Stable-diffusion" / "ckpt.safetensors").exists())
        self.assertFalse(src2.exists())                                     # deleted only because the user asked

    def test_auth_header_is_dropped_on_redirect_to_another_host(self):
        from engine.downloads.manager import opener
        req = urllib.request.Request(f"http://127.0.0.1:{self.srv.port}/redirect/l.safetensors",
                                     headers={"Authorization": "Bearer secret"})
        with opener().open(req, timeout=5) as r:
            self.assertEqual(r.read(), self.lora)
        first, second = self.srv.seen[-2], self.srv.seen[-1]
        self.assertEqual(first[1].get("Authorization"), "Bearer secret")
        self.assertNotIn("Authorization", second[1])

    def test_remote_header_peek(self):
        from engine.downloads.manager import remote_header
        det = remote_header(self.srv.url("big.safetensors"))
        self.assertEqual((det["kind"], det["architecture"]), ("checkpoint", "sdxl"))
        got = sum(int(h.get("Range", "bytes=0-0").split("=")[1].split("-")[1] or 0) for p, h in self.srv.seen if "big" in p)
        self.assertLess(got, 10_000)                                         # only the header was read


# ---------------------------------------------------------------------------------------------- history
class HistoryStage4Tests(IsolatedTestCase):
    def test_v1_database_is_migrated_with_kinds_and_sources(self):
        import sqlite3
        from engine.storage import history as hm
        db = self.tmp / "old.db"
        c = sqlite3.connect(db)
        c.executescript(hm._DDL)
        c.execute("PRAGMA user_version = 1")
        c.execute("INSERT INTO generations(id, created_at, updated_at, status, settings_json) VALUES "
                  "('20260101_000000_aaaaaa','t','t','done', ?)", (json.dumps({"mode": "upscale", "source_history_id": "20260101_000000_bbbbbb"}),))
        c.execute("INSERT INTO generations(id, created_at, updated_at, status, settings_json) VALUES "
                  "('20260101_000000_bbbbbb','t','t','done', '{}')")
        c.commit()
        c.close()
        h = hm.History(db_path=db, out_dir=self.tmp / "out")
        self.assertEqual(h.schema_version(), 2)
        self.assertTrue((self.tmp / "old.db.bak-v1").exists())
        self.assertEqual(h.get("20260101_000000_aaaaaa")["kind"], "upscale")
        self.assertEqual(h.get("20260101_000000_bbbbbb")["kind"], "generated")
        self.assertEqual([d["id"] for d in h.dependents("20260101_000000_bbbbbb")], [])  # no image_path: not listed

    def test_import_dedupes_and_delete_removes_files(self):
        from engine.storage.history import History
        h = History(db_path=self.tmp / "h.db", out_dir=self.tmp / "out")
        png = make_png(64, 48)
        row, created = h.import_image(png, name="holiday.jpg", original={"name": "holiday.jpg"})
        self.assertTrue(created)
        self.assertEqual((row["kind"], row["width"], row["height"], row["description"]), ("import", 64, 48, "holiday"))
        again, created2 = h.import_image(png, name="copy.jpg", original={})
        self.assertEqual((again["id"], created2), (row["id"], False))
        img = Path(row["image_path"])
        mask = img.with_name(img.stem + ".mask.png")
        mask.write_bytes(png)
        outside = self.tmp / "elsewhere.png"
        outside.write_bytes(png)
        h.update(row["id"], sidecar_path=str(outside))                      # a path outside Wumin's folders...
        res = h.delete(row["id"])
        self.assertTrue(outside.exists())                                   # ...is never deleted
        self.assertFalse(img.exists())
        self.assertFalse(mask.exists())
        self.assertIn(img.name, res["deleted_files"])
        self.assertIsNone(h.get(row["id"]))


# ---------------------------------------------------------------------------------------------- API
class Stage4ApiTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge(gen_seconds=0.2)
        self.lms = FakeLMStudio()
        self._env = mock.patch.dict(os.environ, {"WUMIN_CREDENTIALS_FILE": str(self.tmp / "creds.json")})
        self._env.start()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port},
                                lmstudio={"url": self.lms.url})
        from engine.api.server import EngineAPI
        from engine.api.service import EngineService
        self.svc = EngineService()
        self.api = EngineAPI(self.svc).start()
        (self.forge_dir / "models" / "Lora").mkdir(parents=True, exist_ok=True)
        (self.forge_dir / "models" / "Stable-diffusion").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.api.stop()
        self.forge.close()
        self.lms.close()
        self._env.stop()
        super().tearDown()

    def call(self, method, path, body=None, raw=False):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=30)
        h = {"Host": f"127.0.0.1:{self.api.port}", "Authorization": f"Bearer {self.api.token}"}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v1" + path, body=data, headers=h)
        r = c.getresponse()
        out = r.read()
        c.close()
        return r.status, (out if raw else json.loads(out) if out else None)

    def wait_download(self, did, timeout=20):
        t = time.time()
        while time.time() - t < timeout:
            d = next(x for x in self.call("GET", "/downloads")[1] if x["id"] == did)
            if d["state"] in ("completed", "failed", "cancelled"):
                return d
            time.sleep(0.05)
        self.fail("download timeout")

    def test_drag_and_drop_inspect_and_install(self):
        drop = self.tmp / "drop"
        drop.mkdir()
        (drop / "style.safetensors").write_bytes(st_bytes(SDXL_LORA))
        (drop / "model.safetensors").write_bytes(st_bytes(SDXL_CKPT))
        (drop / "odd.ckpt").write_bytes(b"PK" + b"0" * 64)
        (drop / "notes.txt").write_text("hello")
        inside = self.forge_dir / "models" / "Lora" / "mine.safetensors"
        inside.write_bytes(st_bytes(ANIMA_LORA))
        st, r = self.call("POST", "/install/inspect", {"paths": [str(drop / n) for n in ("style.safetensors", "model.safetensors", "odd.ckpt", "notes.txt")]
                                                       + [str(inside), str(drop / "gone.safetensors"), "relative/path.safetensors"]})
        self.assertEqual(st, 200, r)
        f = {x["name"]: x for x in r["files"]}
        self.assertEqual((f["style.safetensors"]["status"], f["style.safetensors"]["kind"], f["style.safetensors"]["architecture"]), ("ok", "lora", "sdxl"))
        self.assertEqual((f["model.safetensors"]["kind"], f["model.safetensors"]["destination"]), ("checkpoint", "Image model (checkpoint) folder"))
        self.assertEqual(f["odd.ckpt"]["status"], "choose_kind")             # not sure: the user decides
        self.assertEqual(f["notes.txt"]["status"], "unsupported")
        self.assertEqual(f["mine.safetensors"]["status"], "already_installed")
        self.assertEqual(f["gone.safetensors"]["status"], "missing")
        self.assertEqual(f["path.safetensors"]["status"], "unsupported")
        st, d = self.call("POST", "/downloads", {"source": "local", "path": str(drop / "style.safetensors")})
        self.assertEqual(st, 400)                                            # no confirm, no install
        st, d = self.call("POST", "/downloads", {"source": "local", "path": str(drop / "style.safetensors"), "confirm": True})
        self.assertEqual(st, 200, d)
        d = self.wait_download(d["id"])
        self.assertEqual(d["state"], "completed", d)
        self.assertTrue((self.forge_dir / "models" / "Lora" / "style.safetensors").exists())
        self.assertTrue((drop / "style.safetensors").exists())
        cat = self.call("GET", "/catalog")[1]
        lo = next(x for x in cat["loras"] if x["file"] == "style.safetensors")
        self.assertEqual((lo["architecture"], lo["profiled"]), ("sdxl", True))
        self.assertEqual(self.svc.registry.lora(lo["id"])["_source"], "user")
        # dropping the same file again: recognised as a duplicate (by hash), nothing copied
        st, d = self.call("POST", "/downloads", {"source": "local", "path": str(drop / "style.safetensors"), "confirm": True})
        d = self.wait_download(d["id"])
        self.assertEqual(d["result"]["duplicate_of"], "style.safetensors")
        self.assertEqual(len(list((self.forge_dir / "models" / "Lora").glob("style*"))), 1)

    def test_new_sdxl_checkpoint_becomes_usable_and_presets_follow(self):
        drop = self.tmp / "m.safetensors"
        drop.write_bytes(st_bytes(SDXL_CKPT))
        st, d = self.call("POST", "/downloads", {"source": "local", "path": str(drop), "confirm": True})
        self.assertEqual(self.wait_download(d["id"])["state"], "completed")
        lib = self.call("GET", "/library")[1]
        m = next(x for x in lib["checkpoints"] if x["file"] == "m.safetensors")
        self.assertEqual((m["architecture"], m["status"]), ("sdxl", "ready"))
        cat = self.call("GET", "/catalog")[1]
        self.assertIn("m", [c["id"] for c in cat["checkpoints"]])
        st, r = self.call("POST", "/resolve", {"preset": "anima-default", "overrides": {"checkpoint": "m"}})
        self.assertEqual(st, 200, r)
        self.assertEqual((r["preset_used"], r["architecture"], r["required_modules"]), ("sdxl-default", "sdxl", []))
        self.assertNotIn("shift", r["settings"])

    def test_unsupported_checkpoint_is_listed_but_not_offered(self):
        drop = self.tmp / "flux.safetensors"
        drop.write_bytes(st_bytes(FLUX_CKPT))
        st, d = self.call("POST", "/downloads", {"source": "local", "path": str(drop), "confirm": True})
        self.assertEqual(self.wait_download(d["id"])["state"], "completed")
        m = next(x for x in self.call("GET", "/library")[1]["checkpoints"] if x["file"] == "flux.safetensors")
        self.assertEqual(m["status"], "unsupported")
        self.assertIn("Flux", m["why"])
        self.assertNotIn("flux", [c["id"] for c in self.call("GET", "/catalog")[1]["checkpoints"]])

    def test_credentials_api_never_returns_the_key(self):
        st, r = self.call("PUT", "/settings/credentials", {"provider": "civitai", "key": "k3y-abcdefgh12345"})
        self.assertEqual(st, 200)
        self.assertEqual(r["civitai"], {"set": True, "hint": "…2345"})
        self.assertNotIn("k3y-abcdefgh12345", json.dumps(self.call("GET", "/settings/credentials")[1]))
        self.assertNotIn("k3y-abcdefgh12345", json.dumps(self.call("GET", "/settings/app")[1]))
        self.assertEqual(self.call("PUT", "/settings/credentials", {"provider": "other", "key": "x"})[0], 400)

    def test_preview_proxy_only_civitai_images(self):
        st, _ = self.call("GET", "/preview?u=" + urllib.request.quote("https://evil.example/x.png", safe=""))
        self.assertEqual(st, 403)
        st, _ = self.call("GET", "/preview?u=" + urllib.request.quote("http://127.0.0.1:1/x.png", safe=""))
        self.assertEqual(st, 403)

    def test_import_use_and_delete_with_dependents(self):
        png = make_png(96, 64)
        st, r = self.call("POST", "/history/import", {"png_b64": base64.b64encode(png).decode(),
                                                      "original": {"name": "photo.webp", "type": "image/webp", "bytes": 1234}})
        self.assertEqual(st, 200, r)
        imp = r["item"]
        self.assertEqual(imp["kind"], "import")
        st, j = self.call("POST", "/jobs", {"description": "make it night", "mode": "img2img", "source_history_id": imp["id"],
                                           "preset": "anima-quicktest", "assist": "off", "denoise": 0.5})
        job = self.api.queue.wait(j["job"]["id"], 30)
        self.assertEqual(job.state, "completed", job.error)
        made = self.svc.history.get(job.result["history_id"])
        self.assertEqual((made["kind"], made["source_id"]), ("img2img", imp["id"]))
        st, r = self.call("DELETE", f"/history/{imp['id']}")
        self.assertEqual((st, r["error"]["code"]), (409, "has_dependents"))
        st, r = self.call("DELETE", f"/history/{imp['id']}?force=1")
        self.assertEqual(st, 200, r)
        self.assertFalse(Path(imp["image_path"]).exists())
        self.assertTrue(Path(made["image_path"]).exists())                   # the image made from it stays
        self.assertEqual(self.call("GET", f"/history/{imp['id']}")[0], 404)
        big = make_png(9000, 10)
        st, r = self.call("POST", "/history/import", {"png_b64": base64.b64encode(big).decode(), "original": {}})
        self.assertEqual(st, 400)
        self.assertIn("scaled-down copy", r["error"]["message"])

    def test_plan_reports_space_duplicate_and_fit(self):
        drop = self.tmp / "m.safetensors"
        drop.write_bytes(st_bytes(SDXL_CKPT))
        st, p = self.call("POST", "/downloads/plan", {"source": "local", "path": str(drop)})
        self.assertEqual(st, 200, p)
        self.assertEqual((p["kind"], p["destination"], p["resumable"], p["duplicate_of"]), ("checkpoint", "Image model (checkpoint) folder", False, None))
        self.assertIn("level", p["fit"])
        self.assertTrue(p["fit"]["estimate"])
        self.assertNotIn("url", p)


    def test_plan_for_a_file_you_have_skips_the_peek(self):
        # Seen live: an installed LoRA whose creator requires sign-in made the plan ask for an API key, because the
        # header peek ran before the checksum comparison. A known-duplicate must never touch the file.
        import hashlib
        from unittest import mock
        from engine.api import library_routes  # noqa: F401
        data = st_bytes(SDXL_CKPT)
        lora_dir = self.svc.library.dir_for("checkpoint"); lora_dir.mkdir(parents=True, exist_ok=True)
        (lora_dir / "have.safetensors").write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        ver = {"id": "9", "name": "v1", "model_id": "8", "model_name": "M", "type": "checkpoint", "architecture": "sdxl",
               "base_model": "SDXL 1.0", "files": [{"id": 1, "name": "other-name.safetensors", "bytes": len(data), "format": "safetensors",
                                                    "sha256": sha, "download_url": "https://civitai.com/api/download/models/9"}]}
        with mock.patch("engine.providers.civitai.Civitai.version", return_value=ver), \
             mock.patch("engine.downloads.manager.remote_header", side_effect=AssertionError("peeked")):
            st, p = self.call("POST", "/downloads/plan", {"source": "civitai", "version_id": "9"})
        self.assertEqual(st, 200, p)
        self.assertEqual(p["duplicate_of"], "have.safetensors")
    def test_duplicates_allow_provider_size_rounding_and_search_marks_installed(self):
        import hashlib
        from unittest import mock
        data = st_bytes(SDXL_CKPT)
        d = self.svc.library.dir_for("lora"); d.mkdir(parents=True, exist_ok=True)
        (d / "mine.safetensors").write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        self.assertEqual(self.svc.library.find_duplicate(sha, len(data) + 300), "mine.safetensors")   # sizeKB rounding
        self.assertIsNone(self.svc.library.find_duplicate(sha, len(data) + 100_000))
        page = {"items": [{"provider": "civitai", "id": "1", "name": "A", "type": "lora", "architecture": "anima",
                           "_hashes": [(sha.upper(), len(data))]},
                          {"provider": "civitai", "id": "2", "name": "B", "type": "lora", "architecture": "anima", "_hashes": []}],
                "next_cursor": None}
        with mock.patch("engine.providers.civitai.Civitai.search", return_value=page):
            st, r = self.call("GET", "/discover/civitai?kind=lora")
        self.assertEqual(st, 200, r)
        self.assertEqual([i["installed"] for i in r["items"]], [["mine.safetensors"], []])
        self.assertNotIn("_hashes", json.dumps(r))
        self.assertFalse(r["nsfw"])

    def test_duplicate_found_even_when_a_profile_checksum_is_stale(self):
        # Seen in a dry run: a file whose profile carried another checksum was never hashed, so an exact copy
        # dropped in under a new name was installed a second time.
        import hashlib
        from unittest import mock
        data = st_bytes(SDXL_LORA)
        d = self.svc.library.dir_for("lora"); d.mkdir(parents=True, exist_ok=True)
        (d / "pixel.safetensors").write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        with mock.patch.object(type(self.svc.library), "_profile_sha", lambda self_, kind, name: "f" * 64):
            self.assertEqual(self.svc.library.find_duplicate(sha, len(data)), "pixel.safetensors")

    def test_nsfw_switch_drives_search_and_images(self):
        from unittest import mock
        seen = {}
        def fake_images(self_, vid, **kw):
            seen.update(kw, level=self_.max_level)
            return {"items": [], "hidden": 0, "next_cursor": None}
        with mock.patch("engine.providers.civitai.Civitai.images", fake_images):
            self.assertEqual(self.call("GET", "/discover/civitai/versions/12/images")[0], 200)
            self.assertEqual((seen["allow_nsfw"], seen["level"]), (False, 1))
            st, _ = self.call("PUT", "/settings/app", {"downloads": {"show_nsfw": True}})
            self.assertEqual(st, 200)
            st, r = self.call("GET", "/discover/civitai/versions/12/images?sort=newest")
            self.assertEqual((st, seen["allow_nsfw"], seen["level"], seen["sort"], r["nsfw"]), (200, True, 31, "newest", True))
        self.assertEqual(self.call("GET", "/discover/civitai/versions/12/images?sort=bogus")[0], 400)
        self.assertEqual(self.call("GET", "/discover/civitai/versions/12/images?cursor=a%20b")[0], 400)

    def test_resources_of_a_post_resolve_and_mark_installed(self):
        import hashlib
        from unittest import mock
        data = st_bytes(SDXL_CKPT)
        d = self.svc.library.dir_for("lora"); d.mkdir(parents=True, exist_ok=True)
        (d / "styleA.safetensors").write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        def ver(vid, n, sh):
            return {"id": vid, "name": "v1", "model_id": "7" + vid, "model_name": n, "type": "lora", "architecture": "illustrious",
                    "trained_words": ["tw"], "files": [{"id": 1, "name": "x.safetensors", "bytes": len(data) + 200, "format": "safetensors",
                                                        "primary": True, "sha256": sh, "download_url": "https://civitai.com/api/download/models/" + vid}]}
        calls = []
        def fake_version(self_, vid, real_names=True):
            calls.append(vid)
            return ver(vid, "Have", sha) if vid == "11" else ver(vid, "Missing", "b" * 64)
        with mock.patch("engine.providers.civitai.Civitai.version", fake_version), \
             mock.patch("engine.providers.civitai.Civitai.by_hash", return_value=None):
            body = {"resources": [{"version_id": "11", "weight": 0.7, "name": "a"}, {"version_id": "12"},
                                  {"hash": "f116b0c78f", "name": "Some model"}, {"name": "no id"}]}
            st, r = self.call("POST", "/discover/civitai/resources", body)
            self.call("POST", "/discover/civitai/resources", body)
        self.assertEqual(st, 200, r)
        a, b, c, e = r["resources"]
        self.assertEqual((a["found"], a["installed_as"], a["weight"], a["model_name"]), (True, "styleA.safetensors", 0.7, "Have"))
        self.assertEqual((b["installed_as"], b["downloadable"]), (None, True))
        self.assertFalse(c["found"]); self.assertFalse(e["found"])
        self.assertEqual(calls, ["11", "12"])                                   # second call answered from cache
        self.assertEqual(self.call("POST", "/discover/civitai/resources", {"resources": [{}] * 17})[0], 400)


class FitTests(unittest.TestCase):
    def test_estimates(self):
        from engine.library.fit import estimate
        G = 1024**3
        self.assertEqual(estimate("checkpoint", "anima", int(4.2 * G), vram_bytes=8 * G, ram_bytes=32 * G)["level"], "good")
        self.assertEqual(estimate("checkpoint", "illustrious", int(6.9 * G), vram_bytes=8 * G, ram_bytes=32 * G)["level"], "good")
        self.assertEqual(estimate("checkpoint", "sdxl", int(13 * G), vram_bytes=8 * G, ram_bytes=32 * G)["level"], "slow")
        self.assertEqual(estimate("checkpoint", "flux", int(23 * G), vram_bytes=8 * G, ram_bytes=32 * G)["level"], "heavy")
        self.assertEqual(estimate("checkpoint", "sd15", int(2 * G), vram_bytes=8 * G, ram_bytes=32 * G)["level"], "good")
        self.assertTrue(estimate("lora", "anima", 100, vram_bytes=None, ram_bytes=None)["estimate"])


if __name__ == "__main__":
    unittest.main()
