#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sku_checker.py — 쇼핑몰 상품·옵션 CSV 업로드 전 검수기

상품 CSV 1개와 옵션 CSV 1개를 받아, 업로드 전에 걸리는 오류를 찾아
콘솔 요약 + HTML 리포트 + JSON으로 정리합니다.
파이썬 3.8 이상 표준 라이브러리만 사용합니다(외부 패키지 없음).

사용 예:
    python3 sku_checker.py --products products.csv --options options.csv --out report.html
    python3 sku_checker.py --products p.csv --options o.csv --out r.html --json r.json
    python3 sku_checker.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import tempfile
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
from html import escape
from pathlib import Path

TOOL = "sku_checker"
VERSION = "1.2.0"
DEFAULT_MAX_ROWS = 200

SEV_ORDER = {"critical": 0, "warning": 1, "info": 2}
SEV_KO = {"critical": "심각", "warning": "경고", "info": "참고"}
SEV_COLOR = {"critical": "#b42318", "warning": "#b54708", "info": "#175cd3"}
SEV_BG = {"critical": "#fef3f2", "warning": "#fffaeb", "info": "#eff8ff"}

# 검사 항목 정의: (ID, 항목, 기본 심각도, 설명)
CHECKS = [
    ("HDR-01", "필수 컬럼 존재", "critical", "필수 컬럼이 없으면 검수나 업로드 자체가 불가능합니다."),
    ("HDR-02", "헤더 이상", "warning", "헤더 이름 중복, 앞뒤 공백, 빈 헤더를 확인합니다."),
    ("ENC-01", "인코딩", "warning", "BOM, CP949(EUC-KR), 깨진 문자를 확인합니다."),
    ("ROW-01", "빈 파일·행 수", "critical", "데이터 행이 없는 파일을 찾습니다."),
    ("ROW-02", "행 수 기준 초과", "warning", "상품+옵션 합계가 기준 행 수를 넘는지 확인합니다."),
    ("ROW-03", "CSV 구조 오류", "critical", "열 개수가 맞지 않거나 CSV 레코드를 읽지 못한 위치를 찾습니다."),
    ("SKU-01", "SKU 누락", "critical", "SKU(상품코드)가 비어 있는 행을 찾습니다."),
    ("SKU-02", "SKU 중복", "critical", "같은 SKU가 두 번 이상 나오면 한쪽이 덮어써집니다."),
    ("SKU-03", "SKU 형식", "warning", "내부 공백, URL에서 깨지는 특수문자, 과도한 길이를 확인합니다."),
    ("SKU-04", "지수 표기 의심", "warning", "숫자형 지수 표기로 보이는 상품코드를 찾아 원본 대조를 안내합니다."),
    ("TXT-01", "문자 정리", "warning", "앞뒤 공백, 전각 문자, 보이지 않는 문자, 줄바꿈을 확인합니다."),
    ("NAME-01", "상품명 누락·중복", "warning", "상품명이 비었거나 같은 이름이 반복되는지 확인합니다."),
    ("NUM-01", "숫자 형식 오류", "critical", "판매가·할인가·재고가 숫자로 읽히지 않는 행을 찾습니다."),
    ("NUM-02", "할인가 > 판매가", "critical", "할인가가 판매가보다 큰 행을 찾습니다."),
    ("NUM-03", "가격·재고 범위", "critical", "0원 이하 가격, 음수 재고를 찾습니다."),
    ("OPT-01", "고아 옵션", "critical", "상품 CSV에 없는 SKU를 참조하는 옵션 행을 찾습니다."),
    ("OPT-02", "옵션 없는 상품", "warning", "옵션 행이 하나도 없는 상품을 찾습니다."),
    ("OPT-03", "옵션 조합 중복", "critical", "같은 SKU에서 옵션 조합이 겹치는 행을 찾습니다."),
    ("OPT-04", "옵션 값 공백", "warning", "옵션 값이 비어 있는 행을 찾습니다."),
    ("STK-01", "재고 합계 불일치", "warning", "상품 재고와 옵션 재고의 합계를 대조합니다."),
    ("STK-02", "재고 대조 생략", "warning", "재고를 신뢰할 수 없어 비교하지 못한 이유를 알립니다."),
    ("RUN-01", "검사 범위", "info", "상품·옵션 중 지정하지 않은 파일은 검사하지 않습니다."),
]
CHECK_META = {c[0]: {"name": c[1], "severity": c[2], "desc": c[3]} for c in CHECKS}

# 기본 컬럼명과 흔한 별칭. --map 또는 --config 로 바꿀 수 있습니다.
DEFAULT_MAP = {
    "products": {
        "sku": "상품코드",
        "name": "상품명",
        "price": "판매가",
        "discount_price": "할인가",
        "stock": "재고수량",
        "category": "카테고리",
    },
    "options": {
        "sku": "상품코드",
        "option1": "옵션1",
        "option2": "옵션2",
        "option3": "옵션3",
        "price_add": "옵션가",
        "stock": "옵션재고",
    },
}

ALIASES = {
    "products": {
        "sku": ["SKU", "sku", "상품SKU", "상품번호", "품번", "product_code", "product_sku", "code"],
        "name": ["상품 이름", "상품명칭", "product_name", "name", "title", "goods_name"],
        "price": ["판매가격", "정가", "price", "sale_price", "goods_price"],
        "discount_price": ["할인가격", "할인판매가", "discount_price", "discounted_price"],
        "stock": ["재고", "재고수량(개)", "stock", "stock_qty", "quantity", "qty"],
        "category": ["카테고리명", "분류", "category", "category_name"],
    },
    "options": {
        "sku": ["SKU", "sku", "상품SKU", "상품번호", "product_code", "product_sku", "code"],
        "option1": ["옵션명1", "옵션 값1", "옵션값1", "option1", "option_1", "opt1"],
        "option2": ["옵션명2", "옵션 값2", "옵션값2", "option2", "option_2", "opt2"],
        "option3": ["옵션명3", "옵션 값3", "옵션값3", "option3", "option_3", "opt3"],
        "price_add": ["옵션추가금액", "추가금액", "옵션가격", "price_add", "option_price"],
        "stock": ["옵션 재고", "재고", "재고수량", "stock", "stock_qty", "quantity", "qty"],
    },
}

REQUIRED = {
    "products": ["sku", "name", "price"],
    "options": ["sku", "option1"],
}

LABELS = {
    "products": {"sku": "상품코드", "name": "상품명", "price": "판매가", "discount_price": "할인가",
                 "stock": "재고수량", "category": "카테고리"},
    "options": {"sku": "상품코드", "option1": "옵션1", "option2": "옵션2", "option3": "옵션3",
                "price_add": "옵션가", "stock": "옵션재고"},
}

FULLWIDTH_RE = re.compile(r"[\uff01-\uff5e\u3000]")
ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
NUMERIC_RE = re.compile(r"^-?\d+(\.\d+)?$")
GROUPED_NUM_RE = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")
SKU_RISKY_RE = re.compile(r"[#%&/?+=<>\"'\[\]{}|\\^`]")
SKU_SPACE_RE = re.compile(r"\s")
# 명시적인 지수 부호나 소수점이 있을 때만 경고한다. 1E3 같은 모델명은 유지한다.
EXPONENT_SKU = re.compile(r"[+-]?(?:[0-9]+\.[0-9]+[Ee][+-]?|[0-9]+[Ee][+-])[0-9]+")
CURRENCY_CHARS = "원₩$"


@dataclass
class Finding:
    check: str
    severity: str
    file: str
    row: int | None
    column: str | None
    sku: str | None
    message: str
    hint: str = ""

    def to_dict(self) -> dict:
        return OrderedDict([
            ("check", self.check),
            ("check_name", CHECK_META.get(self.check, {}).get("name", "")),
            ("severity", self.severity),
            ("severity_ko", SEV_KO[self.severity]),
            ("file", self.file),
            ("row", self.row),
            ("column", self.column),
            ("sku", self.sku),
            ("message", self.message),
            ("hint", self.hint),
        ])


