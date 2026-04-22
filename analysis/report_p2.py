"""P2 수출가격전략 보고서 생성기 — SG docx 양식 기준.

입력 스키마 (generate_p2_pdf 함수):
  data = {
    "product_id":   str,
    "trade_name":   str,
    "inn":          str,
    "country":      str,          # e.g. "Poland"
    "country_name": str,          # e.g. "폴란드"
    "currency":     str,          # e.g. "PLN", "SGD"
    "fx_to_usd":    float,        # 현지통화 → USD 환율 (1 현지통화 = X USD)
    "generated_at": str,

    "market_summary": str,        # 섹션1 거시시장 단락

    # 섹션2 기준가
    "base_price_local": float,    # 기준가 (현지통화)
    "base_price_usd":   float,
    "pricing_method":   str,      # 산정방식
    "market_type":      str,      # "공공 / 민간"

    # 섹션3 거래처 참고 가격
    "competitors": [
      {
        "company":     str,
        "product":     str,
        "ingredient":  str,
        "price_local": str,  # e.g. "PLN 95~110 / vial"
        "price_usd":   str,  # e.g. "USD 23~27"
        "source":      str,
      }
    ],

    # 섹션4 가격 시나리오
    "public_data_source": str,    # 데이터소스 주석
    "private_data_source": str,
    "public_scenarios": {
      "low":     {"price_local": float, "price_usd": float, "rationale": str, "fob_formula": str, "fob_usd": float},
      "base":    { ... },
      "premium": { ... },
    },
    "private_scenarios": {
      "low":     { ... },
      "base":    { ... },
      "premium": { ... },
    },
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
    BASE_COLOR, BODY_COLOR, BORDER_COLOR,
    FONT, FONT_BOLD, GRAY, GREEN_SEC,
    LIGHT_BG, LOW_COLOR, NAVY, PREM_COLOR,
    STRIP_BG, WHITE, build_styles,
)

W, H = A4
_MARGIN = 18 * mm
_CONTENT_W = W - 2 * _MARGIN

_LABEL_MAP = {
    "low":     ("저가 진입", LOW_COLOR),
    "base":    ("기 준 가",  BASE_COLOR),
    "premium": ("프리미엄", PREM_COLOR),
}


def _dash(v: Any) -> str:
    if v is None or str(v).strip() in ("", "None", "null"):
        return "-"
    return str(v)


def _fmt_price(local: Any, usd: Any, currency: str) -> str:
    """현지통화 + USD 포맷."""
    parts = []
    if local not in (None, "-", ""):
        try:
            parts.append(f"{currency} {float(local):,.2f}")
        except (ValueError, TypeError):
            parts.append(str(local))
    if usd not in (None, "-", ""):
        try:
            parts.append(f"USD {float(usd):,.2f}")
        except (ValueError, TypeError):
            parts.append(str(usd))
    return "  /  ".join(parts) if parts else "-"


def _section_divider() -> HRFlowable:
    return HRFlowable(width="100%", thickness=0.5, color=BORDER_COLOR, spaceAfter=3)


def _header_block(data: dict, styles: dict) -> list:
    country_name = _dash(data.get("country_name"))
    trade_name   = _dash(data.get("trade_name"))
    inn          = _dash(data.get("inn"))
    gen_date     = _dash(data.get("generated_at"))

    return [
        Paragraph(
            f"{country_name} 수출 가격 전략 보고서 — {trade_name}",
            styles["report_title"],
        ),
        Paragraph(
            f"{inn}  |  {gen_date}",
            styles["report_sub"],
        ),
        _section_divider(),
        Spacer(1, 3 * mm),
    ]


def _section1_market(data: dict, styles: dict) -> list:
    country_name = _dash(data.get("country_name"))
    summary = _dash(data.get("market_summary"))
    return [
        Paragraph(f"1. {country_name} 거시 시장", styles["section_h"]),
        Paragraph(summary, styles["body"]),
        Spacer(1, 2 * mm),
    ]


def _section2_base_price(data: dict, styles: dict) -> list:
    currency   = _dash(data.get("currency"))
    local_price = data.get("base_price_local")
    usd_price   = data.get("base_price_usd")
    method     = _dash(data.get("pricing_method"))
    mkt_type   = _dash(data.get("market_type"))
    trade_name = _dash(data.get("trade_name"))

    rows = [
        ["기준 가격",  _fmt_price(local_price, usd_price, currency)],
        ["산정 방식",  method],
        ["시장 구분",  mkt_type],
    ]
    col_w = [38 * mm, _CONTENT_W - 38 * mm]
    tbl = Table(rows, colWidths=col_w)
    tbl.setStyle(TableStyle([
        ("FONTNAME",      (0, 0), (-1, -1), FONT),
        ("FONTNAME",      (0, 0), (0, -1), FONT_BOLD),
        ("FONTSIZE",      (0, 0), (-1, -1), 9),
        ("TEXTCOLOR",     (0, 0), (0, -1), NAVY),
        ("ROWBACKGROUNDS",(0, 0), (-1, -1), [LIGHT_BG, WHITE]),
        ("GRID",          (0, 0), (-1, -1), 0.3, BORDER_COLOR),
        ("TOPPADDING",    (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
    ]))
    return [
        Paragraph(f"2. {trade_name} 단가 (시장 기준가)", styles["section_h"]),
        tbl,
        Spacer(1, 3 * mm),
    ]


def _section3_competitors(data: dict, styles: dict) -> list:
    comps = data.get("competitors") or []
    elems: list = [Paragraph("3. 거래처 참고 가격", styles["section_h"])]

    if not comps:
        elems.append(Paragraph("-", styles["body"]))
        elems.append(Spacer(1, 2 * mm))
        return elems

    header = ["업체명", "제품명", "성분·함량", "현지 시장가", "USD 환산", "출처"]
    rows = [header]
    for c in comps:
        rows.append([
            _dash(c.get("company"))[:20],
            _dash(c.get("product"))[:20],
            _dash(c.get("ingredient"))[:24],
            _dash(c.get("price_local"))[:18],
            _dash(c.get("price_usd"))[:14],
            _dash(c.get("source"))[:20],
        ])

    col_w = [30*mm, 28*mm, 34*mm, 30*mm, 22*mm, 30*mm]
    tbl = Table(rows, colWidths=col_w, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR",     (0, 0), (-1, 0), WHITE),
        ("FONTNAME",      (0, 0), (-1, 0), FONT_BOLD),
        ("FONTNAME",      (0, 1), (-1, -1), FONT),
        ("FONTSIZE",      (0, 0), (-1, -1), 8),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [LIGHT_BG, WHITE]),
        ("GRID",          (0, 0), (-1, -1), 0.3, BORDER_COLOR),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elems += [tbl, Spacer(1, 3 * mm)]
    return elems


def _scenario_block(
    label: str,
    color: Any,
    scenario: dict,
    currency: str,
    styles: dict,
) -> list:
    """저가진입 / 기준가 / 프리미엄 블록."""
    local_p = scenario.get("price_local")
    usd_p   = scenario.get("price_usd")
    ratio   = scenario.get("rationale") or "-"
    formula = scenario.get("fob_formula") or "-"
    fob_usd = scenario.get("fob_usd")

    price_str = _fmt_price(local_p, usd_p, currency)
    fob_str   = f"≈ USD {float(fob_usd):.2f}" if fob_usd else ""

    # 시나리오 헤더 (색상 상자처럼)
    from reportlab.platypus import KeepTogether
    from reportlab.lib import colors as _c

    header_row = [[f"[{label}]  {price_str}"]]
    hdr_tbl = Table(header_row, colWidths=[_CONTENT_W])
    hdr_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), color),
        ("TEXTCOLOR",  (0, 0), (-1, -1), WHITE),
        ("FONTNAME",   (0, 0), (-1, -1), FONT_BOLD),
        ("FONTSIZE",   (0, 0), (-1, -1), 9.5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 8),
    ]))

    elems: list = [hdr_tbl, Spacer(1, 1 * mm)]

    # 근거
    elems.append(Paragraph(f"<b>근거</b>  {ratio}", styles["body"]))

    # FOB 역산식
    fob_line = f"<b>FOB 수출가 역산식</b>  {formula}"
    if fob_str:
        fob_line += f"  <b>{fob_str}</b>"
    elems.append(Paragraph(fob_line, styles["body"]))
    elems.append(Spacer(1, 2 * mm))
    return elems


def _section4_scenarios(data: dict, styles: dict) -> list:
    currency = _dash(data.get("currency"))
    pub_src  = _dash(data.get("public_data_source"))
    prv_src  = _dash(data.get("private_data_source"))
    pub_sc   = data.get("public_scenarios") or {}
    prv_sc   = data.get("private_scenarios") or {}

    elems: list = [Paragraph("4. 가격 시나리오", styles["section_h"])]

    # 4-1 공공시장
    elems.append(Paragraph(
        f"▸ 4-1. 공공 시장  (데이터 소스: {pub_src})",
        styles["sub_h"],
    ))
    for key in ("low", "base", "premium"):
        label, color = _LABEL_MAP[key]
        sc = pub_sc.get(key) or {}
        elems += _scenario_block(label, color, sc, currency, styles)

    # 4-2 민간시장
    elems.append(Paragraph(
        f"▸ 4-2. 민간 시장  (데이터 소스: {prv_src})",
        styles["sub_h"],
    ))
    for key in ("low", "base", "premium"):
        label, color = _LABEL_MAP[key]
        sc = prv_sc.get(key) or {}
        elems += _scenario_block(label, color, sc, currency, styles)

    # 면책 문구
    elems.append(Paragraph(
        "※ 본 산출 결과는 AI 분석에 기반한 추정치이므로, "
        "최종 의사결정 전 반드시 담당자의 검토 및 확인이 필요합니다.",
        styles["disclaimer"],
    ))
    return elems


def generate_p2_pdf(data: dict, output_path: str | Path) -> Path:
    """P2 수출가격전략 보고서 PDF 생성."""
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
    elems += _section1_market(data, styles)
    elems += _section2_base_price(data, styles)
    elems += _section3_competitors(data, styles)
    elems += _section4_scenarios(data, styles)

    doc.build(elems)
    return out
