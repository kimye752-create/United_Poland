"""P1 시장조사 보고서 생성기 — SG docx 양식 기준.

입력 스키마 (generate_p1_pdf 함수):
  data = {
    "product_id":   str,
    "trade_name":   str,
    "inn":          str,          # 성분·함량
    "hs_code":      str,          # e.g. "3004.90"
    "country":      str,          # e.g. "Singapore" / "Poland"
    "country_name": str,          # e.g. "싱가포르" / "폴란드"
    "generated_at": str,          # "2026-04-22"

    # 섹션 1 — 의료 거시환경
    "macro": {
      "population":     str,   # e.g. "약 38,000,000명 (GUS, 2024)"
      "gdp_per_capita": str,   # e.g. "USD 22,300 (IMF 2024)"
      "pharma_market":  str,   # e.g. "USD 10.5 Billion (2024 추산, IQVIA)"
      "health_expenditure": str,
      "disease_prevalence": str,   # 핵심 질환 유병률 (없으면 "-")
      "target_market_size": str,   # 세부 치료군 시장 규모 (없으면 "-")
      "summary": str,              # 거시환경 서술 단락
    },

    # 섹션 2 — 무역/규제 환경
    "regulation": {
      "registration_status": str,  # 등록 현황 서술
      "entry_channel":       str,  # 진입 채널 권고
      "tariff":              str,  # 관세 및 무역
    },

    # 섹션 3 — 참고 가격
    "pricing": {
      "reference_price": str,        # PBS/기준 참고가 1줄
      "competitors": [               # 경쟁사 가격 목록
        {"label": str, "price": str, "note": str}
      ],
      "pricing_note": str,           # 가격 전략 서술
    },

    # 섹션 4 — 리스크/조건
    "risks": {
      "approval_timeline": str,
      "competition":       str,
      "formulary":         str,
    },

    # 섹션 5 — 근거 및 출처
    "references": [              # Perplexity 논문 (최대 4건, 없으면 "-")
      {"title": str, "body": str, "url": str}
    ],
    "sources": [str],            # DB/기관 불릿 목록
  }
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
    BORDER_COLOR, BODY_COLOR, FONT, FONT_BOLD,
    GRAY, LIGHT_BG, NAVY, STRIP_BG, WHITE,
    build_styles,
)

W, H = A4
_MARGIN = 18 * mm
_CONTENT_W = W - 2 * _MARGIN


def _dash(v: Any) -> str:
    if v is None or str(v).strip() in ("", "None", "null"):
        return "-"
    return str(v)


def _section_divider() -> HRFlowable:
    return HRFlowable(width="100%", thickness=0.5, color=BORDER_COLOR, spaceAfter=3)


def _header_block(data: dict, styles: dict) -> list:
    """보고서 제목 + 서브헤더"""
    country_name = _dash(data.get("country_name"))
    trade_name   = _dash(data.get("trade_name"))
    inn          = _dash(data.get("inn"))
    hs_code      = _dash(data.get("hs_code"))
    country      = _dash(data.get("country"))
    gen_date     = _dash(data.get("generated_at"))

    elems = [
        Paragraph(
            f"{country_name} 시장보고서 — {trade_name}",
            styles["report_title"],
        ),
        Paragraph(
            f"{inn}  |  HS CODE: {hs_code}  |  {country}  |  {gen_date}",
            styles["report_sub"],
        ),
        _section_divider(),
        Spacer(1, 3 * mm),
    ]
    return elems


def _section1_macro(macro: dict, styles: dict) -> list:
    """1. 의료 거시환경 파악"""
    elems: list = [
        Paragraph("1. 의료 거시환경 파악", styles["section_h"]),
    ]

    # 표: 핵심 지표
    rows = [
        ["인구",              _dash(macro.get("population"))],
        ["1인당 GDP",         _dash(macro.get("gdp_per_capita"))],
        ["의약품 시장 규모",  _dash(macro.get("pharma_market"))],
        ["보건 지출",         _dash(macro.get("health_expenditure"))],
        ["질환 유병률",       _dash(macro.get("disease_prevalence"))],
        ["세부 시장 규모",    _dash(macro.get("target_market_size"))],
    ]

    col_w = [45 * mm, _CONTENT_W - 45 * mm]
    tbl = Table(rows, colWidths=col_w)
    tbl.setStyle(TableStyle([
        ("FONTNAME",      (0, 0), (-1, -1), FONT),
        ("FONTNAME",      (0, 0), (0, -1), FONT_BOLD),
        ("FONTSIZE",      (0, 0), (-1, -1), 9),
        ("TEXTCOLOR",     (0, 0), (0, -1), NAVY),
        ("TEXTCOLOR",     (1, 0), (1, -1), BODY_COLOR),
        ("ROWBACKGROUNDS",(0, 0), (-1, -1), [LIGHT_BG, WHITE]),
        ("GRID",          (0, 0), (-1, -1), 0.3, BORDER_COLOR),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elems += [tbl, Spacer(1, 3 * mm)]

    # 서술 단락
    summary = _dash(macro.get("summary"))
    if summary != "-":
        elems.append(Paragraph(summary, styles["body"]))
    elems.append(Spacer(1, 2 * mm))
    return elems


def _section2_regulation(reg: dict, styles: dict) -> list:
    """2. 무역/규제 환경"""
    elems: list = [
        Paragraph("2. 무역/규제 환경", styles["section_h"]),
    ]
    for label, key in [
        ("▸ 등록 현황",      "registration_status"),
        ("▸ 진입 채널 권고", "entry_channel"),
        ("▸ 관세 및 무역",   "tariff"),
    ]:
        elems.append(Paragraph(label, styles["sub_h"]))
        elems.append(Paragraph(_dash(reg.get(key)), styles["body"]))
        elems.append(Spacer(1, 1 * mm))
    elems.append(Spacer(1, 2 * mm))
    return elems


def _section3_pricing(pricing: dict, styles: dict) -> list:
    """3. 참고 가격"""
    elems: list = [
        Paragraph("3. 참고 가격", styles["section_h"]),
    ]

    # 참고가 1줄
    ref_price = _dash(pricing.get("reference_price"))
    if ref_price != "-":
        elems.append(Paragraph(ref_price, styles["body_bold"]))
        elems.append(Spacer(1, 2 * mm))

    # 경쟁사 가격 목록
    competitors = pricing.get("competitors") or []
    for comp in competitors:
        label = _dash(comp.get("label"))
        price = _dash(comp.get("price"))
        note  = _dash(comp.get("note"))
        line  = f"<b>{label}</b>  {price}"
        if note != "-":
            line += f"  ({note})"
        elems.append(Paragraph(line, styles["body"]))

    # 가격 전략 서술
    note_text = _dash(pricing.get("pricing_note"))
    if note_text != "-":
        elems.append(Spacer(1, 2 * mm))
        elems.append(Paragraph(note_text, styles["body"]))

    elems.append(Spacer(1, 2 * mm))
    return elems


def _section4_risks(risks: dict, styles: dict) -> list:
    """4. 리스크/조건"""
    elems: list = [
        Paragraph("4. 리스크 / 조건", styles["section_h"]),
    ]
    for label, key in [
        ("▸ 규제 심사 소요 기간", "approval_timeline"),
        ("▸ 경쟁 강도",           "competition"),
        ("▸ 포뮬러리 등재",       "formulary"),
    ]:
        elems.append(Paragraph(label, styles["sub_h"]))
        elems.append(Paragraph(_dash(risks.get(key)), styles["body"]))
        elems.append(Spacer(1, 1 * mm))
    elems.append(Spacer(1, 2 * mm))
    return elems


def _section5_references(refs: list, sources: list, styles: dict) -> list:
    """5. 근거 및 출처"""
    elems: list = [
        Paragraph("5. 근거 및 출처", styles["section_h"]),
        Paragraph("▸ 5-1. Perplexity 추천 논문", styles["sub_h"]),
    ]

    if refs:
        for i, ref in enumerate(refs[:4], 1):
            title = _dash(ref.get("title"))
            body  = _dash(ref.get("body") or ref.get("reason"))
            url   = _dash(ref.get("url"))
            elems.append(Paragraph(f"<b>No.{i}  {title}</b>", styles["body_bold"]))
            if body != "-":
                elems.append(Paragraph(body, styles["body"]))
            if url != "-":
                elems.append(Paragraph(f"출처: {url}", styles["small"]))
            elems.append(Spacer(1, 1 * mm))
    else:
        elems.append(Paragraph("-", styles["body"]))

    elems.append(Spacer(1, 2 * mm))
    elems.append(Paragraph("▸ 5-2. 사용된 DB/기관", styles["sub_h"]))

    if sources:
        for src in sources:
            elems.append(Paragraph(f"•  {_dash(src)}", styles["bullet"]))
    else:
        elems.append(Paragraph("-", styles["body"]))

    return elems


def generate_p1_pdf(data: dict, output_path: str | Path) -> Path:
    """P1 시장조사 보고서 PDF를 생성하고 output_path에 저장 후 반환."""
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

    elems: list = []
    elems += _header_block(data, styles)
    elems += _section1_macro(data.get("macro") or {}, styles)
    elems += _section2_regulation(data.get("regulation") or {}, styles)
    elems += _section3_pricing(data.get("pricing") or {}, styles)
    elems += _section4_risks(data.get("risks") or {}, styles)
    elems += _section5_references(
        data.get("references") or [],
        data.get("sources") or [],
        styles,
    )

    doc.build(elems)
    return out
