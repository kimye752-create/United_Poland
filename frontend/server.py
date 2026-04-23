"""분석 대시보드 서버: SSE 실시간 로그 + 분석/보고서 API."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=True)
except ImportError:
    pass

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from frontend.dashboard_sites import DASHBOARD_SITES

STATIC = Path(__file__).resolve().parent / "static"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

_state: dict[str, Any] = {
    "events": [],
    "lock": None,
}


@asynccontextmanager
async def _lifespan(app: FastAPI):
    _state["lock"] = asyncio.Lock()
    yield


app = FastAPI(title="Poland Analysis Dashboard", version="3.0.0", lifespan=_lifespan)

import os as _os
_cors_origins = _os.environ.get("CORS_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _emit(event: dict[str, Any]) -> None:
    payload = {**event, "ts": time.time()}
    lock = _state["lock"]
    if lock is None:
        return
    async with lock:
        _state["events"].append(payload)
        if len(_state["events"]) > 500:
            _state["events"] = _state["events"][-400:]


# ── API 키 런타임 설정 ────────────────────────────────────────────────────────

class ApiKeysBody(BaseModel):
    perplexity_api_key: str = ""
    anthropic_api_key:  str = ""


@app.post("/api/settings/keys")
async def set_api_keys(body: ApiKeysBody) -> JSONResponse:
    """프론트엔드에서 API 키를 런타임에 설정 (프로세스 환경변수 갱신)."""
    import os
    updated: list[str] = []
    if body.perplexity_api_key.strip():
        os.environ["PERPLEXITY_API_KEY"] = body.perplexity_api_key.strip()
        updated.append("PERPLEXITY_API_KEY")
    if body.anthropic_api_key.strip():
        os.environ["ANTHROPIC_API_KEY"] = body.anthropic_api_key.strip()
        updated.append("ANTHROPIC_API_KEY")
    return JSONResponse({"ok": True, "updated": updated})


@app.get("/api/settings/keys/status")
async def get_keys_status() -> JSONResponse:
    """현재 API 키 설정 여부 확인 (값은 노출하지 않음)."""
    import os
    return JSONResponse({
        "perplexity": bool(os.environ.get("PERPLEXITY_API_KEY", "").strip()),
        "anthropic":  bool(os.environ.get("ANTHROPIC_API_KEY", "").strip()),
    })


# ── 분석 ──────────────────────────────────────────────────────────────────────

_analysis_cache: dict[str, Any] = {"result": None, "running": False}


class AnalyzeBody(BaseModel):
    use_perplexity: bool = True
    force_refresh: bool = False


@app.post("/api/analyze")
async def trigger_analyze(body: AnalyzeBody | None = None) -> JSONResponse:
    """8품목 수출 적합성 분석 실행 (Claude API + Perplexity 보조)."""
    req = body if body is not None else AnalyzeBody()
    if _analysis_cache["running"]:
        raise HTTPException(status_code=409, detail="분석이 이미 실행 중입니다.")
    if _analysis_cache["result"] and not req.force_refresh:
        return JSONResponse({"ok": True, "message": "캐시된 분석 결과 사용. force_refresh=true로 재실행."})

    async def _run() -> None:
        _analysis_cache["running"] = True
        try:
            from analysis.pl_export_analyzer import analyze_product as _pl_analyze
            from analysis.perplexity_references import fetch_all_references

            async def analyze_all(use_perplexity: bool = True):
                import asyncio as _asyncio
                from analysis.pl_export_analyzer import _PL_PRODUCT_META
                tasks = [
                    _pl_analyze(pid, None)
                    for pid in _PL_PRODUCT_META
                ]
                return list(await _asyncio.gather(*tasks))

            results = await analyze_all(use_perplexity=req.use_perplexity)
            pids = [r["product_id"] for r in results]
            refs = await fetch_all_references(pids)
            for r in results:
                r["references"] = refs.get(r["product_id"], [])
            _analysis_cache["result"] = results
        finally:
            _analysis_cache["running"] = False

    asyncio.create_task(_run())
    return JSONResponse({"ok": True, "message": "분석을 백그라운드에서 시작했습니다."})


@app.get("/api/analyze/result")
async def analyze_result() -> JSONResponse:
    if _analysis_cache["running"]:
        return JSONResponse({"status": "running"}, status_code=202)
    if not _analysis_cache["result"]:
        raise HTTPException(status_code=404, detail="분석 결과 없음. POST /api/analyze 먼저 실행")
    return JSONResponse({
        "status": "done",
        "count": len(_analysis_cache["result"]),
        "results": _analysis_cache["result"],
    })


@app.get("/api/analyze/status")
async def analyze_status() -> dict[str, Any]:
    return {
        "running": _analysis_cache["running"],
        "has_result": _analysis_cache["result"] is not None,
        "product_count": len(_analysis_cache["result"]) if _analysis_cache["result"] else 0,
    }


# ── 시장 신호 · 뉴스 (Perplexity) ─────────────────────────────────────────────

_news_cache: dict[str, Any] = {"data": None, "ts": 0.0}
_NEWS_TTL = 1800  # 30분 캐시


def _parse_perplexity_news_items(raw_text: str) -> list[dict[str, str]]:
    """Perplexity 텍스트 응답에서 뉴스 배열(JSON) 파싱."""
    import re

    text = (raw_text or "").strip()
    if not text:
        return []

    candidates: list[str] = [text]
    m = re.search(r"\[\s*\{.*\}\s*\]", text, flags=re.S)
    if m:
        candidates.append(m.group(0))

    for cand in candidates:
        try:
            parsed = json.loads(cand)
        except Exception:
            continue
        if not isinstance(parsed, list):
            continue
        items: list[dict[str, str]] = []
        for row in parsed[:6]:
            if not isinstance(row, dict):
                continue
            title = str(row.get("title", "") or "").strip()
            if not title:
                continue
            items.append(
                {
                    "title": title,
                    "source": str(row.get("source", "") or "").strip(),
                    "date": str(row.get("date", "") or "").strip(),
                    "link": str(row.get("link", "") or "").strip(),
                }
            )
        if items:
            return items
    return []


@app.get("/api/news")
async def api_news() -> JSONResponse:
    """Perplexity 기반 폴란드 제약 시장 뉴스 (30분 캐시)."""
    import time as _time
    import os
    import httpx

    if _news_cache["data"] and _time.time() - _news_cache["ts"] < _NEWS_TTL:
        return JSONResponse(_news_cache["data"])

    px_key = os.environ.get("PERPLEXITY_API_KEY", "").strip()
    if not px_key:
        return JSONResponse({"ok": False, "error": "PERPLEXITY_API_KEY 미설정", "items": []})

    try:
        payload = {
            "model": "sonar-pro",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a Poland pharmaceutical market analyst. "
                        "Return ONLY a JSON array with up to 6 recent news items. "
                        "All 'title' values MUST be written in Korean (한국어). "
                        "Translate any English or Polish titles into natural Korean."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Find the latest Poland pharmaceutical market, regulatory, and drug import news. "
                        "Return a strict JSON array. Each item must have keys: "
                        "title (Korean translation required), source, date, link. "
                        "Translate all titles to Korean. Do not use English titles."
                    ),
                },
            ],
            "max_tokens": 900,
            "temperature": 0.2,
        }
        headers = {
            "Authorization": f"Bearer {px_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.perplexity.ai/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            raw = resp.json()

        content = str(
            raw.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
        )
        items = _parse_perplexity_news_items(content)
        if not items:
            return JSONResponse({"ok": False, "error": "Perplexity 응답 파싱 실패", "items": []})

        data = {"ok": True, "items": items}
        _news_cache["data"] = data
        _news_cache["ts"]   = _time.time()
        return JSONResponse(data)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)[:120], "items": []})


# ── 거시지표 ──────────────────────────────────────────────────────────────────

def _pl_macro_payload() -> dict[str, Any]:
    from utils.pl_macro import get_pl_macro
    rows = get_pl_macro()
    by_label = {str(r.get("label", "")): r for r in rows}

    def pick(label: str, fallback_value: str, fallback_source: str) -> tuple[str, str]:
        row = by_label.get(label) or {}
        return str(row.get("value") or fallback_value), str(row.get("sub") or fallback_source)

    gdp, gdp_src = pick("1인당 GDP", "$21,300", "2024 · IMF")
    pop, pop_src = pick("인구", "3,800만 명", "2024 · GUS")
    pharma, pharma_src = pick("의약품 시장 규모", "$100억", "2024 · IQVIA")
    imports, imports_src = pick("의약품 수입 의존도", "~70%", "2024 · KOTRA")
    pop_digits = "".join(ch for ch in pop if ch.isdigit())
    if len(pop_digits) >= 7:
        pop = f"{round(int(pop_digits) / 10000):,}만 명"
    if "억" in pharma:
        pharma = "$10.0B"
    return {
        "gdp_per_capita": gdp,
        "gdp_source": gdp_src,
        "population": pop,
        "pop_source": pop_src,
        "pharma_market": pharma,
        "pharma_source": pharma_src,
        "real_growth": "3.0%",
        "growth_source": "2024 · IMF",
        "import_dep": imports,
        "import_source": imports_src,
    }


@app.get("/api/macro")
async def api_macro() -> JSONResponse:
    return JSONResponse(_pl_macro_payload())


@app.get("/api/preview/stats")
async def preview_stats() -> JSONResponse:
    macro = _pl_macro_payload()
    return JSONResponse({
        "gdp": {"value": macro["gdp_per_capita"], "source": macro["gdp_source"]},
        "population": {"value": macro["population"], "source": macro["pop_source"]},
        "pharma_market": {"value": macro["pharma_market"], "source": macro["pharma_source"]},
        "import_dep": {"value": macro["import_dep"], "source": macro["import_source"]},
    })


# ── 환율 (yfinance PLN/KRW) ───────────────────────────────────────────────────

_exchange_cache: dict[str, Any] = {"data": None, "ts": 0.0}
_EXCHANGE_TTL_SEC = 0.0


@app.get("/api/exchange")
async def api_exchange() -> JSONResponse:
    """PLN/KRW 실시간 환율 (yfinance). 짧은 캐시로 준실시간 제공."""
    import time as _time

    if _exchange_cache["data"] and _time.time() - _exchange_cache["ts"] < _EXCHANGE_TTL_SEC:
        return JSONResponse(_exchange_cache["data"])

    def _fetch() -> dict[str, Any]:
        import yfinance as yf  # type: ignore[import]
        pln_krw = float(yf.Ticker("PLNKRW=X").fast_info.last_price)
        usd_krw = float(yf.Ticker("USDKRW=X").fast_info.last_price)
        pln_usd = float(yf.Ticker("PLNUSD=X").fast_info.last_price)
        eur_pln = float(yf.Ticker("EURPLN=X").fast_info.last_price)
        return {
            "pln_krw": round(pln_krw, 2),
            "usd_krw": round(usd_krw, 2),
            "pln_usd": round(pln_usd, 4),
            "eur_pln": round(eur_pln, 4),
            "usd_pln": round(1 / pln_usd, 4) if pln_usd else 4.10,
            "source": "Yahoo Finance",
            "fetched_at": _time.time(),
            "ok": True,
        }

    try:
        loop = asyncio.get_event_loop()
        data = await loop.run_in_executor(None, _fetch)
        _exchange_cache["data"] = data
        _exchange_cache["ts"]   = _time.time()
        return JSONResponse(data)
    except Exception as exc:
        fallback: dict[str, Any] = {
            "pln_krw": 340.0,
            "usd_krw": 1393.0,
            "pln_usd": 0.244,
            "eur_pln": 4.25,
            "usd_pln": 4.10,
            "source": "폴백 (Yahoo Finance 연결 실패)",
            "fetched_at": _time.time(),
            "ok": False,
            "error": str(exc),
        }
        return JSONResponse(fallback)


# ── 단일 품목 파이프라인 (분석 + 논문 + PDF) ──────────────────────────────────

_pipeline_tasks: dict[str, dict[str, Any]] = {}


async def _run_pipeline_for_product(product_key: str) -> None:
    task = _pipeline_tasks[product_key]
    try:
        is_pl = product_key.startswith("PL_")

        # 0. DB 조회 (Supabase)
        task.update({"step": "db_load", "step_label": "Supabase 데이터 로드 중…"})
        await _emit({"phase": "pipeline", "message": f"{product_key} — DB 조회 중", "level": "info"})

        from utils.db import fetch_kup_products
        _country = "PL" if is_pl else ("UY" if product_key.startswith("UY_") else "SG")
        kup_rows = await asyncio.to_thread(fetch_kup_products, _country)
        db_row = next((r for r in kup_rows if r.get("product_id") == product_key), None)

        if db_row is None:
            await _emit({"phase": "pipeline", "message": f"DB에서 품목 미발견: {product_key}", "level": "warn"})

        # 1. Claude 분석
        task.update({"step": "analyze", "step_label": "Claude 분석 중…"})
        await _emit({"phase": "pipeline", "message": f"{product_key} — 분석 시작", "level": "info"})

        if is_pl:
            from analysis.pl_export_analyzer import analyze_product
        else:
            from analysis.sg_export_analyzer import analyze_product
        result = await analyze_product(product_key, db_row)
        task["result"] = result
        verdict = result.get("verdict") or "미분석"
        await _emit({"phase": "pipeline", "message": f"분석 완료 — {verdict}", "level": "success"})

        # 2. Perplexity 논문
        task.update({"step": "refs", "step_label": "논문 검색 중…"})
        from analysis.perplexity_references import fetch_references
        refs = await fetch_references(product_key)
        task["refs"] = refs
        if refs:
            await _emit({"phase": "pipeline", "message": f"논문 {len(refs)}건 검색 완료", "level": "success"})

        # 3. PDF 보고서 (in-process 생성 — subprocess 의존성 제거)
        task.update({"step": "report", "step_label": "PDF 생성 중…"})
        await _emit({"phase": "pipeline", "message": "PDF 보고서 생성 중…", "level": "info"})

        from datetime import datetime, timezone as _tz

        _ts = datetime.now(_tz.utc).strftime("%Y%m%d_%H%M%S")
        _reports_dir = ROOT / "reports"
        _reports_dir.mkdir(parents=True, exist_ok=True)

        if is_pl:
            from analysis.report_p1 import generate_p1_pdf

            inn = (db_row or {}).get("inn_name") or (db_row or {}).get("inn_label", result.get("inn", ""))
            hs_code = (db_row or {}).get("hs_code", "3004.90")
            trade = (db_row or {}).get("trade_name") or result.get("trade_name", product_key)
            kf = result.get("key_factors") or {}
            p1_data = {
                "product_id": product_key,
                "trade_name": trade,
                "inn": inn,
                "hs_code": hs_code,
                "country": "Poland",
                "country_name": "폴란드",
                "generated_at": datetime.now(_tz.utc).strftime("%Y-%m-%d"),
                "macro": {
                    "population": kf.get("population", "-"),
                    "gdp_per_capita": kf.get("gdp_per_capita", "-"),
                    "pharma_market": kf.get("pharma_market_size", "-"),
                    "health_expenditure": kf.get("health_expenditure", "-"),
                    "disease_prevalence": kf.get("disease_prevalence", "-"),
                    "target_market_size": kf.get("target_market_size", "-"),
                    "summary": kf.get("macro_summary") or result.get("rationale", "-"),
                },
                "regulation": {
                    "registration_status": kf.get("registration_status", "-"),
                    "entry_channel": kf.get("entry_channel", "-"),
                    "tariff": kf.get("tariff", "-"),
                },
                "pricing": {
                    "reference_price": kf.get("reference_price", "-"),
                    "competitors": kf.get("competitor_prices") or [],
                    "pricing_note": kf.get("pricing_note", "-"),
                },
                "risks": {
                    "approval_timeline": kf.get("approval_timeline", "-"),
                    "competition": kf.get("competition", "-"),
                    "formulary": kf.get("formulary", "-"),
                },
                "references": refs,
                "sources": kf.get("sources") or result.get("sources") or [],
            }
            _pdf_name = f"p1_{product_key}_{_ts}.pdf"
            _pdf_path = _reports_dir / _pdf_name
            await asyncio.to_thread(generate_p1_pdf, p1_data, _pdf_path)
        else:
            from report_generator import build_report, render_pdf
            _refs_map = {product_key: refs}
            _report = await asyncio.to_thread(
                lambda: build_report(
                    kup_rows,
                    datetime.now(_tz.utc).isoformat(),
                    [result],
                    references=_refs_map,
                )
            )
            _prefix = "uy_report" if product_key.startswith("UY_") else "sg_report"
            _pdf_name = f"{_prefix}_{product_key}_{_ts}.pdf"
            _pdf_path = _reports_dir / _pdf_name
            await asyncio.to_thread(render_pdf, _report, _pdf_path)

        task["pdf"] = _pdf_name
        task.update({"status": "done", "step": "done", "step_label": "완료"})
        await _emit({"phase": "pipeline", "message": "파이프라인 완료", "level": "success"})

    except Exception as exc:
        task.update({"status": "error", "step": "error", "step_label": str(exc)})
        await _emit({"phase": "pipeline", "message": f"오류: {exc}", "level": "error"})


# ── 신약(커스텀) 파이프라인 ────────────────────────────────────────────────────
# 주의: 리터럴 경로("/api/pipeline/custom/...")는 반드시 {product_key} 라우트보다 먼저 선언

_custom_task: dict[str, Any] = {}


class CustomDrugBody(BaseModel):
    trade_name: str
    inn: str
    dosage_form: str = ""


async def _run_custom_pipeline(trade_name: str, inn: str, dosage_form: str) -> None:
    global _custom_task
    try:
        # Step 1: Claude 분석
        _custom_task.update({"step": "analyze", "step_label": "Claude 분석 중…"})
        from analysis.sg_export_analyzer import analyze_custom_product
        result = await analyze_custom_product(trade_name, inn, dosage_form)
        _custom_task["result"] = result

        # Step 2: Perplexity 논문
        _custom_task.update({"step": "refs", "step_label": "논문 검색 중…"})
        from analysis.perplexity_references import fetch_references_for_custom
        refs = await fetch_references_for_custom(trade_name, inn)
        _custom_task["refs"] = refs

        # Step 3: PDF 보고서 (in-process)
        _custom_task.update({"step": "report", "step_label": "PDF 생성 중…"})
        from datetime import datetime, timezone as _tz2
        from report_generator import build_report, render_pdf
        from utils.db import fetch_kup_products

        _ts2 = datetime.now(_tz2.utc).strftime("%Y%m%d_%H%M%S")
        _reports_dir2 = ROOT / "reports"
        _reports_dir2.mkdir(parents=True, exist_ok=True)

        _products_db2 = await asyncio.to_thread(fetch_kup_products, "SG")
        _refs_map2 = {"custom": refs}
        _report2 = await asyncio.to_thread(
            lambda: build_report(
                _products_db2,
                datetime.now(_tz2.utc).isoformat(),
                [result],
                references=_refs_map2,
            )
        )
        _pdf_name2 = f"sg_report_custom_{_ts2}.pdf"
        _pdf_path2 = _reports_dir2 / _pdf_name2
        await asyncio.to_thread(render_pdf, _report2, _pdf_path2)

        _custom_task["pdf"] = _pdf_name2
        _custom_task.update({"status": "done", "step": "done", "step_label": "완료"})

    except Exception as exc:
        _custom_task.update({"status": "error", "step": "error", "step_label": str(exc)})


@app.post("/api/pipeline/custom")
async def trigger_custom_pipeline(body: CustomDrugBody) -> JSONResponse:
    global _custom_task
    if _custom_task.get("status") == "running":
        raise HTTPException(status_code=409, detail="신약 분석이 이미 실행 중입니다.")
    _custom_task = {
        "status": "running", "step": "analyze", "step_label": "시작 중…",
        "result": None, "refs": [], "pdf": None,
    }
    asyncio.create_task(_run_custom_pipeline(body.trade_name, body.inn, body.dosage_form))
    return JSONResponse({"ok": True})


@app.get("/api/pipeline/custom/status")
async def custom_pipeline_status() -> JSONResponse:
    if not _custom_task:
        return JSONResponse({"status": "idle"})
    return JSONResponse({
        "status":     _custom_task.get("status", "idle"),
        "step":       _custom_task.get("step", ""),
        "step_label": _custom_task.get("step_label", ""),
        "has_result": _custom_task.get("result") is not None,
        "has_pdf":    bool(_custom_task.get("pdf")),
    })


@app.get("/api/pipeline/custom/result")
async def custom_pipeline_result() -> JSONResponse:
    if not _custom_task:
        raise HTTPException(404, "신약 분석 미실행")
    return JSONResponse({
        "status": _custom_task.get("status"),
        "result": _custom_task.get("result"),
        "refs":   _custom_task.get("refs", []),
        "pdf":    _custom_task.get("pdf"),
    })


# ── 기존 품목 파이프라인 ──────────────────────────────────────────────────────

@app.post("/api/pipeline/{product_key}")
async def trigger_pipeline(product_key: str) -> JSONResponse:
    if _pipeline_tasks.get(product_key, {}).get("status") == "running":
        raise HTTPException(status_code=409, detail="이미 실행 중입니다.")
    _pipeline_tasks[product_key] = {
        "status": "running", "step": "init", "step_label": "시작 중…",
        "result": None, "refs": [], "pdf": None,
    }
    asyncio.create_task(_run_pipeline_for_product(product_key))
    return JSONResponse({"ok": True, "message": "파이프라인 시작됨"})


@app.get("/api/pipeline/{product_key}/status")
async def pipeline_status(product_key: str) -> JSONResponse:
    task = _pipeline_tasks.get(product_key)
    if not task:
        return JSONResponse({"status": "idle"})
    return JSONResponse({
        "status":     task["status"],
        "step":       task["step"],
        "step_label": task["step_label"],
        "has_result": task["result"] is not None,
        "has_pdf":    bool(task["pdf"]),
        "ref_count":  len(task.get("refs", [])),
    })


@app.get("/api/pipeline/{product_key}/result")
async def pipeline_result(product_key: str) -> JSONResponse:
    task = _pipeline_tasks.get(product_key)
    if not task:
        raise HTTPException(404, "파이프라인 미실행")
    return JSONResponse({
        "status": task["status"],
        "step":   task["step"],
        "result": task.get("result"),
        "refs":   task.get("refs", []),
        "pdf":    task.get("pdf"),
    })


# ── 보고서 ────────────────────────────────────────────────────────────────────

_report_cache: dict[str, Any] = {"path": None, "running": False}

def _latest_report_pdf() -> Path | None:
    reports_dir = ROOT / "reports"
    if not reports_dir.exists():
        return None
    pdfs = [
        p for pattern in ("p1_PL_*.pdf", "pl_report_*.pdf", "sg_report_*.pdf")
        for p in reports_dir.glob(pattern)
        if p.is_file()
    ]
    if not pdfs:
        return None
    return max(pdfs, key=lambda p: p.stat().st_mtime)


class ReportBody(BaseModel):
    run_analysis: bool = False
    use_perplexity: bool = False


@app.post("/api/report")
async def trigger_report(body: ReportBody | None = None) -> JSONResponse:
    req = body if body is not None else ReportBody()
    if _report_cache["running"]:
        raise HTTPException(status_code=409, detail="보고서 생성이 이미 실행 중입니다.")

    async def _run_report() -> None:
        _report_cache["running"] = True
        try:
            import subprocess
            cmd = [
                sys.executable, str(ROOT / "report_generator.py"),
                "--out", str(ROOT / "reports"),
            ]
            if req.run_analysis:
                cmd.append("--run-analysis")
            await asyncio.get_event_loop().run_in_executor(
                None, lambda: subprocess.run(cmd, capture_output=True, text=True)
            )
            reports_dir = ROOT / "reports"
            pdfs = sorted(
                list(reports_dir.glob("p1_PL_*.pdf")) + list(reports_dir.glob("sg_report_*.pdf")),
                reverse=True,
            )
            _report_cache["path"] = str(pdfs[0]) if pdfs else None
        finally:
            _report_cache["running"] = False

    asyncio.create_task(_run_report())
    return JSONResponse({"ok": True, "message": "보고서 생성을 백그라운드에서 시작했습니다."})


@app.get("/api/report/status")
async def report_status() -> dict[str, Any]:
    reports_dir = ROOT / "reports"
    pdfs = (
        list(reports_dir.glob("p1_PL_*.pdf")) + list(reports_dir.glob("sg_report_*.pdf"))
        if reports_dir.exists() else []
    )
    latest = _latest_report_pdf()
    return {
        "running": _report_cache["running"],
        "latest_pdf": str(latest) if latest else _report_cache["path"],
        "pdf_count": len(pdfs),
    }


@app.get("/api/report/download")
async def download_report(name: str | None = None, inline: bool = False) -> Any:
    """PDF 반환. inline=true면 브라우저/iframe 미리보기용(Content-Disposition: inline)."""
    reports_dir = ROOT / "reports"
    disp = "inline" if inline else "attachment"
    if name:
        target = reports_dir / Path(name).name
        if target.is_file():
            return FileResponse(
                str(target),
                media_type="application/pdf",
                filename=target.name,
                content_disposition_type=disp,
            )

    latest = _latest_report_pdf()
    if not latest:
        raise HTTPException(status_code=404, detail="생성된 보고서 없음. POST /api/report 먼저 실행")
    return FileResponse(
        str(latest),
        media_type="application/pdf",
        filename=latest.name,
        content_disposition_type=disp,
    )


@app.get("/api/report/combined")
async def download_combined_report(key: str | None = None) -> Any:
    """최신 P1/P2/P3 PDF를 묶어 최종 보고서로 반환하는 호환 엔드포인트."""
    reports_dir = ROOT / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    def latest(pattern: str) -> Path | None:
        files = [p for p in reports_dir.glob(pattern) if p.is_file()]
        return max(files, key=lambda p: p.stat().st_mtime) if files else None

    key_part = f"{key}*" if key else "PL_*"
    candidates = [
        latest(f"p1_{key_part}.pdf"),
        latest("pl_p2_*.pdf"),
        latest(f"pl_buyers_{key_part}.pdf") or latest("pl_buyers_*.pdf"),
    ]
    pdfs = [p for p in candidates if p]
    if not pdfs:
        raise HTTPException(404, "아직 생성된 보고서가 없습니다.")

    from datetime import datetime, timezone as _tz_combined
    out_name = f"pl_combined_{datetime.now(_tz_combined.utc).strftime('%Y%m%d_%H%M%S')}.pdf"
    out_path = reports_dir / out_name
    try:
        from pypdf import PdfWriter
        writer = PdfWriter()
        for pdf in pdfs:
            writer.append(str(pdf))
        with out_path.open("wb") as fh:
            writer.write(fh)
    except Exception:
        if len(pdfs) == 1:
            out_path = pdfs[0]
            out_name = out_path.name
        else:
            raise

    return FileResponse(
        str(out_path),
        media_type="application/pdf",
        filename=out_name,
        content_disposition_type="attachment",
        headers={"X-PDF-Name": out_name},
    )


# ── 2공정 가격 전략 PDF ───────────────────────────────────────────────────────

class P2ReportBody(BaseModel):
    product_name:  str   = ""
    verdict:       str   = ""
    seg_label:     str   = ""
    base_price:    float | None = None
    formula_str:   str   = ""
    mode_label:    str   = ""
    scenarios:     list  = []
    ai_rationale:  list  = []


@app.post("/api/p2/report")
async def generate_p2_report(body: P2ReportBody) -> JSONResponse:
    """2공정 수출 가격 전략 PDF 생성."""
    import re
    from datetime import datetime, timezone as _tz_p2

    _ts = datetime.now(_tz_p2.utc).strftime("%Y%m%d_%H%M%S")
    _reports_dir = ROOT / "reports"
    _reports_dir.mkdir(parents=True, exist_ok=True)

    safe_name = re.sub(r"[^\w가-힣]", "_", body.product_name)[:30] or "product"
    pdf_name  = f"pl_p2_{safe_name}_{_ts}.pdf"
    pdf_path  = _reports_dir / pdf_name

    p2_data = {
        "product_name":  body.product_name,
        "verdict":       body.verdict,
        "seg_label":     body.seg_label,
        "base_price":    body.base_price,
        "formula_str":   body.formula_str,
        "mode_label":    body.mode_label,
        "scenarios":     body.scenarios,
        "ai_rationale":  body.ai_rationale,
    }

    from report_generator import render_p2_pdf
    await asyncio.to_thread(render_p2_pdf, p2_data, pdf_path)

    return JSONResponse({"ok": True, "pdf": pdf_name})


# ── 2공정 AI 파이프라인 (PDF → Haiku 가격 추출 → 계산 → Haiku 분석 → PDF) ────────

_p2_ai_task: dict[str, Any] = {}


async def _run_p2_ai_pipeline(report_path: str, market: str) -> None:
    global _p2_ai_task
    try:
        import json
        import os
        import re

        import anthropic

        api_key = (
            os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_API_KEY", "")
        ).strip()
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY 미설정 — 환경변수를 확인하세요.")

        # ── Step 1: PDF 텍스트 추출 ────────────────────────────────────────────
        _p2_ai_task.update({"step": "extract", "step_label": "PDF 텍스트 추출 중…"})
        await _emit({"phase": "p2_pipeline", "message": "PDF 텍스트 추출 시작", "level": "info"})

        pdf_text = ""
        try:
            from pypdf import PdfReader  # type: ignore[import]
            reader = PdfReader(report_path)
            for page in reader.pages:
                pdf_text += (page.extract_text() or "") + "\n"
        except Exception as exc_pdf:
            await _emit({"phase": "p2_pipeline", "message": f"PDF 추출 경고: {exc_pdf}", "level": "warn"})

        if not pdf_text.strip():
            raise ValueError("PDF에서 텍스트를 추출할 수 없습니다. 스캔 이미지 PDF이거나 암호화된 파일일 수 있습니다.")

        await _emit({"phase": "p2_pipeline", "message": f"텍스트 {len(pdf_text)}자 추출 완료", "level": "success"})

        # ── Step 2: Claude Haiku — 가격 정보 추출 ──────────────────────────────
        _p2_ai_task.update({"step": "ai_extract", "step_label": "AI 가격 정보 추출 중…"})
        await _emit({"phase": "p2_pipeline", "message": "Claude Haiku — 가격 정보 추출", "level": "info"})

        client = anthropic.Anthropic(api_key=api_key)

        extract_prompt = f"""다음 의약품 수출 분석 보고서에서 가격 관련 정보를 추출하세요.

