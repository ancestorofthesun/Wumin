"""The desktop app's TypeScript contract (contracts/engine-api.ts) vs. what the engine really returns."""

import http.client
import json
from pathlib import Path

from tests.base import IsolatedTestCase
from tests.fakes import FakeForge

REQ = json.loads((Path(__file__).resolve().parent.parent / "contracts" / "required-fields.json").read_text())


class ContractTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port})
        from engine.api.server import EngineAPI
        from engine.api.service import EngineService
        self.api = EngineAPI(EngineService()).start()

    def tearDown(self):
        self.api.stop()
        self.forge.close()
        super().tearDown()

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=15)
        h = {"Host": f"127.0.0.1:{self.api.port}", "Authorization": f"Bearer {self.api.token}"}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v1" + path, body=data, headers=h)
        r = c.getresponse()
        out = json.loads(r.read())
        c.close()
        return r.status, out

    def has(self, name, obj):
        missing = [k for k in REQ[name] if k not in obj]
        self.assertEqual(missing, [], f"{name} lacks {missing}")

    def test_shapes(self):
        self.has("Health", self.call("GET", "/health")[1])
        self.has("Status", self.call("GET", "/status")[1])
        s = self.call("GET", "/settings/app")[1]
        self.has("AppSettings", s)
        self.has("UiSettings", s["ui"])
        for p in self.call("GET", "/presets")[1]:
            self.has("PresetSummary", p)
        st, r = self.call("POST", "/jobs", {"description": "a cat", "preset": "anima-quicktest", "assist": "off"})
        self.assertEqual(st, 202)
        self.has("Job", r["job"])
        self.api.queue.wait(r["job"]["id"], 20)
        job = self.call("GET", f"/jobs/{r['job']['id']}")[1]
        self.has("Job", job)
        self.has("GenerateResult", job["result"])
        ev = self.call("GET", "/events?after=0")[1]
        self.has("EventsReplay", ev)
        for e in ev["events"]:
            self.has("EngineEvent", e)
        for h in self.call("GET", "/history")[1]:
            self.has("HistoryItem", h)
        self.has("HistoryPage", self.call("GET", "/history?paged=1&status=done")[1])
        cat = self.call("GET", "/catalog")[1]
        self.has("Catalog", cat)
        for a in cat["architectures"].values():
            self.has("ArchitectureInfo", a)
        for lo in cat["loras"]:
            self.has("LoraInfo", lo)
        self.has("RefineCapability", cat["refine"])
        self.has("ForgeOptions", cat["forge_options"])
        self.has("ResolvePreview", self.call("POST", "/resolve", {"preset": "anima-default"})[1])
        st, err = self.call("GET", "/jobs/nope")
        self.assertEqual(st, 404)
        self.has("ErrorBody.error", err["error"])