@dataclass
class CsvFile:
    label: str            # "products" / "options"
    filename: str
    encoding: str = ""
    bom: bool = False
    rows: list = field(default_factory=list)       # [(line_no, dict), ...]
    columns: list = field(default_factory=list)    # 실제 헤더 목록
    mapping: dict = field(default_factory=dict)    # key -> 실제 컬럼명 or None
    ok: bool = False
    incomplete: bool = False  # 일부 행을 읽지 못했으면 파일 간 비교를 생략한다.
    skipped: int = 0


class Report:
    def __init__(self):
        self.findings: list[Finding] = []
        self.files: list[CsvFile] = []

    def add(self, check, severity, file, message, row=None, column=None, sku=None, hint=""):
        self.findings.append(Finding(check, severity, file, row, column, sku, message, hint))

    def count(self, severity):
        return sum(1 for f in self.findings if f.severity == severity)


# --------------------------------------------------------------------------
# 읽기·인코딩·헤더
# --------------------------------------------------------------------------
def decode_bytes(data: bytes):
    """(text, encoding, bom) 반환. 읽을 수 없으면 text는 None. UTF-8 우선, 실패 시 CP949."""
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            return data.decode("utf-8-sig"), "UTF-8 (BOM)", True
        except UnicodeDecodeError:
            return None, "손상된 UTF-8 (BOM)", True
    try:
        return data.decode("utf-8"), "UTF-8", False
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp949"), "CP949(EUC-KR)", False
    except UnicodeDecodeError:
        return None, "알 수 없음(깨진 문자 포함)", False


def detect_delimiter(first_line: str) -> str:
    # 따옴표로 감싼 헤더 안의 쉼표는 구분자가 아니다.
    first_line = re.sub(r'"[^"]*"', "", first_line)
    counts = {",": first_line.count(","), "\t": first_line.count("\t"), ";": first_line.count(";")}
    best = "," if counts[","] >= counts["\t"] else "\t"
    if counts[";"] > max(counts[","], counts["\t"]):
        best = ";"
    return best


def visible_value(raw: str) -> str:
    """공백·제로폭 문자만 있는 값은 비어 있다. 실제 글자 안의 문자는 보존한다."""
    return raw.strip() if ZERO_WIDTH_RE.sub("", raw).strip() else ""


def check_exponent(sku, file, row, column, report):
    if EXPONENT_SKU.fullmatch(sku):
        report.add("SKU-04", "warning", file,
                   "상품코드 '%s'가 지수 표기처럼 보입니다." % sku, row=row, column=column, sku=sku,
                   hint="원본 코드와 대조하세요. 스프레드시트에서 코드 열을 텍스트로 지정한 뒤 원본을 다시 불러오세요.")


def norm_text(value: str) -> str:
    return " ".join(value.split()).casefold()


def cell(row: dict, column) -> str:
    if not column:
        return ""
    value = row.get(column)
    return "" if value is None else str(value)


def text_hygiene(raw: str) -> list:
    issues = []
    if raw != raw.strip():
        issues.append("앞뒤 공백")
    if "\n" in raw or "\r" in raw:
        issues.append("줄바꿈 포함")
    if ZERO_WIDTH_RE.search(raw):
        issues.append("보이지 않는 문자(제로폭)")
    if FULLWIDTH_RE.search(raw):
        issues.append("전각 문자")
    if "\u00a0" in raw:
        issues.append("줄바꿈 없는 공백(NBSP)")
    if "  " in raw.strip():
        issues.append("연속 공백")
    return issues


def parse_number(raw: str):
    """(Decimal 또는 None, [(severity, message, hint), ...]) 반환. 빈 값은 (None, [])."""
    issues = []
    s = raw.strip()
    if s == "":
        return None, issues
    if ZERO_WIDTH_RE.search(s):
        s = ZERO_WIDTH_RE.sub("", s)
        issues.append(("warning", "보이지 않는 문자(제로폭)가 섞여 있습니다.", "문자를 지우고 다시 입력하세요."))
    if "\u00a0" in s:
        s = s.replace("\u00a0", " ").strip()
        issues.append(("warning", "줄바꿈 없는 공백(NBSP)이 섞여 있습니다.", "일반 공백으로 바꾸세요."))
    if FULLWIDTH_RE.search(s):
        s = s.translate({c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}).replace("\u3000", " ")
        issues.append(("warning", "전각 숫자·문자가 섞여 있습니다.", "반각(일반) 문자로 바꾸세요."))
    currency = [ch for ch in s if ch in CURRENCY_CHARS]
    if currency:
        for ch in currency:
            s = s.replace(ch, "")
        s = s.strip()
        issues.append(("warning", "가격에 통화·단위 문자(%s)가 들어 있습니다." % "".join(currency),
                       "숫자만 남기세요(예: 12900)."))
    if "," in s:
        if GROUPED_NUM_RE.match(s):
            s = s.replace(",", "")
            issues.append(("info", "천 단위 쉼표가 들어 있습니다.", "대부분의 업로드 양식은 숫자만 받습니다. 쉼표를 빼세요."))
        else:
            broken = s.replace(",", "")
            if NUMERIC_RE.match(broken):
                s = broken
                issues.append(("warning", "쉼표 위치가 올바르지 않습니다(예: 1,2,3).", "쉼표를 빼고 123처럼 입력하세요."))
            else:
                return None, issues + [("critical", "숫자가 아닌 값입니다: '%s'" % raw.strip(), "숫자만 입력하세요.")]
    if not NUMERIC_RE.match(s):
        return None, issues + [("critical", "숫자가 아닌 값입니다: '%s'" % raw.strip(), "숫자만 입력하세요.")]
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None, issues + [("critical", "숫자로 읽을 수 없습니다: '%s'" % raw.strip(), "숫자만 입력하세요.")]
    return value, issues


def fmt_num(value: Decimal) -> str:
    if value is None:
        return ""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


# --------------------------------------------------------------------------
# 파일 적재 + 헤더 검사
# --------------------------------------------------------------------------
def resolve_mapping(fieldnames: list, label: str, overrides: dict, report: Report, filename: str) -> dict:
    """논리 키 -> 실제 헤더 문자열(원본 그대로) 매핑을 만든다."""
    stripped = [(f or "").strip() for f in fieldnames]
    mapping = {}
    for key, default in DEFAULT_MAP[label].items():
        wanted = overrides.get(key, default).strip()
        candidates = [wanted] if key in overrides else [wanted] + ALIASES[label].get(key, [])
        chosen = None
        for cand in candidates:
            hits = [fieldnames[i] for i, name in enumerate(stripped) if name == cand]
            if len(hits) == 1:
                chosen = hits[0]
                break
        if chosen is not None and chosen != wanted:
            report.add("HDR-02", "info", filename,
                       "컬럼 자동 인식: '%s' → '%s'" % (chosen, LABELS[label].get(key, key)),
                       column=chosen,
                       hint="--map %s.%s=%s 로 고정할 수 있습니다." % (label, key, chosen))
        mapping[key] = chosen
    return mapping