보고서 내용:
{pdf_text[:7000]}

아래 JSON 형식으로만 응답하세요 (다른 텍스트 없이):
{{
  "product_name": "제품명 (없으면 '미상')",
  "ref_price_sgd": 숫자 또는 null,
  "ref_price_currency": "PLN 또는 USD",
  "ref_price_text": "원문 가격 텍스트 (없으면 빈 문자열)",
  "competitor_prices": [{{"name": "경쟁사명", "price_sgd": 숫자}}],
  "market_context": "시장 맥락 요약 (1-2문장)",
  "hs_code": "HS 코드 (없으면 빈 문자열)",
  "verdict": "수출 적합성 판정 (적합/조건부/부적합/미상)"
}}

가격 추출 규칙 (반드시 준수):
- '참고 PLN X.XX', 'PLN X.XX 수준', '가격 ... PLN X.XX' 등 PLN 금액이 포함된 모든 표현에서 숫자를 추출하세요.
- 폴란드 현지 약가·경쟁사 가격으로 보이는 PLN 숫자는 ref_price_sgd에 넣으세요. 필드명은 프론트 호환을 위해 유지합니다.
- 보고서의 '참고 가격', '가격 포지셔닝', 'DPMQ' 섹션을 특히 확인하세요.
- USD($) 금액만 있다면 ref_price_sgd는 null로, ref_price_currency는 'USD'로, ref_price_text에 원문 그대로 기록하세요."""

        extract_resp = await asyncio.to_thread(
            lambda: client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=1024,
                messages=[{"role": "user", "content": extract_prompt}],
            )
        )

        extracted: dict[str, Any] = {}
        try:
            raw_extract = extract_resp.content[0].text
            m_json = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", raw_extract, re.S)
            if m_json:
                extracted = json.loads(m_json.group(0))
        except Exception:
            extracted = {
                "product_name": "미상",
                "ref_price_sgd": None,
                "ref_price_text": "",
                "market_context": "",
                "verdict": "미상",
            }

        _p2_ai_task["extracted"] = extracted
        await _emit({
            "phase": "p2_pipeline",
            "message": f"가격 추출 완료 — 참조가: PLN {extracted.get('ref_price_sgd', '미확인')}",
            "level": "success",
        })

        # ── Step 3: 실시간 환율 (yfinance) ────────────────────────────────────
        _p2_ai_task.update({"step": "exchange", "step_label": "실시간 환율 조회 중…"})
        await _emit({"phase": "p2_pipeline", "message": "yfinance 환율 조회", "level": "info"})

        exchange_rates: dict[str, Any] = {
            "sgd_krw": 340.0, "usd_krw": 1393.0,
            "sgd_usd": 0.2440, "source": "폴백값 (Yahoo Finance 연결 실패)",
        }
        try:
            import yfinance as yf  # type: ignore[import]

            def _fetch_rates() -> dict[str, Any]:
                return {
                    "sgd_krw": round(float(yf.Ticker("PLNKRW=X").fast_info.last_price), 2),
                    "usd_krw": round(float(yf.Ticker("USDKRW=X").fast_info.last_price), 2),
                    "sgd_usd": round(float(yf.Ticker("PLNUSD=X").fast_info.last_price), 4),
                    "source": "Yahoo Finance (실시간)",
                }

            exchange_rates = await asyncio.to_thread(_fetch_rates)
        except Exception as exc_fx:
            await _emit({"phase": "p2_pipeline", "message": f"환율 폴백: {exc_fx}", "level": "warn"})

        _p2_ai_task["exchange_rates"] = exchange_rates
        await _emit({
            "phase": "p2_pipeline",
            "message": f"환율 — 1 PLN = {exchange_rates['sgd_krw']} KRW",
            "level": "success",
        })

        # ── Step 4: Claude Haiku — 최종 가격 전략 분석 ──────────────────────────
        _p2_ai_task.update({"step": "ai_analysis", "step_label": "AI 최종 분석 중…"})
        await _emit({"phase": "p2_pipeline", "message": "Claude Haiku — 최종 가격 전략 분석", "level": "info"})

        ref_price    = extracted.get("ref_price_sgd") or 0
        ref_display  = f"PLN {float(ref_price):.2f}" if ref_price else (extracted.get("ref_price_text") or "미확인")
        sgd_krw      = exchange_rates["sgd_krw"]
        market_label = "공공 시장 (NFZ/eZamówienia 조달 채널)" if market == "public" else "민간 시장 (병원·약국·도매 채널)"
        verdict_src  = extracted.get("verdict", "미상")
        competitor_json = json.dumps(extracted.get("competitor_prices", []), ensure_ascii=False)

        analysis_prompt = f"""폴란드 수출 가격 전략을 수립해주세요.

