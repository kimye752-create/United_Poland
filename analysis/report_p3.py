"""P3 바이어리스트 보고서 생성기 — SG docx 양식 기준.

입력 스키마 (generate_p3_pdf 함수):
  data = {
    "product_id":   str,
    "trade_name":   str,
    "country":      str,   # e.g. "Singapore"
    "country_name": str,   # e.g. "싱가포르"
    "generated_at": str,
    "companies": [         # 최대 10개사 (점수 높은 순 정렬 완료)
      {
        "company_name": str,
        "country":      str,
        "category":     str,
        "email":        str,
        "overview":     str,      # 기업 개요
        "reasons": {              # 추천 이유 ①~⑤
          "매출규모":   str,
          "파이프라인": str,
          "제조소보유": str,
          "수입경험":   str,
          "약국체인운영": str,
        },
        "address":      str,
        "phone":        str,
        "website":      str,
        "employees":    str,
        "products":     str,
        "gmp":          bool | None,
        "local_chain":  bool | None,
        "source":       str,   # e.g. "Perplexity 분석"
      }
    ],
  }

추천이유 5가지 key가 없을 경우 "-" 처리.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from analysis.report_styles import (
    BODY_COLOR, BORDER_COLOR, FONT, FONT_BOLD,
    GRAY, LIGHT_BG, NAVY, STRIP_BG, WHITE,
    build_styles,
)

W, H = A4
_MARGIN = 18 * mm
_CONTENT_W = W - 2 * _MARGIN

# 추천이유 ① ~ ⑤ 레이블 (SG 양식 순서)
_REASON_KEYS = [
    ("①", "매출규모"),
    ("②", "파이프라인"),
    ("③", "제조소보유"),
    ("④", "수입경험"),
    ("⑤", "약국체인운영"),
]


def _dash(v: Any) -> str:
    if v is None or str(v).strip() in ("", "None", "null"):
        return "-"
    return str(v)


def _yn(v: Any) -> str:
    if v is True:  return "✓ 있음"
    if v is False: return "✗ 없음"
    return "-"


def _section_divider() -> HRFlowable:
    return HRFlowable(width="100%", thickness=0.5, color=BORDER_COLOR, spaceAfter=3)


def _header_block(data: dict, styles: dict) -> list:
    country_name = _dash(data.get("country_name"))
    trade_name   = _dash(data.get("trade_name"))
    country      = _dash(data.get("country"))
    gen_date     = _dash(data.get("generated_at"))

    return [
        Paragraph(
            f"{country_name} 바이어 후보 리스트 — {trade_name}",
            styles["report_title"],
        ),
        Paragraph(
            f"{country}  |  {gen_date}",
            styles["report_sub"],
        ),
        _section_divider(),
        Spacer(1, 2 * mm),
        Paragraph(
            "※ 아래 바이어 후보는 CPHI 등록 및 Perplexity 웹 분석을 통해 도출되었으며, "
            "개별 기업의 현지 진출 현황 및 제품 연관성은 추가 실사가 필요합니다.",
            styles["small"],
        ),
        Spacer(1, 3 * mm),
    ]


def _section1_list(companies: list, styles: dict) -> list:
    """1. 바이어 후보 리스트 (전체)"""
    elems: list = [
        Paragraph(f"1. 바이어 후보 리스트 (전체 {len(companies)}개사)", styles["section_h"]),
    ]

    header = ["#", "기업명", "국가", "분야", "이메일"]
    rows   = [header]
    for i, c in enumerate(companies, 1):
        rows.append([
            str(i),
            _dash(c.get("company_name"))[:30],
            _dash(c.get("country"))[:12],
            _dash(c.get("category"))[:18],
            _dash(c.get("email"))[:32],
        ])

    col_w = [10*mm, 55*mm, 25*mm, 35*mm, 49*mm]
    tbl = Table(rows, colWidths=col_w, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR",     (0, 0), (-1, 0), WHITE),
        ("FONTNAME",      (0, 0), (-1, 0), FONT_BOLD),
        ("FONTNAME",      (0, 1), (-1, -1), FONT),
        ("FONTSIZE",      (0, 0), (-1, -1), 8),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [LIGHT_BG, WHITE]),
        ("GRID",          (0, 0), (-1, -1), 0.3, BORDER_COLOR),
        ("ALIGN",         (0, 0), (0, -1), "CENTER"),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elems += [tbl, Spacer(1, 4 * mm)]
    return elems


def _company_detail(c: dict, idx: int, styles: dict) -> list:
    """개별 기업 상세 블록."""
    name     = _dash(c.get("company_name"))
    country  = _dash(c.get("country"))
    category = _dash(c.get("category"))
    overview = _dash(c.get("overview"))
    reasons  = c.get("reasons") or {}
    address  = _dash(c.get("address"))
    phone    = _dash(c.get("phone"))
    email    = _dash(c.get("email"))
    website  = _dash(c.get("website"))
    employees= _dash(c.get("employees"))
    products = _dash(c.get("products"))
    gmp      = _yn(c.get("gmp"))
    local_ch = _yn(c.get("local_chain"))
    source   = _dash(c.get("source"))

    elems: list = []

    # 기업 번호 + 이름 헤더
    hdr = [[f"{idx}. {name}  |  {country} · {category}"]]
    hdr_tbl = Table(hdr, colWidths=[_CONTENT_W])
    hdr_tbl.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), NAVY),
        ("TEXTCOLOR",     (0, 0), (-1, -1), WHITE),
        ("FONTNAME",      (0, 0), (-1, -1), FONT_BOLD),
        ("FONTSIZE",      (0, 0), (-1, -1), 10),
        ("TOPPADDING",    (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING",   (0, 0), (-1, -1), 8),
    ]))
    elems += [hdr_tbl, Spacer(1, 2 * mm)]

    # 기업 개요
    elems.append(Paragraph("▸ 기업 개요", styles["sub_h"]))
    elems.append(Paragraph(overview, styles["body"]))
    elems.append(Spacer(1, 2 * mm))

    # 추천 이유
    elems.append(Paragraph("▸ 추천 이유", styles["sub_h"]))
    for num, key in _REASON_KEYS:
        val = _dash(reasons.get(key))
        elems.append(Paragraph(f"{num} <b>{key}</b>  {val}", styles["body"]))
    elems.append(Spacer(1, 2 * mm))

    # 기본 정보 표
    info_rows = [
        ["주소",    address],
        ["전화",    phone],
        ["이메일",  email],
        ["홈페이지", website],
        ["기업 규모", employees],
        ["등록 제품", products],
        ["GMP 인증", gmp],
        ["약국체인", local_ch],
    ]
    col_w = [28*mm, _CONTENT_W - 28*mm]
    info_tbl = Table(info_rows, colWidths=col_w)
    info_tbl.setStyle(TableStyle([
        ("FONTNAME",      (0, 0), (-1, -1), FONT),
        ("FONTNAME",      (0, 0), (0, -1), FONT_BOLD),
        ("FONTSIZE",      (0, 0), (-1, -1), 8.5),
        ("TEXTCOLOR",     (0, 0), (0, -1), NAVY),
        ("ROWBACKGROUNDS",(0, 0), (-1, -1), [LIGHT_BG, WHITE]),
        ("GRID",          (0, 0), (-1, -1), 0.3, BORDER_COLOR),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
    ]))
    elems += [info_tbl, Spacer(1, 1 * mm)]

    # 출처
    elems.append(Paragraph(f"※ 출처: {source}", styles["small"]))
    elems.append(Spacer(1, 4 * mm))
    return elems


def _section2_details(companies: list, styles: dict) -> list:
    """2. 우선 접촉 바이어 상세 정보 (TOP10)"""
    n = min(len(companies), 10)
    elems: list = [
        Paragraph(
            f"2. 우선 접촉 바이어 상세 정보 (상위 {n}개사)",
            styles["section_h"],
        ),
        Paragraph(
            "※ 하기 기업은 제품 성분 연관성, 현지 네트워크, 진출 가능성을 종합 평가하여 선정하였습니다.",
            styles["small"],
        ),
        Spacer(1, 3 * mm),
    ]
    for i, c in enumerate(companies[:10], 1):
        elems += _company_detail(c, i, styles)
    return elems


def generate_p3_pdf(data: dict, output_path: str | Path) -> Path:
    """P3 바이어리스트 보고서 PDF 생성."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    styles = build_styles()
    doc = SimpleDocTemplate(
        str(out),
        pagesize=A4,
        leftMargin=_MARGIN,
        rightMargin=_MARGIN,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )

    companies = data.get("companies") or []
    elems: list = []
    elems += _header_block(data, styles)
    elems += _section1_list(companies, styles)
    elems += _section2_details(companies, styles)

    doc.build(elems)
    return out
