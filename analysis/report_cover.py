"""보고서 표지 생성기 — SG docx 양식 기준.

SG_00_표지.docx 구조:
  - [국가] 진출 전략 보고서  (28pt bold #1A1A1A)
  - 한국유나이티드제약        (18pt #444444)
  - 날짜                     (12pt #888888)
  - 수출가격 전략 - 바이어 후보 리스트 - 시장분석  (14pt #444444)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from analysis.report_styles import (
    BORDER_COLOR, FONT, FONT_BOLD, GRAY,
    NAVY, DARK_GRAY, WHITE, build_styles,
)

W, H = A4
_MARGIN = 25 * mm


def generate_cover_pdf(
    country_name: str,
    generated_at: str,
    output_path: str | Path,
    company_name: str = "한국유나이티드제약",
    toc_line: str = "수출가격 전략  ·  바이어 후보 리스트  ·  시장분석",
) -> Path:
    """표지 PDF 생성.

    Args:
        country_name:  e.g. "폴란드" → "폴란드 진출 전략 보고서"
        generated_at:  e.g. "2026-04-22"
        output_path:   저장 경로
        company_name:  회사명 (기본: 한국유나이티드제약)
        toc_line:      목차 줄 (기본: 수출가격 전략 · 바이어 후보 리스트 · 시장분석)
    """
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    styles = build_styles()
    doc = SimpleDocTemplate(
        str(out),
        pagesize=A4,
        leftMargin=_MARGIN,
        rightMargin=_MARGIN,
        topMargin=_MARGIN,
        bottomMargin=_MARGIN,
    )

    # 세로 중앙 배치를 위해 상단 여백 추가
    page_content_h = H - 2 * _MARGIN
    top_spacer = page_content_h * 0.28  # 위에서 약 28% 지점

    elems: list = [
        Spacer(1, top_spacer),
        Paragraph(f"{country_name} 진출 전략 보고서", styles["cover_main"]),
        Spacer(1, 8 * mm),
        Paragraph(company_name, styles["cover_company"]),
        Spacer(1, 4 * mm),
        Paragraph(generated_at, styles["cover_date"]),
        Spacer(1, 10 * mm),
        HRFlowable(width="100%", thickness=1.5, color=NAVY, spaceAfter=6),
        Spacer(1, 4 * mm),
        Paragraph(toc_line, styles["cover_toc"]),
    ]

    doc.build(elems)
    return out