## 추출된 보고서 정보
- 제품명: {extracted.get('product_name', '미상')}
- 수출 적합성 판정: {verdict_src}
- 참조가: {ref_display}
- 참조가 원문: {extracted.get('ref_price_text', '없음')}
- HS 코드: {extracted.get('hs_code', '미상')}
- 시장: {market_label}
- 현재 환율: 1 PLN = {sgd_krw:.2f} KRW (실시간 Yahoo Finance)
- 경쟁사 가격: {competitor_json}
- 시장 맥락: {extracted.get('market_context', '정보 없음')}

## 요청
1. 폴란드 제약 시장의 특성, 판정 결과, 시장 구분을 종합해 최종 수출 권고가를 산정하세요.
2. 시나리오는 공격·평균·보수 3개로 구분하세요. 각 시나리오마다:
   - 가격 근거·포지셔닝 전략·적합 상황을 포함한 한 문단(3-4문장)으로 reason을 작성하세요.
   - 구체적인 계산식을 formula 필드에 작성하세요 (예: PLN 39.87 × 0.85 = PLN 33.89).
3. rationale은 3-4문장으로 시장 근거·판정 근거·리스크를 포함해 서술하세요.

아래 JSON 형식으로만 응답하세요 (다른 텍스트 없이):
{{
  "final_price_sgd": 숫자,
  "rationale": "산정 이유 3-4문장",
  "scenarios": [
    {{"name": "공격", "price_sgd": 숫자, "reason": "저마진 포지셔닝 정의·근거·적합 상황을 포함한 한 문단", "formula": "계산식 (예: PLN 39.87 × 0.85 = PLN 33.89)"}},
    {{"name": "평균", "price_sgd": 숫자, "reason": "중간 포지셔닝 정의·근거·적합 상황을 포함한 한 문단", "formula": "계산식"}},
    {{"name": "보수", "price_sgd": 숫자, "reason": "고마진 포지셔닝 정의·근거·적합 상황을 포함한 한 문단", "formula": "계산식"}}
  ]
}}

