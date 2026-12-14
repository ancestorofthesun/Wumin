"""Review screenshots of the real frontend in both themes (not part of the suite).
Run: SHOTS_THEME=dark python -m unittest tests.ui.shots_audit.Shots.test_shots"""
import http.client, json, os, time
from tests.ui.test_desktop_ui import DesktopUiTests

OUT = os.environ.get("SHOTS_OUT") or os.path.join(__import__("tempfile").gettempdir(), "wumin-shots")
THEME = os.environ.get("SHOTS_THEME", "dark")
LANG = os.environ.get("SHOTS_LANG", "en")
_CAT = {} if LANG == "en" else json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "app", "src", "i18n",
                                                           "locales", f"{LANG}.json"), encoding="utf-8"))


def T(s):
    """The label as the chosen language shows it, so the same steps work in every language."""
    return _CAT.get(s, s)


class Shots(DesktopUiTests):
    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=30)
        h = {"Host": f"127.0.0.1:{self.api.port}", "Authorization": f"Bearer {self.api.token}", "Content-Type": "application/json"}
        c.request(method, "/api/v1" + path, body=json.dumps(body).encode() if body is not None else None, headers=h)
        r = c.getresponse(); raw = r.read(); c.close()
        return r.status, raw

    def shot(self, name):
        time.sleep(0.7)
        self.page.screenshot(path=os.path.join(OUT, f"{LANG}-{THEME}-{name}.png"), timeout=8000)
        print("shot", name, flush=True)

    def step(self, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            print("step failed:", str(e)[:200], flush=True)

    def nav(self, name):
        self.step(lambda: self.page.locator(".mainnav").get_by_role("button", name=T(name)).click(timeout=5000))

    def esc(self):
        self.step(lambda: self.page.keyboard.press("Escape")); time.sleep(0.3)

    def test_shots(self):
        print(self.call("PUT", "/settings/app", {"ui": {"theme": THEME, "language": None if LANG == "en" else LANG}})[0], flush=True)
        a = self.api
        self.page.goto(f"http://127.0.0.1:{self.static.server_address[1]}/#engine={a.url}&token={a.token}&mt={a.media_token}")
        self.step(lambda: self.page.locator(".home-greet h1").wait_for(timeout=15000))
        self.shot("01-home-first")
        self.step(lambda: self.page.locator("#home-prompt").fill("a lone swordswoman on a stone bridge in mist"))
        self.step(lambda: self.page.locator(".composer").get_by_role("button", name=T("Generate")).click(timeout=5000))
        self.step(lambda: self.page.locator(".progress-card").wait_for(timeout=10000)); self.shot("02-create-working")
        self.step(lambda: self.page.locator(".result-wrap .zoom-image img").wait_for(timeout=25000)); self.shot("03-create-finished")
        for t in ("Characters", "Adjustments", "Sampling"):
            self.step(lambda t=t: self.page.locator(".section-title", has_text=T(t)).click(timeout=3000))
        self.step(lambda: self.page.locator(".create-scroll").evaluate("e => e.scrollTop = 500")); self.shot("04-create-more")
        self.step(lambda: self.page.locator(".create .style-pick").click(timeout=3000)); self.shot("05-style-picker"); self.esc()
        self.step(lambda: self.page.get_by_role("button", name=T("Preview prompt")).click(timeout=3000)); self.shot("06-preview-prompt"); self.esc()
        self.step(lambda: self.page.locator(".create .section").get_by_role("button", name=T("Manage")).click(timeout=3000)); self.shot("07-characters"); 
        self.step(lambda: self.page.locator(".dialog").get_by_role("button", name=T("Create a character")).click(timeout=3000)); self.shot("08-character-form"); self.esc(); self.esc()
        self.step(lambda: self.page.get_by_role("button", name=T("Browse LoRAs")).click(timeout=3000)); self.shot("09-lora-browser"); self.esc()
        self.step(lambda: self.page.locator(".result-bar").get_by_role("button", name=T("Upscale")).click(timeout=3000, force=True)); self.shot("10-upscale"); self.esc()
        self.step(lambda: self.page.locator(".result-bar").get_by_role("button", name=T("Fix an area")).click(timeout=3000, force=True)); self.shot("11-inpaint"); self.esc()
        self.nav("Gallery"); self.shot("12-gallery")
        self.step(lambda: self.page.locator(".side-preview").click(timeout=3000)); self.shot("13-viewer"); self.esc()
        self.nav("Library"); self.shot("14-library-models")
        for tab in ("LoRAs", "Discover", "Downloads"):
            self.step(lambda tab=tab: self.page.locator(".library-head").get_by_role("button", name=T(tab)).click(timeout=3000)); self.shot(f"15-library-{tab.lower()}")
        self.step(lambda: self.page.keyboard.press("Control+,")); self.shot("16-settings-appearance")
        self.step(lambda: self.page.locator(".settings-nav").get_by_role("button", name=T("Engines")).click(timeout=3000)); self.shot("17-settings-engines"); self.esc()
        self.nav("Home"); self.shot("18-home-returning")
