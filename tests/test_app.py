import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import which
from threading import Thread
import unittest

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
STORAGE_KEY = "news-intelligence-prototype-2026"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class MarketAppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = partial(QuietHandler, directory=str(ROOT))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_BIN") or which("chromium")
        )

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 375, "height": 812})
        self.addCleanup(self.page.close)

    def state(self):
        return self.page.evaluate("key => JSON.parse(localStorage.getItem(key))", STORAGE_KEY)

    def test_switch_levels_and_keep_fee_adjusted_decision(self):
        page = self.page
        page.goto(self.url + "#news/chips")
        expect(page.get_by_role("heading", name="何が起きた？")).to_be_visible()
        page.locator('a[href^="#practice/chips/"]').first.click()
        form = page.locator("[data-practice-plan]")
        form.locator('[name="ticker"]').select_option("68X1")
        for name, value in {"entry": "1000", "shares": "10", "fee": "50", "fall": "10"}.items():
            form.locator(f'[name="{name}"]').fill(value)
        form.locator('[name="reason"]').fill("受注額が確定するまで待つ。")
        page.get_by_role("button", name="詳細", exact=True).click()
        expect(form.locator('[name="entry"]')).to_have_value("1000")
        expect(form.locator(".practice-result").nth(1)).to_contain_text("−￥100")
        expect(form.locator(".practice-result").nth(2)).to_contain_text("−￥1,100")
        form.get_by_role("button", name="条件と理由を保存").click()
        note = page.locator("details.practice-record").first
        note.locator("summary").click()
        note.locator('[name="reflection"]').fill("代替品の受注も確認する。")
        note.get_by_role("button", name="振り返りを追記").click()
        page.reload()
        note.locator("summary").click()
        expect(note).to_contain_text("受注額が確定するまで待つ。")
        expect(note).to_contain_text("代替品の受注も確認する。")
        expect(page.get_by_role("button", name="詳細", exact=True)).to_have_attribute("aria-pressed", "true")
        self.assertEqual(self.state()["practiceEntries"][0]["ticker"], "68X1")

    def test_comparison_uses_archived_prices_and_excludes_a_new_prediction(self):
        page = self.page
        page.goto(self.url + "#compare/p-seed")
        page.locator('[data-action="fetch-outcome"]').click()
        main = page.locator("main")
        expect(main.get_by_text("1.76 pp", exact=True)).to_be_visible()
        expect(main.get_by_text("1.16 pp", exact=True)).to_be_visible()
        page.goto(self.url + "#news/chips")
        page.locator('[data-action="prefill"]').click()
        page.get_by_role("button", name="デモ分析を実行").click()
        page.locator('[data-action="save-prediction"]').click()
        page.get_by_role("link", name="保存済みの予測を見る").click()
        expect(main).to_contain_text("この予測時点と銘柄に対応する価格記録はありません")
        expect(main.locator('[data-action="fetch-outcome"]')).to_have_count(0)

    def test_held_out_errors_determine_adoption(self):
        self.page.goto(self.url + "#training")
        self.page.locator('[data-action="train"]').click()
        run = self.state()["evaluations"][0]
        self.assertCountEqual(run["trainIds"], ["h7", "h3", "h5", "h2", "h6"])
        self.assertCountEqual(run["testIds"], ["h1", "h4"])
        self.assertAlmostEqual(run["current"]["mae"], 0.4283333333)
        self.assertAlmostEqual(run["candidate"]["mae"], 0.8408333333)
        expect(self.page.locator('[data-action="adopt"]')).to_be_disabled()
        self.page.reload()
        expect(self.page.locator('[data-action="train"]')).to_be_disabled()


if __name__ == "__main__":
    unittest.main()