참조가가 미확인이라면 시장 데이터·경쟁사·제품 특성을 기반으로 합리적인 가격을 추정하세요."""

        analysis_resp = await asyncio.to_thread(
            lambda: client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=2048,
                messages=[{"role": "user", "content": analysis_prompt}],
            )
        )

        analysis: dict[str, Any] = {}
        try:
            raw_analysis = analysis_resp.content[0].text
            m_json2 = re.search(r"\{.*\}", raw_analysis, re.S)
            if m_json2:
                analysis = json.loads(m_json2.group(0))
        except Exception:
            final_est = (ref_price * 0.30) if ref_price else 0
            analysis = {
                "final_price_sgd": round(final_est, 2),
                "rationale": "AI 응답 파싱 중 오류가 발생했습니다. 기본값 30% 비율로 산정합니다.",
                "scenarios": [
                    {"name": "공격", "price_sgd": round(final_est * 0.88, 2),
                     "reason": "저마진 포지셔닝 — 시장 진입 초기, 자사가 손해를 감수하며 가격경쟁력을 앞세워 점유율을 선점합니다.",
                     "formula": f"PLN {final_est:.2f} × 0.88 = PLN {round(final_est * 0.88, 2):.2f}"},
                    {"name": "평균", "price_sgd": round(final_est, 2),
                     "reason": "중간 포지셔닝 — 리스크와 마진의 균형을 유지하는 기본 산정가입니다.",
                     "formula": f"PLN {final_est:.2f} (기준가 그대로)"},
                    {"name": "보수", "price_sgd": round(final_est * 1.12, 2),
                     "reason": "고마진 포지셔닝 — 자사 제품이 시장 내 자리를 잡은 이후 마진율을 높여 이익 확대를 노립니다.",
                     "formula": f"PLN {final_est:.2f} × 1.12 = PLN {round(final_est * 1.12, 2):.2f}"},
                ],
            }

        _p2_ai_task["analysis"] = analysis
        await _emit({
            "phase": "p2_pipeline",
            "message": f"최종 분석 완료 — PLN {analysis.get('final_price_sgd', 0):.2f}",
            "level": "success",
        })

        # ── Step 5: PDF 보고서 생성 ───────────────────────────────────────────
        _p2_ai_task.update({"step": "report", "step_label": "PDF 생성 중…"})
        await _emit({"phase": "p2_pipeline", "message": "2공정 PDF 보고서 생성", "level": "info"})

        from datetime import datetime, timezone as _tz_p2ai
        import re as _re2

        _ts_p2 = datetime.now(_tz_p2ai.utc).strftime("%Y%m%d_%H%M%S")
        _reports_dir_p2 = ROOT / "reports"
        _reports_dir_p2.mkdir(parents=True, exist_ok=True)

        _safe = _re2.sub(r"[^\w가-힣]", "_", extracted.get("product_name", "product"))[:30] or "product"
        _pdf_name_p2 = f"pl_p2_{_safe}_{_ts_p2}.pdf"
        _pdf_path_p2 = _reports_dir_p2 / _pdf_name_p2

        # AI 시나리오 필드명 정규화 (PDF generator는 label/price 사용)
        raw_scenarios = analysis.get("scenarios", []) or []
        norm_scenarios = []
        for sc in raw_scenarios:
            norm_scenarios.append({
                "label":   sc.get("name", sc.get("label", "")),
                "price":   sc.get("price_sgd", sc.get("price", 0)),
                "reason":  sc.get("reason", ""),
                "formula": sc.get("formula", ""),
            })

        p2_data = {
            "product_name": extracted.get("product_name", "미상"),
            "verdict":      verdict_src,
            "seg_label":    market_label,
            "base_price":   analysis.get("final_price_sgd", 0),
            "formula_str":  "",
            "mode_label":   "AI 분석 (Claude Haiku)",
            "scenarios":    norm_scenarios,
            "ai_rationale": [analysis.get("rationale", "")],
        }

        from report_generator import render_p2_pdf
        await asyncio.to_thread(render_p2_pdf, p2_data, _pdf_path_p2)

        _p2_ai_task["pdf"] = _pdf_name_p2
        _p2_ai_task.update({"status": "done", "step": "done", "step_label": "완료"})
        await _emit({"phase": "p2_pipeline", "message": "P2 파이프라인 완료", "level": "success"})

    except Exception as exc:
        _p2_ai_task.update({"status": "error", "step": "error", "step_label": str(exc)[:300]})
        await _emit({"phase": "p2_pipeline", "message": f"P2 오류: {exc}", "level": "error"})


class UploadBody(BaseModel):
    filename: str
    content_b64: str  # base64 인코딩된 PDF 바이너리


@app.post("/api/p2/upload")
async def upload_p2_pdf(body: UploadBody) -> JSONResponse:
    """P2 파이프라인용 PDF 업로드 (base64 JSON — python-multipart 불필요)."""
    import base64
    import re as _re_up

    fname = body.filename or "upload.pdf"
    if not fname.lower().endswith(".pdf"):
        raise HTTPException(400, "PDF 파일(.pdf)만 업로드 가능합니다.")

    try:
        content = base64.b64decode(body.content_b64)
    except Exception:
        raise HTTPException(400, "base64 디코딩 실패 — 올바른 PDF 파일인지 확인하세요.")

    safe_fname = _re_up.sub(r"[^\w가-힣\-\.]", "_", fname)[:80]
    _reports_dir = ROOT / "reports"
    _reports_dir.mkdir(parents=True, exist_ok=True)
    dest = _reports_dir / f"upload_{safe_fname}"
    dest.write_bytes(content)

    return JSONResponse({"ok": True, "filename": dest.name})


class P2PipelineBody(BaseModel):
    report_filename: str = ""  # reports/ 내 파일명 (비어 있으면 최신 1공정 PDF 사용)
    market: str = "public"     # "public" | "private"


@app.post("/api/p2/pipeline")
async def trigger_p2_pipeline(body: P2PipelineBody) -> JSONResponse:
    """2공정 AI 파이프라인 실행."""
    global _p2_ai_task
    if _p2_ai_task.get("status") == "running":
        raise HTTPException(409, "P2 파이프라인이 이미 실행 중입니다.")

    if body.report_filename:
        report_path = ROOT / "reports" / Path(body.report_filename).name
    else:
        report_path = _latest_report_pdf()

    if not report_path or not Path(report_path).is_file():
        raise HTTPException(404, f"보고서 파일을 찾을 수 없습니다: {body.report_filename or '(최신 PDF 없음)'}")

    _p2_ai_task = {
        "status":   "running",
        "step":     "extract",
        "step_label": "시작 중…",
        "extracted": None,
        "exchange_rates": None,
        "analysis": None,
        "pdf":      None,
    }
    asyncio.create_task(_run_p2_ai_pipeline(str(report_path), body.market))
    return JSONResponse({"ok": True})


@app.get("/api/p2/pipeline/status")
async def p2_pipeline_status_ai() -> JSONResponse:
    if not _p2_ai_task:
        return JSONResponse({"status": "idle"})
    return JSONResponse({
        "status":     _p2_ai_task.get("status", "idle"),
        "step":       _p2_ai_task.get("step", ""),
        "step_label": _p2_ai_task.get("step_label", ""),
        "has_result": _p2_ai_task.get("analysis") is not None,
        "has_pdf":    bool(_p2_ai_task.get("pdf")),
    })


@app.get("/api/p2/pipeline/result")
async def p2_pipeline_result_ai() -> JSONResponse:
    if not _p2_ai_task:
        raise HTTPException(404, "P2 파이프라인 미실행")
    return JSONResponse({
        "status":         _p2_ai_task.get("status"),
        "extracted":      _p2_ai_task.get("extracted"),
        "exchange_rates": _p2_ai_task.get("exchange_rates"),
        "analysis":       _p2_ai_task.get("analysis"),
        "pdf":            _p2_ai_task.get("pdf"),
    })


# ── products 조회 ─────────────────────────────────────────────────────────────

@app.get("/api/products")
async def products() -> list[dict[str, Any]]:
    from utils.db import fetch_kup_products
    return fetch_kup_products("PL")


# ── API 키 상태 (U1) ──────────────────────────────────────────────────────────

@app.get("/api/keys/status")
async def keys_status() -> dict[str, Any]:
    """Claude·Perplexity API 키 설정 여부 반환 (실제 키 값은 노출하지 않음)."""
    import os
    claude_key     = os.environ.get("CLAUDE_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
    perplexity_key = os.environ.get("PERPLEXITY_API_KEY", "")
    return {
        "claude":     bool(claude_key.strip()),
        "perplexity": bool(perplexity_key.strip()),
    }


# ── 데이터 소스 상태 (U5·B1) ──────────────────────────────────────────────────

@app.get("/api/datasource/status")
async def datasource_status() -> JSONResponse:
    """Supabase 연결 상태와 폴란드 KUP 품목 수 반환."""
    try:
        from utils.db import fetch_kup_products
        kup_rows = fetch_kup_products("PL")
        kup_count = len(kup_rows)

        return JSONResponse({
            "supabase":       "ok",
            "kup_count":      kup_count,
            "context_ok":     True,
            "context_source": "PL:kup_pipeline",
            "message":        f"KUP {kup_count}건 로드",
        })
    except Exception as exc:
        return JSONResponse({
            "supabase":       "error",
            "kup_count":      0,
            "context_ok":     False,
            "context_source": "연결 실패",
            "message":        str(exc)[:120],
        })


# ── 상태 / SSE 스트림 ─────────────────────────────────────────────────────────

@app.get("/api/status")
async def status() -> dict[str, Any]:
    lock = _state["lock"]
    assert lock is not None
    async with lock:
        n = len(_state["events"])
    return {"event_count": n}


@app.get("/api/health")
async def health() -> dict[str, Any]:
    """Render 헬스체크용 경량 엔드포인트."""
    return {"ok": True, "service": "pl-analysis-dashboard"}


@app.get("/api/stream")
async def stream() -> StreamingResponse:
    last = 0

    async def gen() -> Any:
        nonlocal last
        while True:
            await asyncio.sleep(0.12)
            chunk: list[dict[str, Any]] = []
            lock = _state["lock"]
            assert lock is not None
            async with lock:
                while last < len(_state["events"]):
                    chunk.append(_state["events"][last])
                    last += 1
            for ev in chunk:
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ── 3공정: 바이어 발굴 파이프라인 ─────────────────────────────────────────────

_buyer_task: dict[str, Any] = {}

_PROD_LABELS: dict[str, str] = {
    "PL_cilostazol_cr_200":      "Cilostazol CR (Cilostazol 200mg SR)",
    "PL_ciloduo_cilosta_rosuva": "Ciloduo (Cilostazol+Rosuvastatin)",
    "PL_rosumeg_combigel":       "Rosumeg Combigel (Rosuvastatin+Omega-3)",
    "PL_atmeg_combigel":         "Atmeg Combigel (Atorvastatin+Omega-3)",
    "PL_gastiin_cr_mosapride":   "Gastiin CR (Mosapride citrate 15mg)",
    "PL_omethyl_omega3_2g":      "Omethyl (Omega-3 ethyl esters 2g)",
}


class BuyerRunBody(BaseModel):
    product_key:     str = "PL_cilostazol_cr_200"
    active_criteria: list[str] | None = None
    target_country:  str = "Poland"
    target_region:   str = "Europe"


async def _run_buyer_pipeline(
    product_key: str,
    active_criteria: list[str] | None = None,
    target_country: str = "Poland",
    target_region: str = "Europe",
) -> None:
    global _buyer_task

    async def _log(msg: str, level: str = "info") -> None:
        await _emit({"phase": "buyer", "message": msg, "level": level})

    try:
        product_label = _PROD_LABELS.get(product_key, product_key)

        # ── Step 1: 1차 수집 (CPHI 크롤링 — 후보 최대 20개) ─────────────
        _buyer_task.update({"step": "crawl", "step_label": "CPHI 크롤링 중…"})
        await _log(f"바이어 발굴 시작 — 품목: {product_label} / 타깃: {target_country} ({target_region})")

        from utils.cphi_crawler import crawl as cphi_crawl
        companies = await cphi_crawl(
            product_key=product_key,
            candidate_pool=20,
            emit=_log,
        )
        _buyer_task["crawl_count"] = len(companies)
        await _log(f"1차 수집 완료 — {len(companies)}개 후보", "success")

        # ── Step 2: 심층조사 (CPHI 전체 텍스트 → Claude Haiku) ───────────
        _buyer_task.update({"step": "enrich", "step_label": "심층조사 중…"})
        await _log("심층조사 시작 (CPHI 페이지 텍스트 → Claude Haiku 파싱)")

        from utils.buyer_enricher import enrich_all
        enriched = await enrich_all(
            companies,
            product_label=product_label,
            target_country=target_country,
            target_region=target_region,
            emit=_log,
        )
        # 전체 후보 풀 저장 — 기준 변경 시 재선택에 사용
        _buyer_task["all_candidates"] = enriched
        await _log(f"심층조사 완료 — {len(enriched)}개", "success")

        # ── Step 3: 상위 10개 선택 ────────────────────────────────────────
        _buyer_task.update({"step": "rank", "step_label": "Top 10 선정 중…"})
        await _log("평가 기준 적용 → Top 10 선정")

        from analysis.buyer_scorer import rank_companies
        ranked = rank_companies(enriched, active_criteria=active_criteria, top_n=10)
        _buyer_task["buyers"] = ranked
        await _log(f"Top {len(ranked)}개 바이어 선정 완료", "success")

        # ── Step 4: PDF 보고서 생성 ───────────────────────────────────────
        _buyer_task.update({"step": "report", "step_label": "PDF 생성 중…"})
        await _log("바이어 보고서 PDF 생성 중…")

        from datetime import datetime, timezone as _tz_b
        from analysis.buyer_report_generator import build_buyer_pdf
        import re as _re_b

        _ts = datetime.now(_tz_b.utc).strftime("%Y%m%d_%H%M%S")
        _reports_dir = ROOT / "reports"
        _reports_dir.mkdir(parents=True, exist_ok=True)

        safe = _re_b.sub(r"[^\w가-힣]", "_", product_key)[:30]
        pdf_name = f"pl_buyers_{safe}_{_ts}.pdf"
        pdf_path = _reports_dir / pdf_name

        await asyncio.to_thread(build_buyer_pdf, ranked, product_label, pdf_path)
        _buyer_task["pdf"] = pdf_name
        _buyer_task.update({"status": "done", "step": "done", "step_label": "완료"})
        await _log("바이어 발굴 파이프라인 완료", "success")

    except Exception as exc:
        _buyer_task.update({"status": "error", "step": "error", "step_label": str(exc)})
        await _emit({"phase": "buyer", "message": f"오류: {exc}", "level": "error"})


@app.post("/api/buyers/run")
async def trigger_buyers(body: BuyerRunBody | None = None) -> JSONResponse:
    global _buyer_task
    req = body if body is not None else BuyerRunBody()
    if _buyer_task.get("status") == "running":
        raise HTTPException(409, "바이어 발굴이 이미 실행 중입니다.")
    _buyer_task = {
        "status": "running", "step": "crawl", "step_label": "시작 중…",
        "crawl_count": 0, "all_candidates": [], "buyers": [], "pdf": None,
    }
    asyncio.create_task(_run_buyer_pipeline(
        req.product_key,
        req.active_criteria,
        req.target_country,
        req.target_region,
    ))
    return JSONResponse({"ok": True})


@app.get("/api/buyers/status")
async def buyer_status() -> JSONResponse:
    if not _buyer_task:
        return JSONResponse({"status": "idle"})
    return JSONResponse({
        "status":          _buyer_task.get("status", "idle"),
        "step":            _buyer_task.get("step", ""),
        "step_label":      _buyer_task.get("step_label", ""),
        "crawl_count":     _buyer_task.get("crawl_count", 0),
        "buyer_count":     len(_buyer_task.get("buyers", [])),
        "candidate_count": len(_buyer_task.get("all_candidates", [])),
        "has_pdf":         bool(_buyer_task.get("pdf")),
    })


@app.get("/api/buyers/result")
async def buyer_result() -> JSONResponse:
    if not _buyer_task:
        raise HTTPException(404, "바이어 발굴 미실행")
    return JSONResponse({
        "status":  _buyer_task.get("status"),
        "buyers":  _buyer_task.get("buyers", []),
        "pdf":     _buyer_task.get("pdf"),
    })


@app.post("/api/buyers/rerank")
async def buyer_rerank(body: dict = None) -> JSONResponse:
    """기준 변경 시 전체 후보 풀(20개)에서 재선택."""
    all_candidates = _buyer_task.get("all_candidates", [])
    if not all_candidates:
        raise HTTPException(404, "후보 풀 없음. 파이프라인을 먼저 실행하세요.")
    criteria = (body or {}).get("criteria")
    from analysis.buyer_scorer import rank_companies
    ranked = rank_companies(all_candidates, active_criteria=criteria, top_n=10)
    _buyer_task["buyers"] = ranked
    return JSONResponse({"buyers": ranked})


@app.get("/api/buyers/report/download")
async def buyer_report_download(name: str | None = None) -> Any:
    reports_dir = ROOT / "reports"
    if name:
        target = reports_dir / Path(name).name
        if target.is_file():
            return FileResponse(
                str(target), media_type="application/pdf",
                filename=target.name, content_disposition_type="attachment",
            )
    # 최신 buyers PDF
    pdfs = sorted(
        list(reports_dir.glob("pl_buyers_*.pdf")) + list(reports_dir.glob("sg_buyers_*.pdf")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not pdfs:
        raise HTTPException(404, "바이어 보고서 없음")
    return FileResponse(
        str(pdfs[0]), media_type="application/pdf",
        filename=pdfs[0].name, content_disposition_type="attachment",
    )


# ── 우루과이 거시지표 ──────────────────────────────────────────────────────────

@app.get("/api/uy/macro")
async def api_uy_macro() -> JSONResponse:
    from utils.uy_macro import get_uy_macro
    return JSONResponse(get_uy_macro())


# ── UYU/USD 환율 ──────────────────────────────────────────────────────────────

_uyu_exchange_cache: dict[str, Any] = {"data": None, "ts": 0.0}
_UYU_EXCHANGE_TTL = 300.0


@app.get("/api/exchange/uyu")
async def api_exchange_uyu() -> JSONResponse:
    import time as _time

    if _uyu_exchange_cache["data"] and _time.time() - _uyu_exchange_cache["ts"] < _UYU_EXCHANGE_TTL:
        return JSONResponse(_uyu_exchange_cache["data"])

    def _fetch_uyu() -> dict[str, Any]:
        import yfinance as yf  # type: ignore[import]
        uyu_usd = float(yf.Ticker("UYUUSD=X").fast_info.last_price)
        usd_krw = float(yf.Ticker("USDKRW=X").fast_info.last_price)
        return {
            "uyu_usd": round(uyu_usd, 6),
            "usd_krw": round(usd_krw, 2),
            "uyu_krw": round(uyu_usd * usd_krw, 4),
            "source": "Yahoo Finance",
            "fetched_at": _time.time(),
            "ok": True,
        }

    try:
        loop = asyncio.get_event_loop()
        data = await loop.run_in_executor(None, _fetch_uyu)
        _uyu_exchange_cache["data"] = data
        _uyu_exchange_cache["ts"] = _time.time()
        return JSONResponse(data)
    except Exception as exc:
        fallback: dict[str, Any] = {
            "uyu_usd": 0.02481,
            "usd_krw": 1393.0,
            "uyu_krw": 34.57,
            "source": "폴백 (Yahoo Finance 연결 실패)",
            "fetched_at": time.time(),
            "ok": False,
            "error": str(exc),
        }
        return JSONResponse(fallback)


# ── 우루과이 크롤링 파이프라인 ────────────────────────────────────────────────────

_uy_crawl_cache: dict[str, Any] = {"result": None, "running": False}


class UyCrawlBody(BaseModel):
    inn_names: list[str] = ["Cilostazol"]
    save_db: bool = True


@app.post("/api/uy/crawl")
async def trigger_uy_crawl(body: UyCrawlBody | None = None) -> JSONResponse:
    req = body if body is not None else UyCrawlBody()
    if _uy_crawl_cache["running"]:
        raise HTTPException(status_code=409, detail="UY 크롤링이 이미 실행 중입니다.")

    async def _run() -> None:
        _uy_crawl_cache["running"] = True
        try:
            from analysis.uy_export_analyzer import analyze_uy_market
            result = await analyze_uy_market(
                inn_names=req.inn_names,
                save_db=req.save_db,
                emit=_emit,
            )
            _uy_crawl_cache["result"] = result
        finally:
            _uy_crawl_cache["running"] = False

    asyncio.create_task(_run())
    return JSONResponse({"ok": True, "message": f"{req.inn_names} UY 크롤링 시작"})


@app.get("/api/uy/crawl/status")
async def uy_crawl_status() -> JSONResponse:
    return JSONResponse({
        "running": _uy_crawl_cache["running"],
        "has_result": _uy_crawl_cache["result"] is not None,
        "result": _uy_crawl_cache["result"],
    })


@app.get("/api/uy/pricing")
async def api_uy_pricing(inn_name: str | None = None, limit: int = 100) -> JSONResponse:
    try:
        from utils.db import get_supabase_client
        sb = get_supabase_client()
        query = sb.table("uy_pricing").select("*").order("crawled_at", desc=True).limit(limit)
        if inn_name:
            query = query.ilike("inn_name", f"%{inn_name}%")
        result = query.execute()
        return JSONResponse({"ok": True, "count": len(result.data), "rows": result.data})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)[:200], "rows": []})


# ── FOB 역산기 ────────────────────────────────────────────────────────────────

class FobBody(BaseModel):
    price_usd: float
    market_segment: str = "private"
    inn_name: str = ""
    import_duty_pct: float | None = None


@app.post("/api/fob/calculate")
async def api_fob_calculate(body: FobBody) -> JSONResponse:
    from analysis.fob_calculator import (
        calc_logic_a, calc_logic_b, fob_result_to_dict, msp_copayment_check
    )
    from decimal import Decimal

    price = Decimal(str(body.price_usd))
    if body.market_segment == "public":
        duty = Decimal(str(body.import_duty_pct / 100)) if body.import_duty_pct else None
        result = calc_logic_a(price, import_duty_rate=duty, inn_name=body.inn_name)
    else:
        result = calc_logic_b(price, inn_name=body.inn_name)

    d = fob_result_to_dict(result)
    d["msp_check"] = msp_copayment_check(result.base.fob_usd)
    return JSONResponse({"ok": True, **d})


# ── 인도네시아 AHP 파트너 매칭 ────────────────────────────────────────────────────

@app.get("/api/ahp/partners")
async def api_ahp_partners() -> JSONResponse:
    from analysis.ahp_matcher import score_all_candidates, ahp_results_to_dicts
    results = score_all_candidates()
    return JSONResponse({"ok": True, "count": len(results), "partners": ahp_results_to_dicts(results)})


# ── 우루과이 시장 뉴스 (Perplexity) ────────────────────────────────────────────

_uy_news_cache: dict[str, Any] = {"data": None, "ts": 0.0}
_UY_NEWS_TTL = 1800


@app.get("/api/uy/news")
async def api_uy_news() -> JSONResponse:
    import time as _time
    import os
    import httpx

    if _uy_news_cache["data"] and _time.time() - _uy_news_cache["ts"] < _UY_NEWS_TTL:
        return JSONResponse(_uy_news_cache["data"])

    px_key = os.environ.get("PERPLEXITY_API_KEY", "").strip()
    if not px_key:
        return JSONResponse({"ok": False, "error": "PERPLEXITY_API_KEY 미설정", "items": []})

    try:
        payload = {
            "model": "sonar-pro",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a Uruguay pharmaceutical market analyst. "
                        "Return ONLY a JSON array with up to 6 recent news items. "
                        "All 'title' values MUST be written in Korean (한국어)."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Find the latest Uruguay pharmaceutical market, regulatory news, "
                        "and drug pricing policy (ASSE, MSP, ARCE). "
                        "Return strict JSON array. Each item: title (Korean), source, date, link."
                    ),
                },
            ],
            "max_tokens": 900,
            "temperature": 0.2,
        }
        headers = {"Authorization": f"Bearer {px_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.perplexity.ai/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            raw = resp.json()

        content = str(raw.get("choices", [{}])[0].get("message", {}).get("content", ""))
        items = _parse_perplexity_news_items(content)
        data = {"ok": bool(items), "items": items}
        _uy_news_cache["data"] = data
        _uy_news_cache["ts"] = _time.time()
        return JSONResponse(data)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)[:120], "items": []})


# ══════════════════════════════════════════════════════════════════════════════
# run_id 기반 P1 / P2 / P3 / 최종 파이프라인 (SG 양식 v2)
# ══════════════════════════════════════════════════════════════════════════════

import uuid as _uuid_mod
import time as _time_mod

# 실행 상태 저장소 (메모리). run_id → {p1, p2, p3, cover, final} 각 상태
_run_store: dict[str, dict[str, Any]] = {}


def _new_run_id() -> str:
    from datetime import datetime, timezone as _tz_r
    ts = datetime.now(_tz_r.utc).strftime("%Y%m%d_%H%M%S")
    uid = str(_uuid_mod.uuid4())[:6]
    return f"run_{ts}_{uid}"


def _run_stage(run_id: str, stage: str) -> dict:
    return _run_store.setdefault(run_id, {}).setdefault(
        stage, {"status": "idle", "pdf": None, "error": None}
    )


def _set_stage(run_id: str, stage: str, **kw: Any) -> None:
    s = _run_stage(run_id, stage)
    s.update(kw)


# ── P1: 시장조사 ──────────────────────────────────────────────────────────────

async def _run_p1_v2(run_id: str, product_key: str, db_row: dict | None) -> None:
    """P1 시장조사 분석 + 보고서 PDF 생성."""
    stage = "p1"
    _set_stage(run_id, stage, status="running", step="analyze")
    await _emit({"phase": "p1", "run_id": run_id, "message": "P1 분석 시작", "level": "info"})
    try:
        from datetime import datetime, timezone as _tz_p1
        from analysis.pl_export_analyzer import analyze_product
        from analysis.perplexity_references import fetch_references
        from analysis.report_p1 import generate_p1_pdf

        # 분석
        result = await analyze_product(product_key, db_row)
        _set_stage(run_id, stage, step="refs")
        await _emit({"phase": "p1", "run_id": run_id, "message": "논문 검색 중…", "level": "info"})

        refs = await fetch_references(product_key)

        # DB 메타 추출
        inn       = (db_row or {}).get("inn_name") or (db_row or {}).get("inn_label", "")
        hs_code   = (db_row or {}).get("hs_code", "3004.90")
        trade     = (db_row or {}).get("trade_name") or result.get("trade_name", product_key)

        # key_factors 추출
        kf = result.get("key_factors") or {}

        p1_data = {
            "product_id":   product_key,
            "trade_name":   trade,
            "inn":          inn,
            "hs_code":      hs_code,
            "country":      "Poland",
            "country_name": "폴란드",
            "generated_at": datetime.now(_tz_p1.utc).strftime("%Y-%m-%d"),
            "macro": {
                "population":         kf.get("population", "-"),
                "gdp_per_capita":     kf.get("gdp_per_capita", "-"),
                "pharma_market":      kf.get("pharma_market_size", "-"),
                "health_expenditure": kf.get("health_expenditure", "-"),
                "disease_prevalence": kf.get("disease_prevalence", "-"),
                "target_market_size": kf.get("target_market_size", "-"),
                "summary":            kf.get("macro_summary") or result.get("rationale", "-"),
            },
            "regulation": {
                "registration_status": kf.get("registration_status", "-"),
                "entry_channel":       kf.get("entry_channel", "-"),
                "tariff":              kf.get("tariff", "-"),
            },
            "pricing": {
                "reference_price": kf.get("reference_price", "-"),
                "competitors":     kf.get("competitor_prices") or [],
                "pricing_note":    kf.get("pricing_note", "-"),
            },
            "risks": {
                "approval_timeline": kf.get("approval_timeline", "-"),
                "competition":       kf.get("competition", "-"),
                "formulary":         kf.get("formulary", "-"),
            },
            "references": refs,
            "sources":    kf.get("sources") or result.get("sources") or [],
        }

        _set_stage(run_id, stage, step="pdf")
        await _emit({"phase": "p1", "run_id": run_id, "message": "P1 PDF 생성 중…", "level": "info"})

        _reports_dir = ROOT / "reports"
        _reports_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = _reports_dir / f"p1_{product_key}_{run_id}.pdf"
        await asyncio.to_thread(generate_p1_pdf, p1_data, pdf_path)

        _set_stage(run_id, stage, status="done", step="done", pdf=pdf_path.name)
        await _emit({"phase": "p1", "run_id": run_id, "message": "P1 완료", "level": "success"})

    except Exception as exc:
        _set_stage(run_id, stage, status="error", step="error", error=str(exc))
        await _emit({"phase": "p1", "run_id": run_id, "message": f"P1 오류: {exc}", "level": "error"})


# ── P2: 가격전략 ──────────────────────────────────────────────────────────────

async def _run_p2_v2(run_id: str, product_key: str, p2_payload: dict) -> None:
    """P2 수출가격전략 보고서 생성."""
    stage = "p2"
    _set_stage(run_id, stage, status="running", step="build")
    await _emit({"phase": "p2", "run_id": run_id, "message": "P2 보고서 생성 중…", "level": "info"})
    try:
        from analysis.report_p2 import generate_p2_pdf

        _reports_dir = ROOT / "reports"
        _reports_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = _reports_dir / f"p2_{product_key}_{run_id}.pdf"
        await asyncio.to_thread(generate_p2_pdf, p2_payload, pdf_path)

        _set_stage(run_id, stage, status="done", step="done", pdf=pdf_path.name)
        await _emit({"phase": "p2", "run_id": run_id, "message": "P2 완료", "level": "success"})

    except Exception as exc:
        _set_stage(run_id, stage, status="error", step="error", error=str(exc))
        await _emit({"phase": "p2", "run_id": run_id, "message": f"P2 오류: {exc}", "level": "error"})


# ── P3: 바이어리스트 ──────────────────────────────────────────────────────────

async def _run_p3_v2(run_id: str, product_key: str, companies: list) -> None:
    """P3 바이어리스트 보고서 생성."""
    stage = "p3"
    _set_stage(run_id, stage, status="running", step="build")
    await _emit({"phase": "p3", "run_id": run_id, "message": "P3 보고서 생성 중…", "level": "info"})
    try:
        from datetime import datetime, timezone as _tz_p3
        from analysis.report_p3 import generate_p3_pdf

        p3_data = {
            "product_id":   product_key,
            "trade_name":   product_key,
            "country":      "Poland",
            "country_name": "폴란드",
            "generated_at": datetime.now(_tz_p3.utc).strftime("%Y-%m-%d"),
            "companies":    companies,
        }

        _reports_dir = ROOT / "reports"
        _reports_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = _reports_dir / f"p3_{product_key}_{run_id}.pdf"
        await asyncio.to_thread(generate_p3_pdf, p3_data, pdf_path)

        _set_stage(run_id, stage, status="done", step="done", pdf=pdf_path.name)
        await _emit({"phase": "p3", "run_id": run_id, "message": "P3 완료", "level": "success"})

    except Exception as exc:
        _set_stage(run_id, stage, status="error", step="error", error=str(exc))
        await _emit({"phase": "p3", "run_id": run_id, "message": f"P3 오류: {exc}", "level": "error"})


# ── 최종 보고서 병합 ──────────────────────────────────────────────────────────

async def _run_final_v2(run_id: str, product_key: str, country_name: str, generated_at: str) -> None:
    """표지 생성 + P2 + P1 + P3 병합 → 최종 보고서."""
    stage = "final"
    _set_stage(run_id, stage, status="running", step="cover")
    await _emit({"phase": "final", "run_id": run_id, "message": "표지 생성 중…", "level": "info"})
    try:
        from analysis.report_cover import generate_cover_pdf
        from analysis.report_final import build_final_report

        _reports_dir = ROOT / "reports"
        _reports_dir.mkdir(parents=True, exist_ok=True)

        # 표지
        cover_path = _reports_dir / f"cover_{product_key}_{run_id}.pdf"
        await asyncio.to_thread(
            generate_cover_pdf,
            country_name,
            generated_at,
            cover_path,
        )

        _set_stage(run_id, stage, step="merge")
        await _emit({"phase": "final", "run_id": run_id, "message": "보고서 병합 중…", "level": "info"})

        final_path = await asyncio.to_thread(
            build_final_report,
            run_id,
            product_key,
            _reports_dir,
        )

        _set_stage(run_id, stage, status="done", step="done", pdf=final_path.name)
        await _emit({"phase": "final", "run_id": run_id, "message": "최종 보고서 완료", "level": "success"})

    except Exception as exc:
        _set_stage(run_id, stage, status="error", step="error", error=str(exc))
        await _emit({"phase": "final", "run_id": run_id, "message": f"최종 보고서 오류: {exc}", "level": "error"})


# ── API 엔드포인트 ────────────────────────────────────────────────────────────

class P1StartBody(BaseModel):
    product_key: str
    run_id: str = ""


class P2StartBody(BaseModel):
    product_key: str
    run_id: str = ""
    p2_data: dict = {}


class P3StartBody(BaseModel):
    product_key: str
    run_id: str = ""
    companies: list = []


class FinalStartBody(BaseModel):
    product_key: str
    run_id: str
    country_name: str = "폴란드"
    generated_at: str = ""


@app.post("/api/v2/p1/start")
async def v2_p1_start(body: P1StartBody) -> JSONResponse:
    """P1 시장조사 파이프라인 시작. run_id 없으면 자동 생성."""
    run_id = body.run_id or _new_run_id()
    if _run_store.get(run_id, {}).get("p1", {}).get("status") == "running":
        raise HTTPException(409, "P1 이미 실행 중")

    from utils.db import fetch_kup_products
    _country = "SG" if body.product_key.startswith("SG_") else "PL"
    try:
        kup_rows = await asyncio.to_thread(fetch_kup_products, _country)
        db_row = next((r for r in kup_rows if r.get("product_id") == body.product_key), None)
    except Exception:
        db_row = None

    asyncio.create_task(_run_p1_v2(run_id, body.product_key, db_row))
    return JSONResponse({"ok": True, "run_id": run_id})


# ── P2 AI 가격 분석 (서버에서 Haiku로 6-시나리오 생성) ───────────────────────

class P2AnalyzeBody(BaseModel):
    product_key: str
    run_id: str
    market_type: str = "both"   # "public" | "private" | "both"
    currency: str = "PLN"
    country_name: str = "폴란드"


async def _run_p2_analyze(run_id: str, product_key: str, currency: str, country_name: str) -> None:
    """Haiku로 6-시나리오 가격 전략 생성 → P2 보고서 PDF."""
    stage = "p2"
    _set_stage(run_id, stage, status="running", step="analyze")
    await _emit({"phase": "p2", "run_id": run_id, "message": "P2 AI 가격 분석 시작", "level": "info"})
    try:
        import os, json as _json
        import anthropic as _ant
        from datetime import datetime, timezone as _tz_p2a
        from analysis.report_p2 import generate_p2_pdf

        api_key = (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_API_KEY","")).strip()
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY 미설정")

        # P1 결과에서 trade_name / key_factors 추출
        p1_info = _run_store.get(run_id, {}).get("p1", {})
        p1_result: dict = p1_info.get("result") or {}
        trade_name = p1_result.get("trade_name") or product_key
        inn        = p1_result.get("inn") or ""
        kf         = p1_result.get("key_factors") or {}
        macro_sum  = kf.get("macro_summary") or p1_result.get("rationale", "")

        # 환율 가져오기 (yfinance 폴백)
        try:
            import yfinance as _yf
            if currency == "PLN":
                fx_to_usd = float(_yf.Ticker("PLNUSD=X").fast_info.last_price)
            else:
                fx_to_usd = 1.0
        except Exception:
            fx_to_usd = 0.245  # PLN→USD 폴백

        # Haiku로 6-시나리오 생성
        _set_stage(run_id, stage, step="haiku")
        await _emit({"phase": "p2", "run_id": run_id, "message": "Claude Haiku — 가격 전략 생성 중", "level": "info"})

        prompt = f"""당신은 제약 수출 가격 전략 전문가입니다.
