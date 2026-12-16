# SKU Checker 기여 가이드

오탐이나 검수 누락을 보여 주는 짧은 CSV 예제, 문서 수정, 새 규칙 제안을 환영합니다. 한국어와 영어 모두 가능합니다.

## 오류 보고

[이슈 목록](https://github.com/dodalabo/bas/issues)에서 같은 문제가 있는지 확인한 뒤 가상의 데이터로 재현해 주세요. 예를 들어 아래 CSV는 가격에 들어간 쉼표 때문에 헤더보다 열이 하나 많습니다.

```csv
상품코드,상품명,판매가
A-1,면 가방,12,900
```

위 예제에서 기대하는 결과는 2행의 `ROW-03`입니다. 값이 `"12,900"`이면 열 수 오류가 없어야 합니다. OS, Python 버전, 실행한 명령, 기대한 결과와 실제 결과를 적으면 확인하기 쉽습니다. 보안상 민감한 문제는 [보안 안내](SECURITY.md)를 먼저 읽어 주세요.

## 코드 수정

1. 별도 브랜치에서 시작하세요. 기본 실행 경로는 Python 3.8 이상과 표준 라이브러리로 유지합니다.
2. 고치려는 사례와 정상 대조 사례를 `tests/`에 추가하세요. 검사 ID는 자동화에서 참조하므로 기존 의미를 바꿀 때는 호환성 영향을 설명해 주세요.
3. 아래 명령을 저장소 루트에서 실행하세요. 정상 예제의 종료 코드는 0입니다.
4. 동작을 바꿨다면 [검사 규칙](docs/reference.md)과 변경 이력에 기록하고 PR에 재현 방법과 검증 결과를 남겨 주세요.

```sh
python -m unittest discover -s tests -v -b
python sku_checker.py --selftest
python sku_checker.py --products samples/clean/products.csv --options samples/clean/options.csv --config samples/shop.json --fail-on warning --no-html
```

## 리포트 변경

아래 명령으로 임시 결과를 만든 다음 기존 샘플과 비교합니다. 오류 예제는 기본 설정에서 1로 끝납니다. `--fail-on never`는 검수 결과를 그대로 두고 종료 코드만 조정합니다.

```sh
python sku_checker.py --products samples/products_sample.csv --options samples/options_sample.csv --out reports/sample.html --json reports/sample.json --fail-on never
```

- 생성 시각만 바뀌었다면 샘플을 교체할 필요가 없습니다.
- HTML에 CSV 값이 들어갈 때는 항상 텍스트로 처리하세요. 검색·초기화·인쇄와 스크립트 비활성화 상태를 확인하세요.
- 새 예제에는 직접 만든 가상 데이터만 넣어 주세요.

## English

Issues and pull requests are welcome in Korean or English. Include a minimal synthetic CSV, expected and observed results, platform, Python version and CLI command. Run the three checks above before submitting. Keep runtime dependencies in the standard library. Document changes to rule IDs, exit codes or JSON fields. Never post private data or credentials.
