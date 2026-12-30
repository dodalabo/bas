"""Regression cases for malformed data and safe report output."""
import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import sku_checker as checker


HEADER = "상품코드,상품명,판매가\n"


class ValidationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.p = self.root / "상품.csv"
        self.p.write_text(HEADER + "A,가방,1000\n", encoding="utf-8")
        self.o = self.root / "옵션.csv"
        self.o.write_text("상품코드,옵션1\nA,검정\n", encoding="utf-8")

    def assert_usage_error(self, *args):
        stderr = io.StringIO()
        with redirect_stderr(stderr), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
            checker.main(["--products", str(self.p), "--fail-on", "never", *map(str, args)])
        self.assertEqual(cm.exception.code, 2)
        self.assertTrue(stderr.getvalue())

    def test_short_and_long_records_keep_valid_rows_and_line_numbers(self):
        self.p.write_text(HEADER + 'A,가방,12,900\nB,모자\nC,"두\n줄",0\n', encoding="utf-8")
        result = checker.analyze(self.p, self.o)
        self.assertEqual(result["summary"]["rows"], 4)
        self.assertEqual(result["files"][0]["skipped_rows"], 2)
        self.assertTrue(result["files"][0]["incomplete"])
        critical = {(x["check"], x["row"]) for x in result["findings"] if x["severity"] == "critical"}
        self.assertEqual(critical, {("ROW-03", 2), ("ROW-03", 3), ("NUM-03", 5)})
        self.assertFalse(any(f["check"] in ("OPT-01", "OPT-02") for f in result["findings"]))

    def test_broken_options_do_not_cause_missing_option_alert(self):
        self.o.write_text("상품코드,옵션1\nA,파랑,여분\nB,빨강\n", encoding="utf-8")
        result = checker.analyze(self.p, self.o)
        self.assertEqual([f["check"] for f in result["findings"]], ["ROW-03", "RUN-01"])

    def test_parse_errors_reported_instead_of_tracebacks(self):
        for data in ['"닫히지 않은 헤더', HEADER + 'A,"가방,1000\n', HEADER + "x" * (csv.field_size_limit() + 1)]:
            with self.subTest(length=len(data)):
                self.p.write_text(data, encoding="utf-8")
                result = checker.analyze(self.p, None)
                self.assertTrue(result["files"][0]["incomplete"])
                self.assertEqual(result["findings"][0]["check"], "ROW-03")
                self.assertEqual(result["summary"]["critical"], 1)

    def test_broken_encoding_with_and_without_bom(self):
        for data in (b"\xef\xbb\xbf\xff", b"\xff\xff"):
            self.p.write_bytes(data)
            result = checker.analyze(self.p, None)
            self.assertEqual(result["findings"][0]["check"], "ENC-01")
            self.assertEqual(result["summary"]["critical"], 1)

    def test_quoted_header_delimiter(self):
        self.p.write_text('상품코드;상품명;판매가;"가,나,다,라,마"\nA;가방;1000;값\n', encoding="utf-8")
        self.assertEqual(checker.analyze(self.p, self.o)["status"], "통과")

    def test_duplicate_optional_header_blocks_upload(self):
        self.p.write_text("상품코드,상품명,판매가,재고,재고\nA,가방,1000,-1,1\n", encoding="utf-8")
        result = checker.analyze(self.p, None)
        self.assertEqual(result["findings"][0]["check"], "HDR-02")
        self.assertEqual(result["summary"]["critical"], 1)

    def test_explicit_column_does_not_fall_back_to_alias(self):
        self.p.write_text("SKU,상품명,판매가\nA,가방,1000\n", encoding="utf-8")
        for mapping in ({"sku": "품목키"}, {"stock": "수량"}):
            result = checker.analyze(self.p, None, {"products": mapping})
            self.assertEqual(result["findings"][0]["check"], "HDR-01")
            self.assertEqual(result["summary"]["critical"], 1)

    def test_same_column_for_two_fields(self):
        result = checker.analyze(self.p, None, {"products": {"stock": "판매가"}})
        self.assertEqual(result["findings"][0]["check"], "HDR-02")
        self.assertEqual(result["summary"]["critical"], 1)

    def test_large_decimal_display_does_not_round_or_crash(self):
        number = "-" + "9" * 42
        self.p.write_text(HEADER + "A,가방," + number + ".000\n", encoding="utf-8")
        result = checker.analyze(self.p, None)
        self.assertIn(number, result["findings"][0]["message"])

    def test_fractional_discount_warns_and_respects_fail_on(self):
        self.p.write_text("상품코드,상품명,판매가,할인가\nA,가방,1000,999.5\n", encoding="utf-8")
        result = checker.analyze(self.p, self.o)
        self.assertEqual([(f["check"], f["severity"], f["row"], f["column"], f["sku"])
                          for f in result["findings"]], [("NUM-01", "warning", 2, "할인가", "A")])
        args = ["--products", str(self.p), "--options", str(self.o), "--no-html"]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(checker.main(args), 0)
            self.assertEqual(checker.main(args + ["--fail-on", "warning"]), 1)
            self.assertEqual(checker.main(args + ["--fail-on", "never"]), 0)

    def test_integer_and_empty_discounts_pass(self):
        self.p.write_text("상품코드,상품명,판매가,할인가\nA,가방,1000,999.00\n"
                          "B,모자,1200,900\nC,신발,3000,\n", encoding="utf-8")
        self.assertEqual(checker.analyze(self.p, None)["status"], "통과")

    def test_fractional_discount_preserves_exact_price_comparison(self):
        self.p.write_text("상품코드,상품명,판매가,할인판매가\nA,가방,1000,1000.01\n", encoding="utf-8")
        issues = checker.analyze(self.p, self.o)["findings"]
        self.assertEqual({(f["check"], f["severity"], f["column"]) for f in issues
                          if f["severity"] != "info"},
                         {("NUM-01", "warning", "할인판매가"), ("NUM-02", "critical", "할인판매가")})

    def test_first_option_and_fractional_stock(self):
        self.o.write_text("상품코드,옵션1,옵션2,옵션재고\nA,,대,0.5\n", encoding="utf-8")
        issues = checker.analyze(self.p, self.o)["findings"]
        self.assertEqual({f["check"] for f in issues if f["severity"] == "warning"}, {"OPT-04", "NUM-01"})

    def test_invalid_config_and_maps(self):
        config = self.root / "c.json"
        for data in ([], {"columns": None}, {"products": 1}, {"products": {"prcie": "판매가"}},
                     {"columns": {"products": {"price": None}}}, {"max_rows": True}, {"max_rows": -1}):
            with self.subTest(config=data):
                config.write_text(json.dumps(data), encoding="utf-8")
                self.assert_usage_error("--config", config, "--no-html")
        self.assert_usage_error("--map", "products.typo=상품명", "--no-html")
        self.assert_usage_error("--map", "options.stock=", "--no-html")
        self.assert_usage_error("--max-rows", 0, "--no-html")

    def test_prevent_input_and_output_collisions_before_writing(self):
        before = self.p.read_bytes()
        html = self.root / "first.html"
        config = self.root / "shop.json"
        config.write_text("{}", encoding="utf-8")
        self.assert_usage_error("--out", self.p)
        self.assert_usage_error("--out", html, "--json", self.p)
        self.assert_usage_error("--out", html, "--json", html)
        self.assert_usage_error("--config", config, "--out", config)
        self.assert_usage_error("--out", self.root)
        self.assertEqual(self.p.read_bytes(), before)
        self.assertEqual(config.read_bytes(), b"{}")
        self.assertFalse(html.exists())

    def test_hard_link_to_input(self):
        link = self.root / "hardlink.html"
        try:
            os.link(self.p, link)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assert_usage_error("--out", link)

    def test_failed_write_preserves_previous_report(self):
        report = self.root / "old.html"
        report.write_bytes(b"old")
        with patch.object(Path, "replace", side_effect=PermissionError("busy")):
            self.assert_usage_error("--out", report)
        self.assertEqual(report.read_bytes(), b"old")
        self.assertFalse(list(self.root.glob(".sku-*")))

    def test_json_only_and_missing_input(self):
        report = self.root / "result.json"
        with redirect_stdout(io.StringIO()):
            code = checker.main(["--products", str(self.p), "--no-html", "--json", str(report)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["summary"]["critical"], 0)
        self.assert_usage_error("--options", self.root / "missing.csv", "--no-html")