제품: {trade_name} ({inn})
국가: {country_name} (통화: {currency}, USD 환율: 1 {currency} = {fx_to_usd:.4f} USD)
거시시장: {macro_sum[:500]}

아래 JSON 형식으로 {country_name} 시장의 수출가격 전략을 작성하세요.
- 모든 가격은 {currency} 기준
- FOB 역산식 포함 (현지가 → GST/VAT 제거 → 병원마진 제거 → 수입유통비 제거 → USD 환산)
- 경쟁사 가격 참고하여 저가진입/기준가/프리미엄 3단계 구분
- 정확한 숫자 추산 (실제 시장 데이터 기반)

{{
  "market_summary": "거시시장 1-2문장",
  "base_price_local": 숫자,
  "base_price_usd": 숫자,
  "pricing_method": "AI 분석 (Claude Haiku) — 현지 경쟁사 가격 참고",
  "competitors": [
    {{"company": "회사명", "product": "제품명", "ingredient": "성분", "price_local": "가격범위", "price_usd": "USD환산", "source": "출처"}}
  ],
  "public_data_source": "공공조달 출처",
  "private_data_source": "민간시장 출처",
  "public_scenarios": {{
    "low":     {{"price_local": 숫자, "price_usd": 숫자, "rationale": "근거 2-3문장", "fob_formula": "역산식", "fob_usd": 숫자}},
    "base":    {{"price_local": 숫자, "price_usd": 숫자, "rationale": "근거", "fob_formula": "역산식", "fob_usd": 숫자}},
    "premium": {{"price_local": 숫자, "price_usd": 숫자, "rationale": "근거", "fob_formula": "역산식", "fob_usd": 숫자}}
  }},
  "private_scenarios": {{
    "low":     {{"price_local": 숫자, "price_usd": 숫자, "rationale": "근거", "fob_formula": "역산식", "fob_usd": 숫자}},
    "base":    {{"price_local": 숫자, "price_usd": 숫자, "rationale": "근거", "fob_formula": "역산식", "fob_usd": 숫자}},
    "premium": {{"price_local": 숫자, "price_usd": 숫자, "rationale": "근거", "fob_formula": "역산식", "fob_usd": 숫자}}
  }}
}}

