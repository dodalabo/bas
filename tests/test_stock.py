"""상품 재고와 옵션별 재고 합계의 선택적 대조 검사."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import sku_checker as checker


PRODUCTS = "상품코드,상품명,판매가,재고수량\n"
OPTIONS = "상품코드,옵션1,옵션재고\n"


class StockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.p = Path(temp.name) / "products.csv"
        self.o = Path(temp.name) / "options.csv"
        self.write_files(PRODUCTS + "A,가방,1000,5\n", OPTIONS + "A,블랙,2\nA,레드,1\n")

    def write_files(self, products, options):
        self.p.write_text(products, encoding="utf-8")
        self.o.write_text(options, encoding="utf-8")

    def stock_findings(self, result):
        return [f for f in result["findings"] if f["check"].startswith("STK-")]

    def assert_counts(self, result, compared, mismatched, skipped):
        counts = result["stock_check"]
        self.assertEqual((counts["compared"], counts["mismatched"], counts["skipped"]),
                         (compared, mismatched, skipped))

    def test_mismatch_is_opt_in_and_points_to_product_stock(self):
        default = checker.analyze(self.p, self.o)
        self.assertNotIn("stock_check", default)
        self.assertEqual(self.stock_findings(default), [])
        result = checker.analyze(self.p, self.o, check_stock=True)
        self.assert_counts(result, 1, 1, 0)
        issue, = self.stock_findings(result)
        self.assertEqual((issue["check"], issue["severity"]), ("STK-01", "warning"))
        self.assertEqual((issue["file"], issue["row"], issue["sku"], issue["column"]),
                         ("products.csv", 2, "A", "재고수량"))

    def test_multiple_options_and_zero_stock_are_counted(self):
        self.write_files(PRODUCTS + "A,가방,1000,5\nB,모자,2000,0\n",
                         OPTIONS + "A,블랙,2\nB,블랙,0\nA,레드,3\n")
        result = checker.analyze(self.p, self.o, check_stock=True)
        self.assert_counts(result, 2, 0, 0)
        self.assertEqual(result["status"], "통과")

    def test_grouped_quantities_and_large_totals_are_exact(self):
        quantity = 10 ** 30
        self.write_files(PRODUCTS + f'A,가방,1000,{quantity + 1}\nB,모자,2000,"1,500"\n',
                         OPTIONS + f'A,블랙,{quantity}\nA,레드,1\nB,블랙,"1,000"\nB,레드,500\n')
        result = checker.analyze(self.p, self.o, check_stock=True)
        self.assert_counts(result, 2, 0, 0)
        self.assertEqual(self.stock_findings(result), [])

    def test_disjoint_codes_are_not_treated_as_zero_stock(self):
        self.write_files(PRODUCTS + "A,가방,1000,5\n", OPTIONS + "B,블랙,2\n")
        result = checker.analyze(self.p, self.o, check_stock=True)
        self.assertFalse(result["stock_check"]["available"])
        self.assert_counts(result, 0, 0, 0)
        self.assertEqual([f["check"] for f in self.stock_findings(result)], ["STK-02"])
        self.assertIn("OPT-01", [f["check"] for f in result["findings"]])

    def test_mapped_columns_and_normalized_sku(self):
        self.write_files("상품코드,상품명,판매가,총량\nAB-01,가방,1000,3\nCD-02,모자,2000,0\n",
                         "상품코드,옵션1,잔량\n ab-01 ,블랙,2\nAB-01,레드,1\ncd-02,블랙,1\n")
        maps = {"products": {"stock": "총량"}, "options": {"stock": "잔량"}}
        result = checker.analyze(self.p, self.o, maps=maps, check_stock=True)
        self.assert_counts(result, 2, 1, 0)
        issue, = self.stock_findings(result)
        self.assertEqual((issue["check"], issue["sku"], issue["column"]), ("STK-01", "CD-02", "총량"))

    def test_invalid_quantity_skips_entire_sku_but_not_its_neighbor(self):
        for source in ("product", "option"):
            for value in ("", "재고있음", "-1", "1.5", "2원", '"1,00"'):
                with self.subTest(source=source, value=value):
                    product_stock = value if source == "product" else "5"
                    option_stock = value if source == "option" else "2"
                    self.write_files(PRODUCTS + f"A,가방,1000,{product_stock}\nB,모자,2000,4\n",
                                     OPTIONS + f"A,블랙,1\nA,레드,{option_stock}\nB,블랙,4\n")
                    result = checker.analyze(self.p, self.o, check_stock=True)
                    self.assert_counts(result, 1, 0, 1)
                    self.assertEqual([(f["check"], f["severity"]) for f in self.stock_findings(result)],
                                     [("STK-02", "warning")])

    def test_duplicate_product_or_option_combination_is_not_summed(self):
        for product, option, duplicate_id in (("a,두번째,2000,4\n", "", "SKU-02"),
                                              ("", "a, 블랙 ,3\n", "OPT-03")):
            with self.subTest(duplicate=duplicate_id):
                self.write_files(PRODUCTS + "A,가방,1000,8\n" + product,
                                 OPTIONS + "A,블랙,2\n" + option)
                result = checker.analyze(self.p, self.o, check_stock=True)
                self.assertIn(duplicate_id, [f["check"] for f in result["findings"]])
                self.assert_counts(result, 0, 0, 1)
                self.assertEqual([f["check"] for f in self.stock_findings(result)], ["STK-02"])

    def test_missing_stock_column_or_truncated_row_prevents_partial_comparison(self):
        valid_p = PRODUCTS + "A,가방,1000,5\n"
        valid_o = OPTIONS + "A,블랙,2\n"
        for products, options in (("상품코드,상품명,판매가\nA,가방,1000\n", valid_o),
                                  (valid_p, "상품코드,옵션1\nA,블랙\n"),
                                  (valid_p, valid_o + "A,레드\n"),
                                  (valid_p + "B,모자\n", valid_o)):
            with self.subTest(products=products, options=options):
                self.write_files(products, options)
                result = checker.analyze(self.p, self.o, check_stock=True)
                self.assertEqual(result["stock_check"]["compared"], 0)
                self.assertEqual([(f["check"], f["severity"]) for f in self.stock_findings(result)],
                                 [("STK-02", "warning")])

    def test_cli_threshold_and_json(self):
        for threshold, expected in (("critical", 0), ("warning", 1)):
            with self.subTest(threshold=threshold), redirect_stdout(io.StringIO()):
                report = self.p.with_name(threshold + ".json")
                code = checker.main(["--products", str(self.p), "--options", str(self.o),
                                     "--no-html", "--json", str(report), "--check-stock",
                                     "--fail-on", threshold])
                self.assertEqual(code, expected)
                data = json.loads(report.read_text(encoding="utf-8"))
                self.assert_counts(data, 1, 1, 0)
                self.assertEqual([f["check"] for f in data["findings"]], ["STK-01"])
