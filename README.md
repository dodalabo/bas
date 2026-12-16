# SKU Checker

쇼핑몰에 상품과 옵션을 올리기 전에 CSV를 검사하는 **한국어 오픈소스 도구**입니다. 중복된 상품코드, 판매가보다 높은 할인가, 상품과 연결되지 않는 옵션을 찾아 파일명·행 번호·수정 방법을 보여 줍니다.

[English](README.en.md) · [검사 규칙과 열 매핑](docs/reference.md) · [변경 이력](CHANGELOG.md) · [기여 방법](CONTRIBUTING.md) · [MIT License](LICENSE)

- Python 3.8 이상에서 스크립트 하나로 실행합니다. 실행에 필요한 외부 패키지가 없습니다.
- CSV는 내 컴퓨터에서 읽습니다. 검수 중 데이터를 전송하거나 쇼핑몰에 접속하지 않습니다.
- HTML에서 SKU를 검색하고 등급별로 좁혀 볼 수 있습니다. 자동화에는 JSON과 종료 코드를 사용하세요.

![상품 28행과 옵션 38행을 검사한 예시. 검색창 아래에 중복 SKU와 할인가 오류의 위치, 권장 조치가 표시됩니다.](samples/preview.png)

## 처음 실행하기

[소스 ZIP](https://github.com/dodalabo/bas/archive/refs/heads/main.zip)을 풀고 `sku_checker.py`가 있는 폴더에서 터미널을 엽니다. Git을 쓴다면 다음 명령으로 시작하세요.

```sh
git clone https://github.com/dodalabo/bas.git
cd bas
```

아래 명령의 `python`은 설치 환경에 따라 Windows에서 `py`, macOS·Linux에서 `python3`로 바꿔도 됩니다.

### 1. 정상 예제로 시작하기

```sh
python sku_checker.py --products samples/clean/products.csv --options samples/clean/options.csv
```

상품 2행과 옵션 3행이 모두 통과합니다. 새로 만들어진 `report.html`을 브라우저에서 열어 보세요.

### 2. 오류가 있는 예제에서 수정할 행 찾기

```sh
python sku_checker.py --products samples/products_sample.csv --options samples/options_sample.csv --out reports/check.html --json reports/check.json
```

이 예제에는 오류를 넣어 두었습니다. **66행에서 심각 13건, 경고 12건, 참고 3건**이 나오고 종료 코드는 `1`입니다. `reports/check.html`에서 `MS-001`을 검색하면 상품코드 중복과 옵션 조합 중복을 함께 확인할 수 있습니다. 인쇄할 때는 전체 결과가 표시됩니다.

[샘플 HTML](samples/report_sample.html) · [샘플 JSON](samples/report_sample.json) · [상품 원본](samples/products_sample.csv) · [옵션 원본](samples/options_sample.csv)

### 3. 내 파일 검사하기

`private` 폴더를 만들고 CSV를 넣으세요. 원본과 별도로 `reports` 폴더에 결과를 저장합니다. 두 폴더는 이 저장소의 Git 추적에서 기본 제외됩니다.

```sh
python sku_checker.py --products private/products.csv --options private/options.csv --out reports/check.html
```

| 파일 | 필수 열 | 선택 열 |
| --- | --- | --- |
| 상품 | 상품코드, 상품명, 판매가 | 할인가, 재고수량, 카테고리 |
| 옵션 | 상품코드, 옵션1 | 옵션2, 옵션3, 옵션가, 옵션재고 |

상품과 옵션 중 하나만 넣어도 됩니다. 두 파일이 모두 유효해야 상품과 옵션을 서로 대조합니다. UTF-8, UTF-8 BOM, CP949를 읽고 쉼표·탭·세미콜론을 자동 판별합니다. 쉼표로 구분하는 CSV에서 `12,900`은 `"12,900"` 또는 `12900`으로 적으세요.

**열 이름이 다른 경우** `--map products.price=공급판매가`처럼 지정하거나 [설정 예제](samples/shop.json)를 복사해 `--config private/shop.json`으로 불러오세요. [전체 열 이름과 검사 규칙](docs/reference.md)을 참고하세요.

## 상품 재고와 옵션 재고가 맞는지 확인하기

상품 재고를 옵션별 재고의 합계로 관리할 때만 `--check-stock`을 켜세요. 안전 재고를 따로 두거나 여러 옵션이 재고를 공유한다면 기본 검사만 사용하세요.

```sh
python sku_checker.py --products samples/clean/products.csv --options samples/stock/options.csv --check-stock --out reports/stock.html --json reports/stock.json
```

위 예제에서 `BAG-01`의 상품 재고는 12개이고 옵션 재고는 검정 4개, 아이보리 3개입니다. 합계가 7개여서 **상품 파일 2행에 `STK-01` 경고**가 표시됩니다. `CAP-02`는 양쪽 모두 4개여서 경고가 없습니다.

- 재고가 비어 있거나 음수·소수이면 그 상품은 대조에서 제외하고 `STK-02`로 이유를 표시합니다. 0은 실제 재고로 계산합니다.
- 옵션 조합 중복이나 상품코드 중복으로 이중 집계될 수 있는 상품도 제외합니다. [대조 기준과 JSON 필드](docs/reference.md#재고-대조)를 확인하세요.
- 경고에도 종료 코드 1을 받으려면 `--fail-on warning`을 추가하세요. Python에서는 `analyze(products_path, options_path, check_stock=True)`로 실행합니다.

## 자동화와 설치

```sh
python sku_checker.py --products samples/clean/products.csv --options samples/clean/options.csv --no-html --json reports/check.json --fail-on warning
```

| 종료 코드 | 의미 |
| --- | --- |
| `0` | 설정한 실패 기준 미만. `--fail-on never`를 썼으면 판정은 JSON에서 확인 |
| `1` | 기본값 `critical`은 심각 항목이 있을 때, `warning`은 경고 이상일 때 반환 |
| `2` | 명령 인자, 경로, 설정 또는 읽기·쓰기 오류. 기존 리포트를 이번 결과로 사용하지 마세요 |

`--max-rows 200`은 경고 기준입니다. 초과하더라도 행을 잘라내지 않습니다. `--show-info`는 참고 항목도 콘솔에 표시합니다. `--help`로 전체 옵션을 볼 수 있습니다.

선택 사항으로 가상환경에서 다음 명령을 실행하면 `sku-checker` 명령이 설치됩니다. 소스 빌드에는 Python 3.9 이상과 빌드 도구 다운로드가 필요할 수 있습니다.

```sh
python -m pip install .
sku-checker --version
sku-checker --selftest
```

Python 코드에서는 파일을 쓰지 않고 결과를 받을 수 있습니다.

```python
from sku_checker import analyze

result = analyze("samples/clean/products.csv", "samples/clean/options.csv")
print(result["status"], result["summary"])
for issue in result["findings"]:
    print(issue["file"], issue["row"], issue["check"], issue["hint"])
```

## 검사 범위와 데이터 보호

- 옵션은 3단계까지 검사합니다. 특정 쇼핑몰의 카테고리·배송비·이미지 정책이나 실제 업로드 성공 여부는 확인하지 않습니다.
- 열 수가 어긋난 행은 `ROW-03`으로 기록하고 건너뜁니다. 따옴표 오류 등으로 읽기가 중단되면 남은 행은 검사하지 못합니다. 구조를 수정한 뒤 다시 실행하세요.
- 결과 파일은 같은 출력 경로로 재실행하면 교체됩니다. 리포트와 콘솔에는 SKU·상품명·파일명 등 원본 일부가 포함될 수 있습니다. 실제 자료는 공개 이슈에 올리지 마세요.
- 전체 파일을 메모리에 올리므로 매우 큰 파일을 처리할 때는 메모리 사용량에 주의하세요.

오류를 발견하셨다면 [기여 가이드](CONTRIBUTING.md)와 [보안 안내](SECURITY.md)를 확인해 주세요.