def load_csv(path: str, label: str, overrides: dict, report: Report) -> CsvFile | None:
    display = Path(path).name
    info = CsvFile(label=label, filename=display)
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        report.add("HDR-01", "critical", display, "파일을 열 수 없습니다: %s" % exc,
                   hint="경로와 파일 이름을 확인하세요.")
        return None
    text, encoding, bom = decode_bytes(data)
    info.encoding, info.bom = encoding, bom
    if text is None:
        report.add("ENC-01", "critical", display, "파일을 온전히 해독할 수 없어 검사를 중단했습니다.",
                   hint="원본을 UTF-8로 다시 저장하세요.")
        info.incomplete = True
        return info
    if bom:
        report.add("ENC-01", "info", display, "UTF-8 BOM이 포함되어 있습니다.",
                   hint="대부분의 쇼핑몰 양식은 BOM 없는 UTF-8을 권장합니다. 엑셀에서 'CSV UTF-8(쉼표로 분리)'로 저장하면 BOM이 붙습니다.")
    if encoding.startswith("CP949"):
        report.add("ENC-01", "warning", display, "UTF-8이 아니라 CP949(EUC-KR)로 저장되어 있습니다.",
                   hint="한글 상품명이 깨질 수 있습니다. UTF-8로 다시 저장하세요.")
    if "\u00c3" in text and ("\u00e2\u0080" in text or "\u00ec" in text):
        report.add("ENC-01", "warning", display, "UTF-8 파일을 다른 인코딩으로 잘못 읽은 흔적(깨진 문자)이 있습니다.",
                   hint="엑셀에서 열 때 'UTF-8'을 지정하거나 UTF-8로 다시 저장하세요.")
    crlf = text.count("\r\n")
    lone_lf = text.count("\n") - crlf
    if crlf and lone_lf:
        report.add("ENC-01", "info", display, "줄바꿈 문자가 섞여 있습니다(CRLF %d, LF %d)." % (crlf, lone_lf),
                   hint="한 가지 줄바꿈으로 통일하면 diff·재업로드가 안전합니다.")

    stream = io.StringIO(text, newline="")
    delimiter = detect_delimiter(stream.readline())
    stream.seek(0)
    reader = csv.reader(stream, delimiter=delimiter, strict=True)
    try:
        raw_fields = next(reader, [])
    except csv.Error as exc:
        report.add("ROW-03", "critical", display, "헤더를 읽지 못했습니다 (%s)." % exc, row=1,
                   hint="구분자, 따옴표, 셀 길이를 확인하세요.")
        info.incomplete = True
        return info
    if not raw_fields or all(not (f or "").strip() for f in raw_fields):
        report.add("ROW-01", "critical", display, "헤더(첫 줄)가 없습니다.",
                   hint="첫 줄에 컬럼명이 있어야 합니다.")
        return info

    fields = [(f or "") for f in raw_fields]
    usable = [f.strip() for f in fields]
    info.columns = usable

    dup_headers = [h for h, n in Counter(usable).items() if n > 1 and h]
    if dup_headers:
        report.add("HDR-02", "critical", display, "헤더 이름이 중복됩니다: %s" % ", ".join(dup_headers),
                   hint="각 열에 고유한 이름을 지정하고 다시 검사하세요.")
    blank_headers = sum(1 for h in usable if h == "")
    if blank_headers:
        report.add("HDR-02", "warning", display, "이름 없는 헤더가 %d개 있습니다." % blank_headers,
                   hint="빈 컬럼은 지우고 저장하세요.")
    spaced = [f for f in fields if f != f.strip() and f.strip()]
    if spaced:
        report.add("HDR-02", "warning", display, "헤더에 앞뒤 공백이 있습니다: %s" % ", ".join(repr(f) for f in spaced),
                   hint="헤더 이름의 공백을 지우세요.")
    try:
        for values in reader:
            if not any(v.strip() for v in values):
                continue
            if len(values) != len(fields):
                report.add("ROW-03", "critical", display,
                           "헤더는 %d열이지만 이 행은 %d열입니다." % (len(fields), len(values)),
                           row=reader.line_num,
                           hint='쉼표가 들어간 값은 "12,900"처럼 큰따옴표로 감싸고 빈 열의 구분자도 남겨 두세요.')
                info.incomplete = True
                info.skipped += 1
                continue
            info.rows.append((reader.line_num, dict(zip(fields, values))))
    except csv.Error as exc:
        report.add("ROW-03", "critical", display, "여기서 CSV 읽기를 중단했습니다 (%s)." % exc,
                   row=reader.line_num, hint="따옴표와 셀 길이를 확인한 뒤 파일 전체를 다시 검사하세요.")
        info.incomplete = True

    info.mapping = resolve_mapping(fields, label, overrides, report, display)

    missing = [overrides.get(k, LABELS[label][k]) for k in info.mapping
               if (k in REQUIRED[label] or k in overrides) and not info.mapping[k]]
    if missing:
        report.add("HDR-01", "critical", display, "필수 또는 직접 지정한 컬럼을 찾을 수 없습니다: %s" % ", ".join(missing),
                   hint="헤더 이름과 --map 또는 --config 설정을 확인하세요.")
    mapped = [v for v in info.mapping.values() if v]
    overlap = len(mapped) != len(set(mapped))
    if overlap:
        report.add("HDR-02", "critical", display, "한 열이 여러 검수 항목에 지정되어 있습니다.",
                   hint="각 항목이 서로 다른 열을 가리키도록 매핑을 수정하세요.")
    if not info.rows and not info.incomplete:
        report.add("ROW-01", "critical", display, "데이터 행이 없습니다.",
                   hint="헤더 아래에 상품·옵션 행이 있어야 합니다.")
    info.ok = not (missing or overlap or dup_headers) and bool(info.rows)
    return info


# --------------------------------------------------------------------------
# 상품 검사
# --------------------------------------------------------------------------
def check_products(prod: CsvFile, report: Report, sku_index: dict):
    m = prod.mapping
    f = prod.filename
    seen_sku = {}
    seen_name = {}
    seen_name_collisions = set()

    for line_no, row in prod.rows:
        raw_sku = cell(row, m.get("sku"))
        sku = visible_value(raw_sku)
        if m.get("sku") and not sku:
            report.add("SKU-01", "critical", f, "상품코드(SKU)가 비어 있습니다.", row=line_no,
                       column=m.get("sku"), hint="모든 상품에 고유 SKU를 넣어야 합니다.")
        elif m.get("sku"):
            for issue in text_hygiene(raw_sku):
                report.add("TXT-01", "warning", f, "상품코드 정리 필요 — %s: %r" % (issue, raw_sku),
                           row=line_no, column=m.get("sku"), sku=sku,
                           hint="TRIM·정규화 후 저장하세요.")
            if sku:
                check_exponent(sku, f, line_no, m["sku"], report)
                fmt_issues = []
                if SKU_SPACE_RE.search(sku):
                    fmt_issues.append("내부 공백")
                if SKU_RISKY_RE.search(sku) and not EXPONENT_SKU.fullmatch(sku):
                    fmt_issues.append("URL에서 깨질 수 있는 특수문자(%s)" % "".join(sorted(set(SKU_RISKY_RE.findall(sku)))))
                if len(sku) > 40:
                    fmt_issues.append("40자 초과(%d자)" % len(sku))
                if fmt_issues:
                    report.add("SKU-03", "warning", f, "상품코드 형식 확인: %s — '%s'" % (", ".join(fmt_issues), sku),
                               row=line_no, column=m.get("sku"), sku=sku,
                               hint="영문·숫자·하이픈(-)·언더바(_) 조합을 권장합니다.")

        raw_name = cell(row, m.get("name"))
        if m.get("name"):
            if not visible_value(raw_name):
                report.add("NAME-01", "critical", f, "상품명이 비어 있습니다.", row=line_no,
                           column=m.get("name"), sku=sku, hint="업로드 시 상품명은 필수입니다.")
            else:
                for issue in text_hygiene(raw_name):
                    report.add("TXT-01", "warning", f, "상품명 정리 필요 — %s." % issue, row=line_no,
                               column=m.get("name"), sku=sku, hint="앞뒤 공백과 전각 문자를 정리하세요.")

        check_price_fields(prod, row, line_no, sku, report, f, m)

        if sku:
            key = norm_text(raw_sku)
            if key in seen_sku:
                first_line, first_raw = seen_sku[key]
                note = "" if first_raw.strip() == sku else " (대소문자·공백만 다른 중복)"
                report.add("SKU-02", "critical", f,
                           "상품코드 중복: '%s' — %d행과 같습니다%s." % (sku, first_line, note),
                           row=line_no, column=m.get("sku"), sku=sku,
                           hint="중복 SKU는 업로드 시 한 상품이 덮어써지거나 거부됩니다.")
            else:
                seen_sku[key] = (line_no, raw_sku)
                sku_index[key] = (line_no, sku)

        if visible_value(raw_name):
            nkey = norm_text(raw_name)
            if nkey in seen_name:
                first_line = seen_name[nkey]
                if (nkey, first_line) not in seen_name_collisions:
                    seen_name_collisions.add((nkey, first_line))
                    report.add("NAME-01", "warning", f,
                               "상품명 중복: '%s' — %d행과 같습니다." % (raw_name.strip(), first_line),
                               row=line_no, column=m.get("name"), sku=sku,
                               hint="옵션만 다른 상품이라면 상품명에 구분을 넣거나 옵션으로 합치세요.")
            else:
                seen_name[nkey] = line_no


