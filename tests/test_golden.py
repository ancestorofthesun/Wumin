"""10 golden prompt cases through the real resolve -> validate -> compile -> payload path (fake Forge, fixture intents)."""

from engine.prompting.golden import check_preview, load_cases
from tests.base import IsolatedTestCase
from tests.fakes import FakeForge


class GoldenPromptTests(IsolatedTestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases()

    def setUp(self):
        super().setUp()
        self.forge = FakeForge()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port})
        from engine.api.service import EngineService
        self.svc = EngineService()

    def tearDown(self):
        self.forge.close()
        super().tearDown()

    def test_there_are_ten_cases(self):
        self.assertEqual(len(self.cases), 10)

    def test_cases(self):
        from engine.api import validate
        from engine.jobs.preview import compile_preview
        report = {}
        for case in self.cases:
            with self.subTest(case=case["id"]):
                body = validate.generate_request({"description": case["description"], "preset": case["preset"],
                                                  "overrides": case["overrides"]})
                prev = compile_preview(self.svc, body, case["fixture_intent"])
                fails = check_preview(case, prev)
                report[case["id"]] = prev["compiled"]["positive"]
                self.assertEqual(fails, [], f"{case['id']}:\n{prev['compiled']['positive']}\n--\n{prev['compiled']['negative']}")
                # determinism
                self.assertEqual(compile_preview(self.svc, body, case["fixture_intent"])["compiled"], prev["compiled"])
                self.assertFalse(self.forge.posts("/sdapi/v1/txt2img"))