JSON만 반환하세요."""

        client = _ant.Anthropic(api_key=api_key)
        msg = await asyncio.to_thread(
            lambda: client.messages.create(
                model="claude-haiku-4-5",
                max_tokens=2000,
                messages=[{"role": "user", "content": prompt}],
            )
        )
        raw = msg.content[0].text.strip()
        # JSON 추출
        start = raw.find("{"); end = raw.rfind("}") + 1
        p2_result = _json.loads(raw[start:end])

        # P2 PDF 생성
        _set_stage(run_id, stage, step="pdf")
        gen_at = datetime.now(_tz_p2a.utc).strftime("%Y-%m-%d")
        p2_data = {
            "product_id":            product_key,
            "trade_name":            trade_name,
            "inn":                   inn,
            "country":               "Poland",
            "country_name":          country_name,
            "currency":              currency,
            "fx_to_usd":             fx_to_usd,
            "generated_at":          gen_at,
            **p2_result,
        }

        _reports_dir = ROOT / "reports"
        _reports_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = _reports_dir / f"p2_{product_key}_{run_id}.pdf"
        await asyncio.to_thread(generate_p2_pdf, p2_data, pdf_path)

        # 프론트 표시용 카드 데이터
        price_cards = {
            "public":  p2_result.get("public_scenarios", {}),
            "private": p2_result.get("private_scenarios", {}),
            "currency": currency,
            "base_price_local": p2_result.get("base_price_local"),
            "base_price_usd":   p2_result.get("base_price_usd"),
            "competitors":      p2_result.get("competitors", []),
        }

        _set_stage(run_id, stage, status="done", step="done",
                   pdf=pdf_path.name, price_cards=price_cards, result=p2_result)
        await _emit({"phase": "p2", "run_id": run_id, "message": "P2 완료", "level": "success"})

    except Exception as exc:
        _set_stage(run_id, stage, status="error", step="error", error=str(exc))
        await _emit({"phase": "p2", "run_id": run_id, "message": f"P2 오류: {exc}", "level": "error"})


@app.post("/api/v2/p2/analyze")
async def v2_p2_analyze(body: P2AnalyzeBody) -> JSONResponse:
    """P2 AI 가격 분석 시작. P1 done 상태 필요."""
    run_id = body.run_id
    if not run_id:
        raise HTTPException(400, "run_id 필요")
    if _run_store.get(run_id, {}).get("p2", {}).get("status") == "running":
        raise HTTPException(409, "P2 이미 실행 중")
    asyncio.create_task(_run_p2_analyze(run_id, body.product_key, body.currency, body.country_name))
    return JSONResponse({"ok": True, "run_id": run_id})


@app.get("/api/v2/p2/cards/{run_id}")
async def v2_p2_cards(run_id: str) -> JSONResponse:
    """P2 가격 카드 데이터 반환 (프론트 렌더링용)."""
    p2 = _run_store.get(run_id, {}).get("p2", {})
    if p2.get("status") != "done":
        raise HTTPException(404, "P2 미완료")
    return JSONResponse(p2.get("price_cards") or {})


@app.post("/api/v2/p2/start")
async def v2_p2_start(body: P2StartBody) -> JSONResponse:
    """P2 가격전략 보고서 생성 시작."""
    run_id = body.run_id or _new_run_id()
    if _run_store.get(run_id, {}).get("p2", {}).get("status") == "running":
        raise HTTPException(409, "P2 이미 실행 중")
    asyncio.create_task(_run_p2_v2(run_id, body.product_key, body.p2_data))
    return JSONResponse({"ok": True, "run_id": run_id})


@app.post("/api/v2/p3/start")
async def v2_p3_start(body: P3StartBody) -> JSONResponse:
    """P3 바이어리스트 보고서 생성 시작."""
    run_id = body.run_id or _new_run_id()
    if _run_store.get(run_id, {}).get("p3", {}).get("status") == "running":
        raise HTTPException(409, "P3 이미 실행 중")
    asyncio.create_task(_run_p3_v2(run_id, body.product_key, body.companies))
    return JSONResponse({"ok": True, "run_id": run_id})


@app.post("/api/v2/final/start")
async def v2_final_start(body: FinalStartBody) -> JSONResponse:
    """최종 보고서 병합 시작. P1+P2+P3 모두 done 상태여야 함."""
    run_id = body.run_id
    run = _run_store.get(run_id, {})

    not_done = [
        stage for stage in ("p1", "p2", "p3")
        if run.get(stage, {}).get("status") != "done"
    ]
    if not_done:
        raise HTTPException(
            400,
            f"다음 단계가 아직 완료되지 않았습니다: {', '.join(not_done).upper()}",
        )

    from datetime import datetime, timezone as _tz_fin
    gen_at = body.generated_at or datetime.now(_tz_fin.utc).strftime("%Y-%m-%d")
    asyncio.create_task(_run_final_v2(run_id, body.product_key, body.country_name, gen_at))
    return JSONResponse({"ok": True, "run_id": run_id})


@app.get("/api/v2/status/{run_id}")
async def v2_run_status(run_id: str) -> JSONResponse:
    """run_id 전체 상태 조회."""
    run = _run_store.get(run_id)
    if not run:
        return JSONResponse({"run_id": run_id, "stages": {}, "all_done": False})

    all_done = all(
        run.get(s, {}).get("status") == "done"
        for s in ("p1", "p2", "p3")
    )
    return JSONResponse({
        "run_id":   run_id,
        "stages":   run,
        "all_done": all_done,
    })


@app.get("/api/v2/download/{run_id}/final")
async def v2_download_final(run_id: str) -> Any:
    """최종 보고서 다운로드."""
    run   = _run_store.get(run_id, {})
    final = run.get("final", {})
    if final.get("status") != "done" or not final.get("pdf"):
        raise HTTPException(404, "최종 보고서 미생성")
    pdf_path = ROOT / "reports" / final["pdf"]
    if not pdf_path.is_file():
        raise HTTPException(404, "PDF 파일 없음")
    return FileResponse(
        str(pdf_path),
        media_type="application/pdf",
        filename=pdf_path.name,
        content_disposition_type="attachment",
    )


@app.get("/api/v2/download/{run_id}/{stage}")
async def v2_download_stage(run_id: str, stage: str) -> Any:
    """개별 단계 PDF 다운로드 (stage: p1/p2/p3/cover)."""
    if stage not in ("p1", "p2", "p3", "cover", "final"):
        raise HTTPException(400, "유효하지 않은 stage")
    run  = _run_store.get(run_id, {})
    info = run.get(stage, {})
    if info.get("status") != "done" or not info.get("pdf"):
        raise HTTPException(404, f"{stage.upper()} PDF 미생성")
    pdf_path = ROOT / "reports" / info["pdf"]
    if not pdf_path.is_file():
        raise HTTPException(404, "PDF 파일 없음")
    return FileResponse(
        str(pdf_path),
        media_type="application/pdf",
        filename=pdf_path.name,
        content_disposition_type="inline",
    )


@app.get("/")
async def index() -> FileResponse:
    index_path = STATIC / "index.html"
    if not index_path.is_file():
        raise HTTPException(status_code=404, detail="index.html 없음")
    return FileResponse(index_path)


@app.get("/frontend3")
async def frontend3() -> FileResponse:
    path = STATIC / "frontend3.html"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="frontend3.html 없음")
    return FileResponse(path)


app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


def main() -> None:
    import os
    import uvicorn

    parser = argparse.ArgumentParser(description="Poland 분석 대시보드")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", DEFAULT_PORT)))
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()

    if args.open:
        def _open_later() -> None:
            time.sleep(1.0)
            webbrowser.open(f"http://127.0.0.1:{args.port}/")
        threading.Thread(target=_open_later, daemon=True).start()

    print(f"\n  ▶ 대시보드: http://127.0.0.1:{args.port}/\n")
    uvicorn.run(app, host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