def check_price_fields(prod, row, line_no, sku, report, f, m):
    price = None
    if m.get("price"):
        raw_price = cell(row, m.get("price"))
        if raw_price.strip() == "":
            report.add("NUM-01", "critical", f, "판매가가 비어 있습니다.", row=line_no,
                       column=m.get("price"), sku=sku, hint="판매가는 필수 값입니다.")
        else:
            price, issues = parse_number(raw_price)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "판매가: %s" % msg, row=line_no,
                           column=m.get("price"), sku=sku, hint=hint)
            if price is not None:
                if price <= 0:
                    report.add("NUM-03", "critical", f, "판매가가 %s원입니다." % fmt_num(price), row=line_no,
                               column=m.get("price"), sku=sku,
                               hint="0원·음수 판매가는 업로드 오류나 무료 상품 오인을 만듭니다.")
                elif price != price.to_integral_value():
                    report.add("NUM-01", "warning", f, "판매가에 소수점이 있습니다: %s" % fmt_num(price),
                               row=line_no, column=m.get("price"), sku=sku,
                               hint="원화는 정수로 입력하세요.")

    if m.get("discount_price"):
        raw_disc = cell(row, m.get("discount_price"))
        if raw_disc.strip() != "":
            disc, issues = parse_number(raw_disc)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "할인가: %s" % msg, row=line_no,
                           column=m.get("discount_price"), sku=sku, hint=hint)
            if disc is not None:
                if disc != disc.to_integral_value():
                    report.add("NUM-01", "warning", f, "할인가에 소수점이 있습니다: %s" % fmt_num(disc),
                               row=line_no, column=m["discount_price"], sku=sku,
                               hint="원화는 정수로 입력하세요.")
                if disc <= 0:
                    report.add("NUM-03", "warning", f, "할인가가 %s원입니다." % fmt_num(disc), row=line_no,
                               column=m.get("discount_price"), sku=sku,
                               hint="할인가 0원은 무료 판매로 노출될 수 있습니다. 할인 없음이면 비워 두세요.")
                if price is not None and disc > price:
                    report.add("NUM-02", "critical", f,
                               "할인가 %s원이 판매가 %s원보다 큽니다." % (fmt_num(disc), fmt_num(price)),
                               row=line_no, column=m.get("discount_price"), sku=sku,
                               hint="할인가는 판매가 이하여야 합니다. 두 값을 바꿔 넣지 않았는지 확인하세요.")

    if m.get("stock"):
        raw_stock = cell(row, m.get("stock"))
        if raw_stock.strip() == "":
            report.add("NUM-03", "warning", f, "재고수량이 비어 있습니다.", row=line_no,
                       column=m.get("stock"), sku=sku,
                       hint="무제한 재고로 처리되는 양식이면 무시해도 됩니다.")
        else:
            stock, issues = parse_number(raw_stock)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "재고수량: %s" % msg, row=line_no,
                           column=m.get("stock"), sku=sku, hint=hint)
            if stock is not None:
                if stock < 0:
                    report.add("NUM-03", "critical", f, "재고수량이 음수입니다: %s" % fmt_num(stock),
                               row=line_no, column=m.get("stock"), sku=sku,
                               hint="재고는 0 이상이어야 합니다.")
                elif stock != stock.to_integral_value():
                    report.add("NUM-01", "warning", f, "재고수량이 정수가 아닙니다: %s" % fmt_num(stock),
                               row=line_no, column=m.get("stock"), sku=sku,
                               hint="재고는 개수(정수)로 입력하세요.")


# --------------------------------------------------------------------------
# 옵션 검사
# --------------------------------------------------------------------------
def check_options(opts: CsvFile, prod: CsvFile | None, report: Report, sku_index: dict):
    m = opts.mapping
    f = opts.filename
    option_keys = [k for k in ("option1", "option2", "option3") if m.get(k)]
    option_cols = [m[k] for k in option_keys]
    combo_seen = {}
    has_option_rows = Counter()
    column_has_value = Counter()
    col_state = {}   # (정규화 SKU, 컬럼) -> {"filled": n, "empty": [행번호...]}
    sku_display = {}

    for line_no, row in opts.rows:
        raw_sku = cell(row, m.get("sku"))
        sku = visible_value(raw_sku)
        if m.get("sku") and not sku:
            report.add("SKU-01", "critical", f, "옵션 행에 상품코드(SKU)가 없습니다.", row=line_no,
                       column=m.get("sku"), hint="어느 상품의 옵션인지 지정해야 합니다.")
        elif m.get("sku"):
            for issue in text_hygiene(raw_sku):
                report.add("TXT-01", "warning", f, "옵션 행 상품코드 정리 필요 — %s: %r" % (issue, raw_sku),
                           row=line_no, column=m.get("sku"), sku=sku, hint="TRIM 후 저장하세요.")
        if sku:
            check_exponent(sku, f, line_no, m["sku"], report)
            has_option_rows[norm_text(sku)] += 1
            if prod is not None and norm_text(sku) not in sku_index:
                report.add("OPT-01", "critical", f,
                           "상품 CSV에 없는 상품코드를 참조합니다: '%s'" % sku, row=line_no,
                           column=m.get("sku"), sku=sku,
                           hint="상품코드 오타이거나, 상품 행이 빠졌습니다. 업로드 시 옵션이 버려집니다.")

        values = []
        for key, col in zip(option_keys, option_cols):
            raw_val = cell(row, col)
            value = visible_value(raw_val)
            if value:
                column_has_value[col] += 1
                for issue in text_hygiene(raw_val):
                    report.add("TXT-01", "warning", f, "%s 값 정리 필요 — %s: %r" % (LABELS["options"][key], issue, raw_val),
                               row=line_no, column=col, sku=sku, hint="옵션 값 앞뒤 공백을 정리하세요.")
            values.append(value)

        filled = [v for v in values if v]
        # 뒤에 값이 있을 때만 앞 단계 누락으로 판단한다. 누락된 헤더도 포함한다.
        last = max((int(key[-1]) for key, val in zip(option_keys, values) if val), default=0)
        gaps = set()
        for step in range(1, last):
            key = "option%d" % step
            col = m.get(key)
            if not visible_value(cell(row, col)):
                gaps.add(col)
                report.add("OPT-04", "warning", f, "옵션%d 값 없이 다음 옵션이 지정되었습니다." % step,
                           row=line_no, column=col or LABELS["options"][key], sku=sku,
                           hint="옵션 열과 값을 1단계부터 순서대로 채우세요.")
        if not filled:
            report.add("OPT-04", "warning", f, "옵션 값이 모두 비어 있습니다.", row=line_no,
                       column=m.get("sku"), sku=sku,
                       hint="옵션명·옵션 값을 하나 이상 채우세요.")
        if sku:
            sku_display[norm_text(sku)] = sku
            for key, col, val in zip(option_keys, option_cols, values):
                state = col_state.setdefault((norm_text(sku), col), {"filled": 0, "empty": []})
                if val.strip():
                    state["filled"] += 1
                elif col not in gaps:
                    state["empty"].append(line_no)

        if sku and filled:
            combo = tuple(norm_text(v) for v in values)
            key = (norm_text(sku), combo)
            if key in combo_seen:
                first_line = combo_seen[key]
                label = " / ".join(v.strip() for v in values if v.strip())
                report.add("OPT-03", "critical", f,
                           "옵션 조합 중복: '%s' — %d행과 같습니다." % (label, first_line),
                           row=line_no, column=", ".join(option_cols), sku=sku,
                           hint="같은 조합이 두 번 있으면 한쪽이 덮어써지거나 재고가 어긋납니다.")
            else:
                combo_seen[key] = line_no

        check_option_numbers(opts, row, line_no, sku, report, f, m)

    for col in option_cols:
        if not column_has_value[col]:
            report.add("OPT-04", "info", f, "컬럼 '%s'의 값이 전부 비어 있습니다." % col, column=col,
                       hint="사용하지 않는 옵션 컬럼은 지우고 저장하세요.")

    # 같은 상품 안에서 어떤 행은 값이 있고 어떤 행은 비어 있는 경우만 짚는다.
    # 전체가 비어 있는 컬럼은 위에서 별도로 안내한다.
    for (sku_key, col), state in col_state.items():
        if state["filled"] and state["empty"] and col != m.get("option1"):
            sample_rows = state["empty"][:5]
            more = " 외 %d행" % (len(state["empty"]) - 5) if len(state["empty"]) > 5 else ""
            report.add("OPT-04", "warning", f,
                       "상품 '%s'의 '%s' 값이 일부 행에서 비어 있습니다 (%s%s)." % (
                           sku_display.get(sku_key, sku_key), col,
                           ", ".join("%d행" % r for r in sample_rows), more),
                       row=sample_rows[0], column=col, sku=sku_display.get(sku_key),
                       hint="같은 상품은 옵션 단계 수를 맞춰야 조합이 어긋나지 않습니다.")

    if prod is not None:
        if not opts.rows:
            report.add("OPT-02", "warning", f, "옵션 CSV에 데이터가 없습니다.", hint="옵션이 있는 상품의 옵션 행을 넣으세요.")
        else:
            missing = [(sku_index[k][0], sku_index[k][1]) for k in sku_index if k not in has_option_rows]
            for _, sku in missing[:10]:
                report.add("OPT-02", "warning", f, "상품 '%s'의 옵션 행이 없습니다." % sku,
                           sku=sku, hint="옵션이 없는 단일 상품이면 무시해도 됩니다.")
            if len(missing) > 10:
                report.add("OPT-02", "warning", f, "옵션 행이 없는 상품이 %d개 더 있습니다." % (len(missing) - 10),
                           hint="옵션 없이 판매하는 상품이 아니라면 옵션 행을 추가하세요.")
    else:
        report.add("RUN-01", "warning", f,
                   "상품·옵션 파일 간 비교를 생략했습니다.",
                   hint="두 파일을 함께 지정하고 구조 오류를 먼저 수정하세요.")


