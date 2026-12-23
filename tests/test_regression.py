"""명령행 실행과 리포트의 회귀 검사. 모든 출력은 임시 디렉터리에 둔다."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"


class RegressionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def cli(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "sku_checker.py"), *args],
            cwd=self.work, capture_output=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def report(self):
        return json.loads((self.work / "report.json").read_text(encoding="utf-8"))

    def test_sample_matches_documented_counts(self):
        self.cli("--products", str(SAMPLES / "products_sample.csv"),
                 "--options", str(SAMPLES / "options_sample.csv"),
                 "--json", "report.json", expected=1)
        data = self.report()
        self.assertEqual([f["rows"] for f in data["files"]], [28, 38])
        self.assertEqual(data["summary"]["rows"], 66)
        self.assertEqual(len(data["findings"]), 28)
        for severity, count in (("critical", 13), ("warning", 12), ("info", 3)):
            self.assertEqual(data["summary"][severity], count)
            self.assertEqual(sum(f["severity"] == severity for f in data["findings"]), count)

    def test_bad_grouping_blocks_upload_without_inventing_a_price(self):
        (self.work / "p.csv").write_text(
            '상품코드,상품명,판매가,할인가\nA,가방,"12,90",1500\nB,모자,1000,"1,29,00"\n',
            encoding="utf-8",
        )
        self.cli("--products", "p.csv", "--json", "report.json", expected=1)
        findings = self.report()["findings"]
        errors = [(f["check"], f["row"], f["column"]) for f in findings if f["severity"] == "critical"]
        self.assertEqual(errors, [("NUM-01", 2, "판매가"), ("NUM-01", 3, "할인가")])
        self.assertFalse(any(f["check"] == "NUM-02" for f in findings))

    def test_bad_grouping_in_option_price_and_stock(self):
        (self.work / "o.csv").write_text(
            "상품코드;옵션1;옵션가;옵션재고\nA;검정;1,,000;2,0\n", encoding="utf-8"
        )
        self.cli("--options", "o.csv", "--json", "report.json", expected=1)
        errors = [f for f in self.report()["findings"] if f["severity"] == "critical"]
        self.assertEqual({(f["check"], f["column"]) for f in errors},
                         {("NUM-01", "옵션가"), ("NUM-01", "옵션재고")})

    def test_valid_grouping_still_allows_stock_comparison(self):
        (self.work / "p.csv").write_text(
            '상품코드,상품명,판매가,재고수량\nA,책상,"1,200,000","1,200"\n', encoding="utf-8"
        )
        (self.work / "o.csv").write_text(
            '상품코드,옵션1,옵션가,옵션재고\nA,검정,"-1,000",1200\n', encoding="utf-8"
        )
        self.cli("--products", "p.csv", "--options", "o.csv", "--check-stock",
                 "--fail-on", "warning", "--json", "report.json")
        data = self.report()
        self.assertEqual(data["status"], "통과")
        self.assertEqual(data["stock_check"]["compared"], 1)
        self.assertEqual(data["stock_check"]["mismatched"], 0)

    def test_no_input_is_usage_error_even_with_fail_on_never(self):
        self.cli("--fail-on", "never", expected=2)
        self.assertFalse((self.work / "report.html").exists())

    def test_never_preserves_critical_findings_without_html(self):
        (self.work / "p.csv").write_text("상품코드,상품명,판매가\nA,가방,0\n", encoding="utf-8")
        self.cli("--products", "p.csv", "--out", "", "--json", "report.json",
                 "--fail-on", "never")
        self.assertEqual(self.report()["summary"]["critical"], 1)
        self.assertFalse((self.work / "report.html").exists())

    def test_cp949_warning_affects_only_strict_threshold(self):
        (self.work / "p.csv").write_text("상품코드,상품명,판매가\nA,가방,1000\n", encoding="cp949")
        for threshold, code in (("critical", 0), ("warning", 1)):
            with self.subTest(threshold=threshold):
                self.cli("--products", "p.csv", "--fail-on", threshold,
                         "--json", "report.json", expected=code)
                findings = self.report()["findings"]
                self.assertIn(("ENC-01", "warning"), [(f["check"], f["severity"]) for f in findings])

    def test_cli_overrides_one_config_column_and_row_limit(self):
        (self.work / "p.csv").write_text("품목키;상품명;기존가;새가격\nA;모자;0;7000\n", encoding="utf-8")
        (self.work / "o.csv").write_text("상품코드\t옵션1\nA\t빨강\n", encoding="utf-8")
        config = {"columns": {"products": {"sku": "품목키", "price": "기존가"}}, "max_rows": 1}
        (self.work / "shop.json").write_text(json.dumps(config), encoding="utf-8-sig")
        self.cli("--products", "p.csv", "--options", "o.csv", "--config", "shop.json",
                 "--map", "products.price=새가격", "--max-rows", "2",
                 "--fail-on", "warning", "--json", "report.json")
        data = self.report()
        self.assertEqual(data["limits"]["max_rows"], 2)
        self.assertEqual(data["files"][0]["mapping"]["판매가"], "새가격")
        self.assertEqual(data["status"], "통과")

    def test_html_escapes_sku_but_json_keeps_original(self):
        sku = "<b>A&B</b>"
        (self.work / "p.csv").write_text(f"상품코드,상품명,판매가\n{sku},가방,0\n", encoding="utf-8")
        self.cli("--products", "p.csv", "--json", "report.json", expected=1)
        html = (self.work / "report.html").read_text(encoding="utf-8")
        self.assertNotIn(sku, html)
        self.assertIn("&lt;b&gt;A&amp;B&lt;/b&gt;", html)
        self.assertIn(sku, [f["sku"] for f in self.report()["findings"]])

    def test_options_alone_detect_duplicates_only_within_each_sku(self):
        (self.work / "o.csv").write_text(
            "상품코드,옵션1,옵션2\nA,검정,M\nB,검정,M\nA,검정,L\na,검정,m\n", encoding="utf-8"
        )
        self.cli("--options", "o.csv", "--json", "report.json", expected=1)
        findings = self.report()["findings"]
        self.assertEqual([f["row"] for f in findings if f["check"] == "OPT-03"], [5])
        self.assertFalse(any(f["check"] in ("OPT-01", "OPT-02") for f in findings))
        self.assertTrue(any(f["check"] == "RUN-01" for f in findings))
