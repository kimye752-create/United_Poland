"""공통 ReportLab 스타일 — SG 양식 기준.

색상 / 폰트 / 스타일 상수를 모든 보고서 생성기에서 임포트해 사용.
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# ── 폰트 등록 ──────────────────────────────────────────────────────────────────
_FONT_DIR = Path(__file__).resolve().parents[1] / "fonts"
_FONT_REG_FILE  = _FONT_DIR / "NanumGothic.ttf"
_FONT_BOLD_FILE = _FONT_DIR / "NanumGothicBold.ttf"


def register_fonts() -> tuple[str, str]:
    """나눔고딕 등록. 파일 없으면 Helvetica 폴백."""
    if _FONT_REG_FILE.is_file() and _FONT_BOLD_FILE.is_file():
        try:
            pdfmetrics.registerFont(TTFont("KR",      str(_FONT_REG_FILE)))
            pdfmetrics.registerFont(TTFont("KR-Bold", str(_FONT_BOLD_FILE)))
            return "KR", "KR-Bold"
        except Exception:
            pass
    return "Helvetica", "Helvetica-Bold"


FONT, FONT_BOLD = register_fonts()

# ── 색상 (SG docx 양식 기준) ────────────────────────────────────────────────────
#   제목/섹션:   #1B3A6B  (navy)
#   본문:        #1A1A1A  (near-black)
#   서브헤더:    #888888  (gray)
#   회사명:      #444444  (dark-gray)
#   배경 옅은색: #F2F6FB  (light blue)
#   배경 중간색: #E8EFF8  (section strip)
#   공공 강조:   #1B3A6B
#   민간 강조:   #2E7D32
#   시나리오 저가: #1565C0
#   시나리오 기준: #1B3A6B
#   시나리오 프리미엄: #6A1B9A

NAVY        = colors.HexColor("#1B3A6B")
BODY_COLOR  = colors.HexColor("#1A1A1A")
GRAY        = colors.HexColor("#888888")
DARK_GRAY   = colors.HexColor("#444444")  # 회사명 등 중간 톤
LIGHT_BG    = colors.HexColor("#F2F6FB")
STRIP_BG    = colors.HexColor("#E8EFF8")
GREEN_SEC   = colors.HexColor("#2E7D32")
LOW_COLOR   = colors.HexColor("#1565C0")
BASE_COLOR  = colors.HexColor("#1B3A6B")
PREM_COLOR  = colors.HexColor("#6A1B9A")
WHITE       = colors.white
BORDER_COLOR = colors.HexColor("#CCDDEE")

# ── 공통 스타일 빌더 ──────────────────────────────────────────────────────────
def build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()

    def s(name: str, **kw) -> ParagraphStyle:
        kw.setdefault("fontName", FONT)
        return ParagraphStyle(name, parent=base["Normal"], **kw)

    return {
        # ── 보고서 헤더 ──────────────────────────────────────────────────────
        "report_title": s(
            "report_title",
            fontSize=14, leading=20, textColor=NAVY,
            fontName=FONT_BOLD, spaceAfter=1,
        ),
        "report_sub": s(
            "report_sub",
            fontSize=8.5, leading=13, textColor=GRAY, spaceAfter=4,
        ),
        # ── 섹션 번호 제목 ───────────────────────────────────────────────────
        "section_h": s(
            "section_h",
            fontSize=11.5, leading=17, textColor=NAVY,
            fontName=FONT_BOLD, spaceBefore=10, spaceAfter=3,
        ),
        # ── 소제목 (▸ 스타일) ────────────────────────────────────────────────
        "sub_h": s(
            "sub_h",
            fontSize=10, leading=15, textColor=NAVY,
            fontName=FONT_BOLD, spaceBefore=6, spaceAfter=2,
        ),
        # ── 본문 ─────────────────────────────────────────────────────────────
        "body": s(
            "body",
            fontSize=9, leading=14, textColor=BODY_COLOR, spaceAfter=2,
        ),
        # ── 굵은 본문 ─────────────────────────────────────────────────────────
        "body_bold": s(
            "body_bold",
            fontSize=9, leading=14, textColor=BODY_COLOR,
            fontName=FONT_BOLD, spaceAfter=2,
        ),
        # ── 서브 (출처, 주석 등) ──────────────────────────────────────────────
        "small": s(
            "small",
            fontSize=8, leading=12, textColor=GRAY, spaceAfter=1,
        ),
        # ── 불릿 아이템 ───────────────────────────────────────────────────────
        "bullet": s(
            "bullet",
            fontSize=9, leading=14, textColor=BODY_COLOR,
            leftIndent=10, spaceAfter=1,
        ),
        # ── 시나리오 가격 큰 숫자 ─────────────────────────────────────────────
        "price_big": s(
            "price_big",
            fontSize=13, leading=18, textColor=NAVY,
            fontName=FONT_BOLD, spaceAfter=1,
        ),
        # ── 표지 제목 ─────────────────────────────────────────────────────────
        "cover_main": s(
            "cover_main",
            fontSize=28, leading=38, textColor=BODY_COLOR,
            fontName=FONT_BOLD, spaceAfter=6,
        ),
        "cover_company": s(
            "cover_company",
            fontSize=18, leading=26, textColor=DARK_GRAY, spaceAfter=4,
        ),
        "cover_date": s(
            "cover_date",
            fontSize=12, leading=18, textColor=GRAY, spaceAfter=8,
        ),
        "cover_toc": s(
            "cover_toc",
            fontSize=14, leading=22, textColor=DARK_GRAY, spaceAfter=2,
        ),
        # ── 면책 문구 ─────────────────────────────────────────────────────────
        "disclaimer": s(
            "disclaimer",
            fontSize=8, leading=12, textColor=GRAY,
            spaceBefore=8, spaceAfter=4,
        ),
    }