def check_option_numbers(opts, row, line_no, sku, report, f, m):
    if m.get("price_add"):
        raw = cell(row, m.get("price_add"))
        if raw.strip():
            value, issues = parse_number(raw)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "옵션가: %s" % msg, row=line_no,
                           column=m.get("price_add"), sku=sku, hint=hint)
            if value is not None and value != value.to_integral_value():
                report.add("NUM-01", "warning", f, "옵션가에 소수점이 있습니다: %s" % fmt_num(value),
                           row=line_no, column=m.get("price_add"), sku=sku, hint="원화는 정수로 입력하세요.")
    if m.get("stock"):
        raw = cell(row, m.get("stock"))
        if raw.strip():
            value, issues = parse_number(raw)
            for sev, msg, hint in issues:
                check = "NUM-01" if sev == "critical" else "TXT-01"
                report.add(check, sev, f, "옵션재고: %s" % msg, row=line_no,
                           column=m.get("stock"), sku=sku, hint=hint)
            if value is not None and value != value.to_integral_value():
                report.add("NUM-01", "warning", f, "옵션재고가 정수가 아닙니다: %s" % fmt_num(value),
                           row=line_no, column=m["stock"], sku=sku, hint="재고는 개수(정수)로 입력하세요.")
            if value is not None and value < 0:
                report.add("NUM-03", "critical", f, "옵션재고가 음수입니다: %s" % fmt_num(value),
                           row=line_no, column=m.get("stock"), sku=sku, hint="옵션 재고는 0 이상이어야 합니다.")


# --------------------------------------------------------------------------
# 전체 실행
# --------------------------------------------------------------------------
def validate_settings(maps, max_rows):
    if type(max_rows) is not int or max_rows < 1:
        raise ValueError("max_rows는 1 이상의 정수여야 합니다.")
    if not isinstance(maps, dict):
        raise ValueError("columns에 상품·옵션 컬럼 매핑을 JSON 객체로 지정하세요.")
    for section, values in maps.items():
        if section not in DEFAULT_MAP or not isinstance(values, dict):
            raise ValueError("products 또는 options 객체를 지정하세요. 잘못된 항목은 %s입니다." % section)
        for key, value in values.items():
            if key not in DEFAULT_MAP[section] or not isinstance(value, str) or not value.strip():
                raise ValueError("잘못된 컬럼 매핑입니다. %s.%s의 키와 컬럼명을 확인하세요." % (section, key))


def stock_quantity(raw):
    """단위 문자나 위치가 잘못된 쉼표가 있으면 합산하지 않는다."""
    value, issues = parse_number(raw)
    if value is None or value < 0 or value != value.to_integral_value():
        return None
    if any(severity != "info" for severity, *_ in issues):
        return None
    return value


def reconcile_stock(prod, opts, report):
    """상품 재고가 옵션 재고 합계인 양식에서만 사용한다. 결측값은 0으로 대체하지 않는다."""
    summary = {"compared": 0, "mismatched": 0, "skipped": 0, "available": False, "differences": []}
    names = ", ".join(f.filename for f in (prod, opts) if f)
    if not all(f and f.ok and not f.incomplete and f.mapping["stock"] for f in (prod, opts)):
        report.add("STK-02", "warning", names, "두 파일의 재고를 대조할 수 없습니다.",
                   hint="상품·옵션 파일의 구조 오류를 고치고 상품 재고와 옵션 재고 열을 모두 지정하세요.")
        return summary

    # 행별 검수에서 이미 발견한 중복과 불완전한 조합을 다시 합산하지 않는다.
    blocked = {}
    for issue in report.findings:
        if issue.sku and issue.check in ("SKU-02", "SKU-04", "OPT-03", "OPT-04"):
            blocked.setdefault(norm_text(issue.sku), issue.check)

    products = {}
    for line, row in prod.rows:
        sku = visible_value(cell(row, prod.mapping["sku"]))
        if sku:
            products.setdefault(norm_text(sku), (line, sku, row))

    totals = {}
    # Decimal 기본 정밀도(28자리)보다 큰 정수도 합산 중 반올림되지 않게 한다.
    with localcontext() as context:
        context.prec = csv.field_size_limit() + len(str(len(opts.rows))) + 1
        for line, row in opts.rows:
            key = norm_text(visible_value(cell(row, opts.mapping["sku"])))
            if key not in products:
                continue
            totals.setdefault(key, Decimal(0))
            value = stock_quantity(cell(row, opts.mapping["stock"]))
            if value is None:
                blocked.setdefault(key, "옵션 %d행 재고 확인 필요" % line)
            else:
                totals[key] += value

    if not totals:
        report.add("STK-02", "warning", names, "재고를 대조할 공통 상품코드가 없습니다.",
                   hint="두 파일에서 같은 상품코드를 쓰는지 확인하세요.")
        return summary

    summary["available"] = True
    col = prod.mapping["stock"]
    for key, total in totals.items():
        line, sku, row = products[key]
        quantity = stock_quantity(cell(row, col))
        if quantity is None or key in blocked:
            summary["skipped"] += 1
            report.add("STK-02", "warning", prod.filename,
                       "재고 대조 생략 — %s." % blocked.get(key, "상품 재고 확인 필요"),
                       row=line, column=col, sku=sku,
                       hint="코드와 옵션 조합을 확인하고 재고를 0 이상의 정수로 입력하세요.")
            continue
        summary["compared"] += 1
        if total != quantity:
            summary["mismatched"] += 1
            # 긴 정수도 JSON 소비자의 숫자 정밀도에 영향받지 않도록 문자열로 반환한다.
            summary["differences"].append({
                "sku": sku, "product_row": line, "product_stock": fmt_num(quantity),
                "option_stock_sum": fmt_num(total),
            })
            report.add("STK-01", "warning", prod.filename,
                       "상품 재고 %s개와 옵션 재고 합계 %s개가 다릅니다." % (fmt_num(quantity), fmt_num(total)),
                       row=line, column=col, sku=sku,
                       hint="같은 시점의 재고인지 확인하고 누락되거나 잘못 입력한 옵션을 점검하세요.")
    return summary


