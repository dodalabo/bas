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
- Products require `sku,name,price`. Optional columns include `discount_price,stock,category`. Options require `sku,option1` and may include `option2,option3,price_add,stock`. Korean headers and common aliases are recognized.
- Use `--map products.price=unit_price` or adapt [shop.json](samples/shop.json). Explicit mappings take priority and must match the header. The first row is the header. A multiline record is identified by its last physical line.
- Run either file independently or pass both to check references. Fix structural errors before relying on cross-file checks. `files[].incomplete` flags partial checks. `skipped_rows` counts records skipped for mismatched column counts.
- `--no-html --json reports/check.json --fail-on warning` is useful for automation. Code 1 indicates findings at or above the chosen threshold. Code 2 indicates invalid arguments, configuration or I/O errors. `--fail-on never` suppresses code 1 only. `--max-rows` controls a warning, not a truncation limit.
- To install the CLI from a checkout, run `python -m pip install .` in a virtual environment with Python 3.9+ and use `sku-checker --help`. The module also exposes `analyze(products_path, options_path)` and `render_html(result)`.

Reports may contain business data. Keep real inputs under `private/` and outputs under `reports/`. Only share synthetic examples. The tool reads files into memory and does not enforce marketplace-specific upload policies.

## Verify

```sh
python -m unittest discover -s tests -v -b
python sku_checker.py --selftest
```
