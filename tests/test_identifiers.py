"""상품 식별자가 가려지거나 스프레드시트에서 변형된 경우의 회귀 검사."""
import tempfile
import unittest
from pathlib import Path

from sku_checker import analyze, render_html


class IdentifierTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.p = Path(temp.name) / "products.csv"
        self.o = Path(temp.name) / "options.csv"

    def run_case(self, sku="A", option="검정,M,기본", name="모자"):
        self.p.write_text(f"상품코드,상품명,판매가,재고수량\n{sku},{name},1000,2\n", encoding="utf-8")
        self.o.write_text(f"상품코드,옵션1,옵션2,옵션3,옵션재고\n{sku},{option},2\n", encoding="utf-8")
        return analyze(self.p, self.o)

    def test_invisible_skus_are_missing_in_both_files(self):
        for sku in ("\u200b", "\u200c \ufeff", " \u2060\u200d "):
            with self.subTest(sku=sku):
                result = self.run_case(sku=sku)
                self.assertEqual([v["check"] for v in result["findings"] if v["severity"] == "critical"],
                                 ["SKU-01", "SKU-01"])

    def test_invisible_name_and_first_option(self):
        result = self.run_case(name=" \u200b", option="\u200b,M,기본")
        problems = [(f["check"], f["column"], f["severity"]) for f in result["findings"]]
        self.assertIn(("NAME-01", "상품명", "critical"), problems)
        self.assertIn(("OPT-04", "옵션1", "warning"), problems)

    def test_visible_codes_are_not_silently_rewritten(self):
        self.run_case(sku="A\u200bB")
        self.o.write_text("상품코드,옵션1\nAB,검정\n", encoding="utf-8")
        problems = {f["check"] for f in analyze(self.p, self.o)["findings"]}
        self.assertIn("OPT-01", problems)
        self.assertNotIn("SKU-01", problems)

    def test_exponent_like_codes_retain_their_original_value(self):
        for sku in ("1.23457E13", "1E+14", "1.2e-08"):
            result = self.run_case(sku=sku)
            issues = [(f["check"], f["sku"]) for f in result["findings"]]
            self.assertEqual(issues, [("SKU-04", sku), ("SKU-04", sku)])
            self.assertEqual(result["summary"]["warning"], 2)

    def test_simple_model_numbers_do_not_trigger_exponent_warning(self):
        for sku in ("1E3", "00123", "AB1E10", "12345678901234567890"):
            with self.subTest(sku=sku):
                self.assertEqual(self.run_case(sku=sku)["status"], "통과")

    def test_option_gap_with_or_without_middle_header(self):
        self.run_case()
        for header, rows in (("옵션1,옵션2,옵션3", "A,검정,,XL\nA,흰색,긴팔,M\n"),
                             ("옵션1,옵션3", "A,검정,XL\n")):
            self.o.write_text("상품코드," + header + "\n" + rows, encoding="utf-8")
            gaps = [(f["column"], f["row"]) for f in analyze(self.p, self.o)["findings"]
                    if f["check"] == "OPT-04" and f["severity"] == "warning"]
            self.assertEqual(gaps, [("옵션2", 2)])

    def test_empty_optional_trailing_steps_are_allowed(self):
        self.assertEqual(self.run_case(option="검정,,")["status"], "통과")

    def test_stock_report_exposes_numbers_and_escapes_text(self):
        self.run_case(sku="<S>")
        self.o.write_text("상품코드,옵션1,옵션재고\n<S>,검정,1\n", encoding="utf-8")
        result = analyze(self.p, self.o, check_stock=True)
        self.assertEqual(result["stock_check"]["differences"], [
            {"sku": "<S>", "product_row": 2, "product_stock": "2", "option_stock_sum": "1"}
        ])
        html = render_html(result)
        self.assertIn("불일치 1개", html)
        self.assertNotIn("<S>", html)
        self.assertIn("&lt;S&gt;", html)

    def test_do_not_count_unreliable_stock(self):
        for sku, option in (("A", "검정,,XL"), ("1.23E10", "빨강,M,기본")):
            self.run_case(sku=sku, option=option)
            result = analyze(self.p, self.o, check_stock=True)
            self.assertEqual(result["stock_check"]["skipped"], 1)
            self.assertEqual(result["stock_check"]["compared"], 0)
            self.assertFalse(result["stock_check"]["differences"])