def stock_caption(summary):
    if not summary["available"]:
        return "재고 대조 불가 · STK-02의 사유를 확인하세요."
    return "공통 SKU 재고 대조 · 비교 %(compared)d개 · 불일치 %(mismatched)d개 · 생략 %(skipped)d개" % summary


def analyze(products_path, options_path, maps=None, max_rows=DEFAULT_MAX_ROWS, *, check_stock=False) -> dict:
    """상품 또는 옵션 CSV를 읽고 JSON으로 직렬화할 수 있는 결과를 반환한다."""
    if not isinstance(check_stock, bool):
        raise ValueError("check_stock에는 True 또는 False를 지정하세요.")
    if not products_path and not options_path:
        raise ValueError("상품 또는 옵션 파일을 하나 이상 지정하세요.")
    maps = {} if maps is None else maps
    validate_settings(maps, max_rows)
    report = Report()
    sku_index = {}
    prod = load_csv(products_path, "products", maps.get("products", {}), report) if products_path else None
    opts = load_csv(options_path, "options", maps.get("options", {}), report) if options_path else None
    report.files = [file for file in (prod, opts) if file]
    if prod and prod.ok:
        check_products(prod, report, sku_index)
    if opts and opts.ok:
        # 한쪽이라도 행을 건너뛰었으면 상대 파일에 없는 SKU로 오판하지 않는다.
        compare = prod and prod.ok and not prod.incomplete and not opts.incomplete
        check_options(opts, prod if compare else None, report, sku_index)
    if prod and (not opts or not opts.ok):
        report.add("RUN-01", "info", prod.filename,
                   "옵션 검사를 생략했습니다.",
                   hint="옵션을 검사하려면 --options 로 올바른 옵션 CSV를 지정하세요.")

    stock_summary = reconcile_stock(prod, opts, report) if check_stock else None
    total_rows = sum(len(f.rows) + f.skipped for f in report.files)
    if total_rows > max_rows:
        report.add("ROW-02", "warning", ", ".join(f.filename for f in report.files),
                   "상품+옵션 합계 %d행으로 기준 %d행을 넘습니다." % (total_rows, max_rows),
                   hint="업로드 양식의 행 수 제한을 확인하세요. --max-rows 로 경고 기준을 변경할 수 있습니다.")

    report.findings.sort(key=lambda x: (
        SEV_ORDER[x.severity],
        0 if x.file == (prod.filename if prod else "") else 1,
        x.row if x.row is not None else 10 ** 9,
        x.check,
    ))

    counts = Counter(f.severity for f in report.findings)
    check_counts = Counter(f.check for f in report.findings)
    if counts["critical"]:
        status = "수정 필요 (업로드 보류)"
    elif counts["warning"]:
        status = "확인 필요"
    else:
        status = "통과"

    generated = datetime.now().astimezone()
    return {
        "tool": TOOL,
        "version": VERSION,
        "generated_at": generated.isoformat(timespec="seconds"),
        "generated_at_display": generated.strftime("%Y-%m-%d %H:%M"),
        "status": status,
        "summary": {
            "critical": counts["critical"],
            "warning": counts["warning"],
            "info": counts["info"],
            "total_findings": len(report.findings),
            "rows": total_rows,
            "files": len(report.files),
        },
        "limits": {"max_rows": max_rows},
        **({"stock_check": stock_summary} if check_stock else {}),
        "files": [
            OrderedDict([
                ("label", f.label),
                ("label_ko", "상품" if f.label == "products" else "옵션"),
                ("file", f.filename),
                ("encoding", f.encoding),
                ("bom", f.bom),
                ("rows", len(f.rows) + f.skipped),
                ("skipped_rows", f.skipped),
                ("incomplete", f.incomplete or not f.ok),
                ("columns", len(f.columns)),
                ("mapping", {LABELS[f.label][k]: v for k, v in f.mapping.items() if v}),
            ]) for f in report.files
        ],
        "checks": [
            OrderedDict([
                ("id", cid), ("name", CHECK_META[cid]["name"]),
                ("severity", CHECK_META[cid]["severity"]),
                ("description", CHECK_META[cid]["desc"]),
                ("count", check_counts.get(cid, 0)),
            ]) for cid, *_ in CHECKS if check_stock or not cid.startswith("STK-")
        ],
        "findings": [f.to_dict() for f in report.findings],
    }


# --------------------------------------------------------------------------
# 콘솔 요약
# --------------------------------------------------------------------------
def print_console(result: dict, show_info: bool = False):
    s = result["summary"]
    print("")
    print("=" * 68)
    print(" SKU·옵션 CSV 검수 결과 — %s" % result["status"])
    print("=" * 68)
    for f in result["files"]:
        print(" %s: %s (%d행, %s)" % (f["label_ko"], f["file"], f["rows"], f["encoding"]))
    if "stock_check" in result:
        print(" " + stock_caption(result["stock_check"]))
    print(" 합계: 심각 %d · 경고 %d · 참고 %d  (총 %d건 / %d행)" % (
        s["critical"], s["warning"], s["info"], s["total_findings"], s["rows"]))
    print("-" * 68)
    for item in result["findings"]:
        if item["severity"] == "info" and not show_info:
            continue
        loc = item["file"]
        if item["row"]:
            loc += " %d행" % item["row"]
        sku = (" [%s]" % item["sku"]) if item["sku"] else ""
        print("[%s] %s%s · %s — %s" % (SEV_KO[item["severity"]], loc, sku, item["check"], item["message"]))
    if not show_info and s["info"]:
        print("(참고 %d건은 HTML/JSON 리포트에 있습니다. 콘솔에 보려면 --show-info)" % s["info"])
    print("-" * 68)


