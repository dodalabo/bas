# SKU Checker

[한국어](README.md) · [MIT license](LICENSE) · [Contributing](CONTRIBUTING.md)

An offline Python validator for product and option CSV files used by Korean online shops. It reports duplicate SKUs, invalid prices or quantities, missing product references, duplicate option combinations and malformed rows. Diagnostic messages and the searchable HTML report are in Korean. JSON includes stable rule IDs and English severity keys.

## Run from source

Python 3.8+ with the standard library is enough. On some systems, use `py` or `python3`.

```sh
git clone https://github.com/dodalabo/bas.git
cd bas
python sku_checker.py --products samples/clean/products.csv --options samples/clean/options.csv
```

Open `report.html` locally. The clean example has five rows and exits with code 0. To try a deliberately invalid dataset, run the following command.

```sh
python sku_checker.py --products samples/products_sample.csv --options samples/options_sample.csv --out reports/check.html --json reports/check.json
```

Expect 13 critical findings, 12 warnings and 3 informational findings across 66 rows. The default exit code for this example is 1. [See the JSON output](samples/report_sample.json).

## Input and automation

- Use UTF-8 with or without a BOM, or CP949. The header determines the delimiter (comma, tab or semicolon).
- In prices and stock quantities, use commas only for thousands and a period for decimals. In comma-delimited CSV, quote grouped values such as `"12,900"`. Malformed grouping such as `"12,90"` raises a critical `NUM-01` finding and is excluded from numeric comparisons.
- Products require `sku,name,price`. Optional columns include `discount_price,stock,category`. Options require `sku,option1` and may include `option2,option3,price_add,stock`. Korean headers and common aliases are recognized.
- Use `--map products.price=unit_price` or adapt [shop.json](samples/shop.json). Explicit mappings take priority and must match the header. The first row is the header. A multiline record is identified by its last physical line.
- Run either file independently or pass both to check references. Fix structural errors before relying on cross-file checks. `files[].incomplete` flags partial checks. `skipped_rows` counts records skipped for mismatched column counts.
- `--no-html --json reports/check.json --fail-on warning` is useful for automation. Code 1 indicates findings at or above the chosen threshold. Code 2 indicates invalid arguments, configuration or I/O errors. `--fail-on never` suppresses code 1 only. `--max-rows` controls a warning, not a truncation limit.
- To install the CLI from a checkout, run `python -m pip install .` in a virtual environment with Python 3.9+ and use `sku-checker --help`. The module also exposes `analyze(products_path, options_path)` and `render_html(result)`.

Reports may contain business data. Keep real inputs under `private/` and outputs under `reports/`. Only share synthetic examples. The tool reads files into memory and does not enforce marketplace-specific upload policies.

## Optional stock reconciliation

Use `--check-stock` only if product inventory equals the sum of all option quantities for that SKU. Leave it off for shared inventory pools or separate safety stock.

```sh
python sku_checker.py --products samples/clean/products.csv --options samples/stock/options.csv --check-stock --out reports/stock.html --json reports/stock.json
```

Two SKUs are compared. `BAG-01` has 12 units on the product row, but its options add up to 7. `STK-01` marks the mismatch. `STK-02` explains why a comparison was skipped, for example because of an ambiguous option combination or missing quantity. Zero is a valid quantity. Both rules are warnings. Add `--fail-on warning` for a nonzero status on warnings.

With `check_stock=True` in Python, the result includes `stock_check`. Its `differences` array preserves the product row, SKU and both counts as exact decimal strings. The `compared` counter includes mismatches. `skipped` counts shared SKUs excluded individually. `available=false` indicates that the overall comparison could not run.

A separate default warning, `SKU-04`, flags possible spreadsheet conversion such as `1.23E+12` without rewriting the identifier. Short model names like `1E3` remain unchanged.

## Verify

```sh
python -m unittest discover -s tests -v -b
python sku_checker.py --selftest
```
