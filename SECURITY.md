# 보안 및 데이터 보호

## 검수할 때

- 검수 스크립트는 로컬 파일을 읽고 리포트를 만듭니다. 동기화 폴더, 공유 드라이브, CI 로그에 어떤 정보가 남는지 확인하세요.
- 리포트에는 파일명, 상품코드, 상품명, 가격 등 입력값 일부가 포함될 수 있습니다. 검색 필터는 화면 표시만 바꿉니다. 숨긴 행도 파일과 인쇄 결과에 남습니다.
- Git 추적에서 제외된 `private/`와 `reports/`도 접근 권한을 제한하거나 암호화하지 않습니다. 원본은 별도로 백업하세요.

## 문제 제보

저장소의 **Security** 탭에서 **Report a vulnerability**가 보이면 비공개로 제보해 주세요. 메뉴가 없다면 [이슈](https://github.com/dodalabo/bas/issues)에 민감한 내용을 제외하고 비공개 연락 경로만 요청해 주세요. 실제 파일이나 취약점의 재현 세부 사항을 공개 이슈에 올리지 마세요.

비공개 제보에는 사용한 버전, 영향 범위, 가상의 최소 재현 예제, 기대한 동작과 실제 동작을 포함해 주세요.

## Reporting in English

Use **Security → Report a vulnerability** if available. Otherwise, request a private contact channel in an issue without sharing sensitive details. Reports and console output may include input data. Use synthetic examples and omit credentials, customer information and local paths.