# --------------------------------------------------------------------------
# HTML 리포트
# --------------------------------------------------------------------------
CSS = """
* { box-sizing: border-box; }
body { margin: 0; background: #f4f7fa; color: #172a3b; font: 14px/1.6 system-ui, "Malgun Gothic", sans-serif;
  word-break: keep-all; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
main { max-width: 1136px; margin: auto; padding: 32px 20px; }
h1 { font-size: clamp(20px, 4vw, 27px); letter-spacing: -.04em; margin: 0; }
h2 { margin: 28px 0 10px; font-size: 18px; }
header, .tools { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
header { justify-content: space-between; }
p, footer, small { color: #506275; font-size: 13px; margin: 6px 0 14px; }
footer { margin-top: 24px; }
.badge { display: inline-block; font-weight: 700; font-size: 13px; border-radius: 6px; padding: 3px 9px; }
.summary { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }
.summary div, table, .tools, .notice { border: 1px solid #d8e1eb; background: white; border-radius: 10px; }
.summary div, .notice { padding: 12px 16px; }
.summary strong { display: block; font-size: 26px; }
table { border-spacing: 0; width: 100%; }
td, th { padding: 10px 14px; text-align: left; vertical-align: top; }
th { font-size: 13px; color: #43586d; white-space: nowrap; }
td { border-top: 1px solid #e5eaf0; }
tbody tr:hover { background: #f8fafc; }
code { font: 13px/1.6 ui-monospace, Consolas, monospace; }
#findings td:first-child { width: 13%; }
#findings td:nth-child(2) { width: 24%; }
.tools { padding: 12px; margin-bottom: 10px; }
[hidden] { display: none !important; }
input, select, button { background: white; color: inherit; font: inherit; padding: 8px 12px;
  border: 1px solid #96a9bc; border-radius: 6px; min-height: 42px; min-width: 0; }
input { flex: 1 1 220px; }
button { background: #184e59; border-color: #184e59; color: white; cursor: pointer; }
:focus-visible { outline: 3px solid #1676b8; outline-offset: 2px; }
output { font-weight: 600; }
@media screen and (max-width: 760px) {
  main { padding: 18px 12px; }
  .summary { grid-template-columns: repeat(2, 1fr); }
  .tools input { flex-basis: 100%; font-size: 16px; }
  table, tbody, tr, td { display: block; }
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  tr { padding: 10px 14px; }
  tr + tr { border-top: 1px solid #d8e1eb; }
  tbody td:nth-child(n) { display: inline-block; width: auto !important; padding: 2px 8px 2px 0; border: 0; }
  #findings td:nth-child(n+2), #checks td:last-child { display: block; }
  #findings br { display: none; }
}
@media screen { tr.filtered { display: none; } }
@media print {
  body { background: white; font-size: 10pt; }
  main { padding: 0; }
  .tools, #empty { display: none; }
  td, th { padding: 5px; }
  tr, .summary { break-inside: avoid; }
  h2 { break-after: avoid; }
}
"""

# 검색은 이미 출력한 행만 숨긴다. 인쇄하거나 스크립트를 끄면 전체 행이 보인다.
FILTER_SCRIPT = """
const tools = document.querySelector('.tools');
const query = document.querySelector('#query');
const level = document.querySelector('#level');
const rows = Array.from(document.querySelectorAll('#findings tbody tr'));
const texts = rows.map(row => row.textContent.toLowerCase());
function filterRows() {
  const term = query.value.trim().toLowerCase();
  let count = 0;
  rows.forEach((row, i) => {
    const show = (!level.value || row.dataset.level === level.value) && texts[i].includes(term);
    row.classList.toggle('filtered', !show);
    if (show) count++;
  });
  tools.querySelector('output').textContent = count + ' / ' + rows.length + '건';
  document.querySelector('#empty').hidden = count > 0;
}
query.addEventListener('input', filterRows);
level.addEventListener('change', filterRows);
tools.querySelector('button').addEventListener('click', () => {
  query.value = level.value = '';
  filterRows();
  query.focus();
});
filterRows();
tools.hidden = false;
"""


def render_html(result: dict) -> str:
    summary = result["summary"]

    def h(value):
        return escape(str(value)) if value is not None else ""

    def badge(severity, label):
        style = f"color:{SEV_COLOR[severity]};background:{SEV_BG[severity]}"
        return f'<span class="badge" style="{style}">{h(label)}</span>'

    level = "critical" if summary["critical"] else "warning" if summary["warning"] else None
    status = badge(level, result["status"]) if level else (
        f'<span class="badge" style="color:#067647;background:#ecfdf3">{h(result["status"])}</span>'
    )
    stock = ""
    if "stock_check" in result:
        stock = '<p class="notice">' + h(stock_caption(result["stock_check"])) + '</p>'
    cards = "".join(
        f'<div>{h(SEV_KO[key])}<strong style="color:{SEV_COLOR[key]}">{h(summary[key])}건</strong></div>'
        for key in ("critical", "warning", "info")
    )
    files = "".join(
        f'<tr><td>{h(f["label_ko"])}</td><td><code>{h(f["file"])}</code></td>'
        f'<td>{h(f["rows"])}행</td><td>{h(f["columns"])}열</td><td>{h(f["encoding"])}</td></tr>'
        for f in result["files"]
    ) or '<tr><td colspan="5">읽을 수 있는 파일이 없습니다.</td></tr>'
    checks = "".join(
        f'<tr><td><code>{h(c["id"])}</code></td><td>{h(c["name"])}</td>'
        f'<td>{badge(c["severity"], SEV_KO[c["severity"]])}</td>'
        f'<td>{h(c["count"])}건</td><td>{h(c["description"])}</td></tr>'
        for c in result["checks"]
    )
    rows = []
    for f in result["findings"]:
        location = h(f["file"])
        if f["row"] is not None:
            location += f' · {h(f["row"])}행'
        if f["column"]:
            location += f' · {h(f["column"])}'
        if f["sku"]:
            location += f' <br><code>SKU {h(f["sku"])}</code>'
        rows.append(
            f'<tr data-level="{h(f["severity"])}"><td>{badge(f["severity"], SEV_KO[f["severity"]])} '
            f'<br><code>{h(f["check"])}</code></td><td>{location}</td>'
            f'<td>{h(f["message"])}</td><td><small>{h(f["hint"])}</small></td></tr>'
        )
    details = f"""
  <p>행 번호는 헤더를 1행으로 센 CSV 줄 번호입니다. 여러 줄에 걸친 값은 마지막 줄을 표시합니다.</p>
  <div class="tools" hidden>
    <input id="query" type="search" aria-label="검수 결과 검색" placeholder="SKU, 파일명, 검사 ID 또는 내용 검색">
    <select id="level" aria-label="심각도">
      <option value="">전체 등급</option><option value="critical">심각</option>
      <option value="warning">경고</option><option value="info">참고</option>
    </select>
    <button type="button">초기화</button>
    <output aria-live="polite" for="query level"></output>
  </div>
  <table id="findings" aria-label="문제 상세">
    <thead><tr><th>등급 · 검사</th><th>파일 · 위치</th><th>내용</th><th>권장 조치</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
  <p id="empty" class="notice" hidden>검색 조건에 맞는 항목이 없습니다. 검색어 또는 등급을 변경하세요.</p>
  <script>{FILTER_SCRIPT}</script>""" if rows else '<p class="notice">검사 범위에서 문제가 발견되지 않았습니다.</p>'

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SKU·옵션 CSV 검수 리포트 · {h(result["status"])}</title>
<style>{CSS}</style>
</head>
<body>
<main>
  <header><h1>SKU·옵션 CSV 검수 리포트</h1>{status}</header>
  <p>{h(result["generated_at_display"])} 생성 · 합계 {h(result["limits"]["max_rows"])}행 초과 시 경고</p>
  <div class="summary">{cards}<div>데이터 행<strong>{h(summary["rows"])}행</strong></div></div>
  {stock}<h2>검사한 파일</h2>
  <table aria-label="검사한 파일">
    <thead><tr><th>구분</th><th>파일명</th><th>데이터 행</th><th>열 수</th><th>인코딩</th></tr></thead>
    <tbody>{files}</tbody>
  </table>
  <h2>문제 상세 · {h(summary["total_findings"])}건</h2>{details}
  <h2>검사 항목</h2>
  <table id="checks" aria-label="검사 항목">
    <thead><tr><th>ID</th><th>항목</th><th>기본 등급</th><th>건수</th><th>설명</th></tr></thead>
    <tbody>{checks}</tbody>
  </table>
  <footer>SKU Checker v{h(result["version"])} · 인쇄하면 검색 조건과 관계없이 전체 결과가 표시됩니다.</footer>
