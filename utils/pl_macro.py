"""폴란드 거시지표 — 정적 기본값 + Supabase 동적 조회.

Supabase에 데이터가 없으면 KOTRA / IMF / IQVIA 2024 기준 정적 값으로 폴백.
"""
from __future__ import annotations

from typing import Any

# 폴백용 정적 값
_STATIC_MACRO: list[dict] = [
    {"label": "1인당 GDP",        "value": "$21,300",   "sub": "2024  ·  IMF"},
    {"label": "인구",              "value": "3,800만 명", "sub": "2024  ·  GUS"},
    {"label": "의약품 시장 규모",   "value": "$100억",     "sub": "2024  ·  IQVIA"},
    {"label": "의약품 수입 의존도", "value": "~70%",       "sub": "2024  ·  KOTRA"},
]

_cache: list[dict] | None = None


def get_pl_macro() -> list[dict[str, Any]]:
    """Supabase에서 폴란드 거시지표 조회. 실패 시 정적 폴백."""
    global _cache
    if _cache is not None:
        return _cache

    try:
        from utils.db import get_client
        sb = get_client()
        pop_row = (
            sb.table("sg_world_population")
            .select("population,year")
            .eq("country_code", "POL")
            .order("year", desc=True)
            .limit(1)
            .execute()
            .data
        )
        result = list(_STATIC_MACRO)
        if pop_row:
            p = pop_row[0]
            result[1] = {
                "label": "인구",
                "value": f"{p['population']:,}명",
                "sub": f"{p['year']}  ·  World Bank",
            }
        _cache = result
        return result
    except Exception:
        return _STATIC_MACRO
