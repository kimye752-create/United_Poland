"""대시보드에 표시할 우루과이(UY) 소스 라벨 (한국어)."""

from __future__ import annotations

from typing import Any, TypedDict


class SiteDef(TypedDict):
    id: str
    name: str
    hint: str
    domain: str


DASHBOARD_SITES: tuple[SiteDef, ...] = (
    {
        "id": "sice",
        "name": "SICE · 국가조달시스템",
        "hint": "ARCE 우루과이 공공조달 낙찰가 (Adjudicaciones — ASSE/MSP 타깃, Playwright)",
        "domain": "comprasestatales.gub.uy",
    },
    {
        "id": "farmashop",
        "name": "Farmashop · 소매 약국 (최대 체인)",
        "hint": "일반 정가 vs Farmacard 할인가 DOM 분리 수집 (Playwright)",
        "domain": "tienda.farmashop.com.uy",
    },
    {
        "id": "farmauy",
        "name": "Farma.uy · 종합 온라인 약국",
        "hint": "INN 쿼리 스트링 타기팅 (?q=inn) — 재고상태 포함 (정적 HTML)",
        "domain": "farma.uy",
    },
    {
        "id": "sanroque",
        "name": "San Roque · H&B 대형 체인",
        "hint": "카테고리 ID 직접 타기팅 — 전체 스파이더링 금지 (정적 HTML)",
        "domain": "sanroque.com.uy",
    },
    {
        "id": "rex",
        "name": "Farmacia Rex · 독립 약국",
        "hint": "경량 httpx+BS4 수집 — 가격·할인율(Estás Ahorrando) 파싱 (정적 HTML)",
        "domain": "farmaciarex.uy",
    },
)


def initial_site_states() -> dict[str, dict[str, Any]]:
    return {
        s["id"]: {
            "status": "pending",
            "message": "아직 시작 전이에요",
            "ts": 0.0,
        }
        for s in DASHBOARD_SITES
    }