</main>
</body>
</html>
"""


# --------------------------------------------------------------------------
# 자체 검증
# --------------------------------------------------------------------------
SELFTEST_PRODUCTS = """상품코드,상품명,판매가,할인가,재고수량,카테고리
A-1,정상 상품,10000,9000,5,키보드
A-2,중복 SKU,10000,,3,키보드
A-2,할인가 역전,10000,12000,3,키보드
A-3,가격 오류,만원,,0,마우스
A-4,,29000,,10,마우스
,이름 없음 SKU,1000,,1,기타
A-5, 음수 재고,1000,,-2,기타
"""

SELFTEST_OPTIONS = """상품코드,옵션1,옵션2,옵션가,옵션재고
A-1,블랙,M,0,3
A-1,블랙,M,0,2
A-1,화이트,L,1000,3
Z-9,블랙,M,0,1
A-2,,,0,1
A-3,블랙,,무료,1
"""


def selftest() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "p.csv"
        o = Path(tmp) / "o.csv"
        p.write_text(SELFTEST_PRODUCTS, encoding="utf-8")
        o.write_text(SELFTEST_OPTIONS, encoding="utf-8")
        result = analyze(str(p), str(o))
        found = {(f["check"], f["severity"]) for f in result["findings"]}
        expected = [
            ("SKU-02", "critical"),   # A-2 중복
            ("NUM-01", "critical"),   # '만원'
            ("NAME-01", "critical"),  # 상품명 누락
            ("SKU-01", "critical"),   # SKU 누락
            ("NUM-02", "critical"),   # 할인가 > 판매가
            ("NUM-03", "critical"),   # 음수 재고
            ("OPT-03", "critical"),   # 옵션 조합 중복
            ("OPT-01", "critical"),   # 고아 옵션
            ("OPT-04", "warning"),    # 옵션 값 없음
        ]
        missing = [e for e in expected if e not in found]
        if missing:
            print("selftest 실패: 다음 검사가 나오지 않았습니다 → %s" % missing)
            return 1

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "ok.csv"
        o = Path(tmp) / "ok_o.csv"
        p.write_text("상품코드,상품명,판매가,할인가,재고수량\nSKU-1,정상 상품,12000,11000,10\n", encoding="utf-8")
        o.write_text("상품코드,옵션1,옵션가,옵션재고\nSKU-1,블랙,0,10\nSKU-1,화이트,1000,5\n", encoding="utf-8")
        result = analyze(str(p), str(o))
        bad = [f for f in result["findings"] if f["severity"] in ("critical", "warning")]
        if bad:
            print("selftest 실패: 정상 CSV에서 문제가 보고되었습니다 → %s" % bad)
            return 1
        if result["status"] != "통과":
            print("selftest 실패: 정상 CSV의 판정이 '%s'입니다." % result["status"])
            return 1

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "yes.csv"
        p.write_text("상품코드,상품명,판매가\nSKU-1,상품,1000\n", encoding="utf-8")
        result = analyze(str(p), None)
        if not result["findings"] or not any(f["check"] == "RUN-01" for f in result["findings"]):
            print("selftest 실패: 옵션 파일 없이 실행했을 때 검사 범위 안내가 없습니다.")
            return 1

    print("selftest OK — 오류 예제, 정상 예제, 단일 파일 검사 통과")
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def parse_maps(pairs: list) -> dict:
    maps = {"products": {}, "options": {}}
    for item in pairs:
        left, sep, value = item.partition("=")
        section, dot, key = left.partition(".")
        if not sep or not dot or section not in maps:
            raise ValueError("--map 형식이 잘못되었습니다. 예) --map products.sku=상품코드")
        maps[section][key] = value.strip()
    return maps


def load_settings(args):
    config = {}
    if args.config:
        config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
        if not isinstance(config, dict):
            raise ValueError("설정 파일은 JSON 객체여야 합니다.")
    limit = config.pop("max_rows", DEFAULT_MAX_ROWS)
    # 기존 형식인 최상위 products / options도 허용한다.
    if "columns" in config:
        columns = config.pop("columns")
        if config:
            raise ValueError("알 수 없는 설정 항목입니다. " + ", ".join(config))
    else:
        columns = config
    validate_settings(columns, limit)
    for section, values in parse_maps(args.map).items():
        columns.setdefault(section, {}).update(values)
    return columns, args.max_rows if args.max_rows is not None else limit


def check_paths(args):
    """파일명, 상대 경로, 심볼릭 링크, 하드 링크가 같은 대상을 가리키는지 검사한다."""
    inputs = [Path(v) for v in (args.products, args.options, args.config) if v]
    outputs = [Path(v) for v in (args.out, args.json_out) if v]
    for src in inputs:
        if not src.is_file():
            raise ValueError("입력 파일을 찾을 수 없습니다. %s" % src)
    for i, dst in enumerate(outputs):
        if dst.is_symlink() or (dst.exists() and not dst.is_file()):
            raise ValueError("리포트는 일반 파일 경로로 지정하세요. %s" % dst)
        for other in inputs + outputs[:i]:
            if (dst.resolve() == other.resolve() or
                    (dst.exists() and other.exists() and dst.samefile(other))):
                raise ValueError("입력과 출력, 각 리포트는 서로 다른 경로여야 합니다. %s" % dst)


def write_report(path, text):
    """같은 디렉터리에서 쓰기를 마친 파일만 기존 리포트와 교체한다."""
    dst = Path(path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                      dir=str(dst.parent), prefix=".sku-", delete=False)
    try:
        with tmp:
            tmp.write(text)
        Path(tmp.name).replace(dst)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="sku_checker.py",
        description="쇼핑몰 상품·옵션 CSV를 업로드 전에 검수해 HTML/JSON 리포트를 만듭니다.",
    )
    parser.add_argument("--products", help="상품 CSV 경로")
    parser.add_argument("--options", help="옵션 CSV 경로")
    html = parser.add_mutually_exclusive_group()
    html.add_argument("--out", default="report.html", help="HTML 리포트 경로 (기본 report.html)")
    html.add_argument("--no-html", action="store_const", const=None, dest="out", help="HTML 리포트 생략")
    parser.add_argument("--json", dest="json_out", help="JSON 리포트 경로")
    parser.add_argument("--map", action="append", default=[], metavar="SECTION.KEY=컬럼명",
                        help="컬럼명 지정 (예: --map products.sku=상품코드)")
    parser.add_argument("--config", help="컬럼 매핑이 담긴 JSON 설정 파일")
    parser.add_argument("--max-rows", type=int, default=None, help="행 수 기준 (기본 200)")
    parser.add_argument("--fail-on", choices=["critical", "warning", "never"], default="critical",
                        help="이 심각도 이상이면 종료 코드 1 (기본 critical)")
    parser.add_argument("--check-stock", action="store_true", help="상품 재고와 옵션 재고 합계 대조")
    parser.add_argument("--show-info", action="store_true", help="콘솔에 참고 항목도 출력")
    parser.add_argument("--selftest", action="store_true", help="내장 검사로 도구 자체를 검증")
    parser.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.products and not args.options:
        parser.error("--products 또는 --options 중 하나는 필요합니다. (도구 확인은 --selftest)")

    try:
        check_paths(args)
        maps, max_rows = load_settings(args)
        result = analyze(args.products, args.options, maps, max_rows, check_stock=args.check_stock)
        print_console(result, show_info=args.show_info)
        if args.out:
            write_report(args.out, render_html(result))
            print("HTML 리포트: %s" % args.out)
        if args.json_out:
            write_report(args.json_out, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            print("JSON 리포트: %s" % args.json_out)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if len(result["files"]) != sum(bool(p) for p in (args.products, args.options)):
        return 2  # 읽기 실패는 --fail-on never로도 무시하지 않는다.
    fail_on = args.fail_on
    counts = result["summary"]
    if fail_on == "never":
        return 0
    if fail_on == "warning" and (counts["critical"] or counts["warning"]):
        return 1
    if fail_on == "critical" and counts["critical"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
