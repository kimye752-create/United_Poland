"""최종 보고서 병합기 — 표지 + P2 + P1 + P3 순서.

pypdf로 PDF 파일들을 병합. 각 개별 보고서가 이미 생성된 상태에서 호출.
"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfWriter, PdfReader


def merge_final_report(
    cover_pdf: str | Path,
    p2_pdf: str | Path,
    p1_pdf: str | Path,
    p3_pdf: str | Path,
    output_path: str | Path,
) -> Path:
    """표지 + P2(가격전략) + P1(시장조사) + P3(바이어) 순서로 병합.

    Args:
        cover_pdf:   표지 PDF 경로
        p2_pdf:      수출가격전략 PDF
        p1_pdf:      시장조사 PDF
        p3_pdf:      바이어리스트 PDF
        output_path: 출력 경로

    Returns:
        output_path (Path)
    """
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    writer = PdfWriter()

    for pdf_path in (cover_pdf, p2_pdf, p1_pdf, p3_pdf):
        p = Path(pdf_path)
        if not p.is_file():
            raise FileNotFoundError(f"PDF not found: {p}")
        reader = PdfReader(str(p))
        for page in reader.pages:
            writer.add_page(page)

    with open(out, "wb") as f:
        writer.write(f)

    return out


def build_final_report(
    run_id: str,
    product_key: str,
    reports_dir: str | Path,
    output_path: str | Path | None = None,
) -> Path:
    """run_id 기반으로 reports_dir에서 각 PDF를 찾아 최종 보고서 생성.

    파일 명명 규칙:
      cover:   {reports_dir}/cover_{product_key}_{run_id}.pdf
      p2:      {reports_dir}/p2_{product_key}_{run_id}.pdf
      p3:      {reports_dir}/p3_{product_key}_{run_id}.pdf
      p1:      {reports_dir}/p1_{product_key}_{run_id}.pdf
      최종:    {reports_dir}/final_{product_key}_{run_id}.pdf
    """
    d = Path(reports_dir)
    cover = d / f"cover_{product_key}_{run_id}.pdf"
    p2    = d / f"p2_{product_key}_{run_id}.pdf"
    p3    = d / f"p3_{product_key}_{run_id}.pdf"
    p1    = d / f"p1_{product_key}_{run_id}.pdf"
    out   = Path(output_path) if output_path else d / f"final_{product_key}_{run_id}.pdf"

    return merge_final_report(cover, p2, p1, p3, out)
