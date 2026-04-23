"""폴란드 의약품 수출 1공정 분석 엔진.

LLM 우선순위:
  1. Claude API (claude-haiku-4-5-20251001) — 1차 분석·판단·근거 생성
  2. Perplexity API (sonar-pro)           — 보조 규제·시장 검색
  3. 정적 폴백                            — API 미설정 시

폴란드 특화:
  - URPL (Urząd Rejestracji) 의약품 등록청 경로
  - NFZ (Narodowy Fundusz Zdrowia) 국민건강기금 급여 목록 (Refundacja)
  - eZamówienia / TED 공공조달 입찰
  - PLN + USD 이중 가격 표시, VAT 8% (의약품)
  - 폴란드 약국 체인: DOZ, Gemini, Dr.Max, Zdrowie

출력 key_factors 스키마 (_run_p1_v2 매핑용):
  population, gdp_per_capita, pharma_market_size, health_expenditure,
  disease_prevalence, target_market_size, macro_summary,
  registration_status, entry_channel, tariff,
  reference_price, competitor_prices (list of dicts), pricing_note,
  approval_timeline, competition, formulary, sources
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=True)
except ImportError:
    pass


# ── 폴란드 6품목 메타데이터 ────────────────────────────────────────────────────

_PL_PRODUCT_META: dict[str, dict[str, str]] = {
    "PL_cilostazol_cr_200": {
        "product_id":       "PL_cilostazol_cr_200",
        "trade_name":       "Cilostazol CR",
        "inn":              "Cilostazol 200mg SR (서방형)",
        "dosage_form":      "SR Tab",
        "market_segment":   "처방전 의약품",
        "product_type":     "개량신약",
        "atc":              "B01AC23",
        "therapeutic_area": "심혈관계 / 말초혈관질환",
        "urpl_status":      "미등재 (신규 등록 필요)",
        "key_risk":         "Pletal(실로스타졸 IR) 기존 경쟁, 1일 1회 SR 차별성 임상 입증, NFZ Refundacja 급여 등재 불확실성",
    },
    "PL_ciloduo_cilosta_rosuva": {
        "product_id":       "PL_ciloduo_cilosta_rosuva",
        "trade_name":       "Ciloduo",
        "inn":              "Cilostazol + Rosuvastatin 복합제",
        "dosage_form":      "Tab",
        "market_segment":   "처방전 의약품",
        "product_type":     "개량신약",
        "atc":              "B01AC23 + C10AA07",
        "therapeutic_area": "심혈관계",
        "urpl_status":      "미등재 (복합제 신규 등록 필요)",
        "key_risk":         "복합제 URPL 등록 전례 부족, 성분별 별도 허가 요건 가능, 추가 임상 데이터 요구",
    },
    "PL_rosumeg_combigel": {
        "product_id":       "PL_rosumeg_combigel",
        "trade_name":       "Rosumeg Combigel",
        "inn":              "Rosuvastatin + Omega-3",
        "dosage_form":      "Cap",
        "market_segment":   "처방전 의약품",
        "product_type":     "개량신약",
        "atc":              "C10AA07 + C10AX06",
        "therapeutic_area": "이상지질혈증",
        "urpl_status":      "미등재 (신규 등록 필요)",
        "key_risk":         "오메가-3 복합제 폴란드 내 인식 부족, Crestor·Rosuvastatin 제네릭 경쟁, 독립 임상 데이터 요구 가능",
    },
    "PL_atmeg_combigel": {
        "product_id":       "PL_atmeg_combigel",
        "trade_name":       "Atmeg Combigel",
        "inn":              "Atorvastatin + Omega-3",
        "dosage_form":      "Cap",
        "market_segment":   "처방전 의약품",
        "product_type":     "개량신약",
        "atc":              "C10AA05 + C10AX06",
        "therapeutic_area": "이상지질혈증",
        "urpl_status":      "미등재 (신규 등록 필요)",
        "key_risk":         "Lipitor·Atorvastatin 제네릭 가격 경쟁, 복합제 URPL 별도 허가 경로 미정립",
    },
    "PL_gastiin_cr_mosapride": {
        "product_id":       "PL_gastiin_cr_mosapride",
        "trade_name":       "Gastiin CR",
        "inn":              "Mosapride Citrate 15mg SR",
        "dosage_form":      "SR Tab",
        "market_segment":   "처방전 의약품",
        "product_type":     "개량신약",
        "atc":              "A03FA05",
        "therapeutic_area": "소화기계",
        "urpl_status":      "미등재 (신규 등록 필요)",
        "key_risk":         "Mosapride 폴란드 미허가 성분, 기존 위장관 운동 촉진제(Metoclopramide, Domperidone) 경쟁, NFZ 급여 등재 불투명",
    },
    "PL_omethyl_omega3_2g": {
        "product_id":       "PL_omethyl_omega3_2g",
        "trade_name":       "Omethyl",
        "inn":              "Omega-3 Acid Ethyl Esters 2g",
        "dosage_form":      "Pouch",
        "market_segment":   "처방전 의약품",
        "product_type":     "개량신약",
        "atc":              "C10AX06",
        "therapeutic_area": "고중성지방혈증",
        "urpl_status":      "미등재 (신규 등록 필요)",
        "key_risk":         "Lovaza/Omacor(오메가-3 1g Cap) 대비 2g 단일 용량 차별성 입증, Pouch 제형 폴란드 시장 수용성 확인 필요",
    },
}


# ── Perplexity 폴란드 품목별 검색 쿼리 ────────────────────────────────────────

_PL_PERPLEXITY_QUERIES: dict[str, str] = {
    "PL_cilostazol_cr_200": (
        "cilostazol sustained release 200mg URPL Poland registration pathway "
        "NFZ Refundacja reimbursement peripheral artery disease eZamówienia procurement "
        "Polish pharmacy market DOZ Gemini competitor price PLN"
    ),
    "PL_ciloduo_cilosta_rosuva": (
        "cilostazol rosuvastatin fixed dose combination Poland URPL registration "
        "NFZ reimbursement policy cardiovascular combination drug approval Central Eastern Europe "
        "Polish pharmaceutical market 2024"
    ),
    "PL_rosumeg_combigel": (
        "rosuvastatin omega-3 fixed dose combination Poland URPL registration approval "
        "dyslipidemia treatment NFZ formulary reimbursement eZamówienia PLN pricing "
        "statin omega-3 combination European EMA regulatory pathway"
    ),
    "PL_atmeg_combigel": (
        "atorvastatin omega-3 combination Poland pharmaceutical market URPL registration "
        "NFZ Refundacja lipid lowering therapy pricing PLN Polish hospital formulary "
        "IMD incrementally modified drug EMA approval precedent"
    ),
    "PL_gastiin_cr_mosapride": (
        "mosapride Poland URPL registration status prokinetic gastroparesis "
        "NFZ reimbursement gastric motility drug Central Europe regulatory 2024 "
        "metoclopramide domperidone competitor Polish market PLN"
    ),
    "PL_omethyl_omega3_2g": (
        "omega-3 ethyl esters 2g single dose pouch Poland URPL registration "
        "hypertriglyceridemia NFZ Refundacja reimbursement Omacor Lovaza competitor "
        "Polish pharmacy price PLN eZamówienia tender 2024"
    ),
}

_PL_QUERY_FOCUS: dict[str, str] = {
    "PL_cilostazol_cr_200":     "regulatory_pathway",
    "PL_ciloduo_cilosta_rosuva": "regulatory_pathway",
    "PL_rosumeg_combigel":      "regulatory_pathway",
    "PL_atmeg_combigel":        "regulatory_pathway",
    "PL_gastiin_cr_mosapride":  "regulatory_pathway",
    "PL_omethyl_omega3_2g":     "regulatory_pathway",
}


# ── 유틸 ───────────────────────────────────────────────────────────────────────

def _read_env_secret(*names: str) -> str | None:
    for name in names:
        raw = os.environ.get(name)
        if raw is not None and (s := str(raw).strip()):
            return s
    return None


def _claude_model_id() -> str:
    raw = os.environ.get("CLAUDE_ANALYSIS_MODEL", "")
    s = str(raw).strip()
    return s if s else "claude-haiku-4-5-20251001"


def _extract_assistant_text(message: object) -> str:
    parts: list[str] = []
    for block in getattr(message, "content", None) or ():
        if getattr(block, "type", None) == "text":
            t = getattr(block, "text", "") or ""
            if t:
                parts.append(t)
    return "\n".join(parts).strip()


def _parse_json_response(raw: str) -> dict[str, Any] | None:
    """모델 출력에서 JSON 객체 추출."""
    text = (raw or "").strip()
    if not text:
        return None
    decoder = json.JSONDecoder()
    candidates: list[str] = [text]
    if "```" in text:
        for seg in text.split("```"):
            s = seg.strip()
            if s.lower().startswith("json"):
                s = s[4:].lstrip()
            if s.startswith("{"):
                candidates.append(s)
    for cand in candidates:
        start = 0
        while True:
            j = cand.find("{", start)
            if j < 0:
                break
            try:
                obj, _ = decoder.raw_decode(cand, j)
                if isinstance(obj, dict) and "key_factors" in obj:
                    return obj
            except json.JSONDecodeError:
                pass
            start = j + 1
    return None


# ── Perplexity 검색 ────────────────────────────────────────────────────────────

async def _perplexity_search(query: str, api_key: str) -> str | None:
    """Perplexity sonar-pro로 폴란드 규제·시장 정보 검색."""
    try:
        import httpx
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": "sonar-pro",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a pharmaceutical regulatory expert specializing in Poland "
                        "and Central Eastern European markets. Provide factual, concise information "
                        "about URPL drug registration, NFZ reimbursement (Refundacja), eZamówienia "
                        "public procurement, and Polish pharmacy market conditions. "
                        "Include PLN pricing when available. Always cite sources."
                    ),
                },
                {"role": "user", "content": query},
            ],
            "max_tokens": 600,
            "return_citations": True,
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.perplexity.ai/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]
    except Exception:
        return None


# ── Claude 분석 프롬프트 ──────────────────────────────────────────────────────

def _build_pl_analysis_prompt(
    meta: dict[str, Any],
    perplexity_context: str | None,
) -> str:
    """폴란드 시장 전용 Claude 분석 프롬프트.

    key_factors를 dict로 출력 — server.py _run_p1_v2 매핑에 맞춤.
    """
    reg_context = perplexity_context or "미수행"
    product_type = meta.get("product_type", "개량신약")

    return f"""당신은 폴란드(Poland) 의약품 수출 가능성을 분석하는 전문 컨설턴트입니다.
아래 품목에 대해 폴란드 1공정(규제 적합성·시장 진입 가능성) 관점에서 분석하세요.

사실 우선순위:
1) URPL(Urząd Rejestracji Produktów Leczniczych) 등록청 공식 자료
2) NFZ(Narodowy Fundusz Zdrowia) Refundacja 급여 목록 및 환급 정책
3) eZamówienia / TED 공공조달 이력
4) Perplexity 실시간 컨텍스트 (있을 때만 보강)
5) 일반 추론

## 품목 정보
- 브랜드명: {meta['trade_name']}
- INN(성분): {meta['inn']}
- ATC 코드: {meta.get('atc', '미확인')}
- 제형: {meta['dosage_form']}
- 제품 유형: {product_type}
- 시장 세그먼트: {meta['market_segment']}
- 치료 영역: {meta.get('therapeutic_area', '미지정')}
- URPL 등재 상태: {meta.get('urpl_status', '미확인')}
- 주요 리스크: {meta.get('key_risk', '미확인')}

## 실시간 규제·시장 정보 (Perplexity)
{reg_context}

## 분석 과제
1. URPL 의약품 등록 경로 (신규 NDA / 공인 복합제 / 유럽 EMA 상호 인정 MRP/DCP)
2. NFZ Refundacja 급여 목록 등재 가능성 및 환급 수준 (PLN 기준)
3. eZamówienia 공공조달 입찰 가능성 및 병원 처방 채널 접근 전략
4. 폴란드 약국 체인 (DOZ, Gemini, Dr.Max, Zdrowie) 민간 시장 접근 전략
5. PLN 약가 수준 및 USD 환산 수출가격 (VAT 8% 감안)
6. 경쟁품 분석 및 가격 포지셔닝 (저가 진입 / 기준가 / 프리미엄)

▶ 출력 형식 규칙:
- 줄바꿈, 불릿 기호, 번호 목록 사용 금지 (산문 형태 유지)
- "불가능", "확인 불가" 같은 단정적 결핍 표현 대신 "현재 확보된 데이터 기준" 등 사용
- 각 서술 필드는 2~3문장으로 작성

반드시 아래 JSON 형식으로만 응답하세요 (다른 텍스트 없이):
{{
  "verdict": "적합" | "부적합" | "조건부",
  "verdict_en": "SUITABLE" | "UNSUITABLE" | "CONDITIONAL",
  "rationale": "<한 문단 요약. 폴란드 시장 맥락 포함. 최대 320자>",
  "basis_market_medical": "<시장/의료 근거 2~3문장. URPL·NFZ 언급>",
  "basis_regulatory": "<URPL 등록 경로·요건 2~3문장>",
  "basis_trade": "<무역/유통 근거. PLN 가격·eZamówienia 언급 포함>",
  "key_factors": {{
    "population": "<폴란드 인구. 예: 약 3,800만 명 (2024, GUS)>",
    "gdp_per_capita": "<1인당 GDP. 예: $21,300 (2024, IMF)>",
    "pharma_market_size": "<의약품 시장 규모. 예: 약 $100억 (2024, IQVIA)>",
    "health_expenditure": "<1인당 의료비 지출. 예: $1,200/년 (2023, OECD)>",
    "disease_prevalence": "<해당 치료영역 유병률/시장 규모. 예: 폴란드 심혈관 질환자 수 등>",
    "target_market_size": "<이 품목 타깃 시장 규모. 예: 폴란드 항고지혈증 시장 $X억>",
    "macro_summary": "<폴란드 제약 시장 전반 2~3문장 요약>",
    "registration_status": "<URPL 등록 상태 및 예상 경로>",
    "entry_channel": "<권장 진입 채널: NFZ 급여·공공조달(eZamówienia)·민간약국(DOZ 등)>",
    "tariff": "<수입 관세율. 예: EU 회원국 → 0% (EU 내 자유무역), 비EU 원산지 시 관세 언급>",
    "reference_price": "<폴란드 시장 참고가. PLN 및 USD 병기. 예: PLN XX (~$X.XX)>",
    "competitor_prices": [
      {{"name": "<경쟁품 브랜드명>", "price": "<PLN 가격>", "note": "<비고>"}},
      {{"name": "<경쟁품2>", "price": "<PLN 가격>", "note": "<비고>"}}
    ],
    "pricing_note": "<가격 전략 비고. 저가진입/기준가/프리미엄 포지셔닝 조언>",
    "approval_timeline": "<URPL 등록 예상 소요 기간. 예: 12~18개월>",
    "competition": "<주요 경쟁 구도 2~3문장>",
    "formulary": "<NFZ Refundacja 급여 등재 전망 2~3문장>",
    "sources": [
      {{"name": "<출처명>", "url": "<URL 또는 '공개 자료'>"}},
      {{"name": "<출처명2>", "url": "<URL>"}}
    ]
  }},
  "entry_pathway": "<권장 진입 경로: URPL NDA / EMA MRP·DCP / 직접 등록>",
  "price_positioning": "<가격 포지셔닝 2~3문장. PLN 기준 시장 가격 반영>",
  "risks_conditions": "<진입 리스크·조건 2~3문장. URPL 등록 리스크·NFZ 급여 불확실성 포함>",
  "confidence_note": "<판단 근거 신뢰도>"
}}"""


# ── Claude 호출 ───────────────────────────────────────────────────────────────

async def _claude_analyze(
    meta: dict[str, Any],
    api_key: str,
    *,
    perplexity_context: str | None = None,
    model: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Claude로 폴란드 수출 적합성 분석."""
    try:
        import anthropic
    except ImportError:
        return None, "anthropic 패키지 미설치"

    resolved_model = (model or "").strip() or _claude_model_id()
    prompt = _build_pl_analysis_prompt(meta, perplexity_context)

    def _sync_call() -> tuple[dict[str, Any] | None, str | None]:
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=60.0)
            response = client.messages.create(
                model=resolved_model,
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = _extract_assistant_text(response)
            if not raw:
                return None, "empty_model_text"
            parsed = _parse_json_response(raw)
            if parsed is None:
                head = raw[:160].replace("\n", " ")
                return None, f"json_parse_failed(len={len(raw)} head={head!r})"
            return parsed, None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"[:400]

    return await asyncio.wait_for(asyncio.to_thread(_sync_call), timeout=90.0)


# ── 정적 폴백 key_factors ─────────────────────────────────────────────────────

def _static_key_factors(meta: dict[str, Any]) -> dict[str, Any]:
    """API 미설정/실패 시 사용하는 폴란드 정적 폴백."""
    trade = meta.get("trade_name", "")
    inn = meta.get("inn", "")
    return {
        "population":        "약 3,800만 명 (2024, GUS)",
        "gdp_per_capita":    "$21,300 (2024, IMF)",
        "pharma_market_size": "약 $100억 (2024, IQVIA)",
        "health_expenditure": "$1,200/년 (2023, OECD 추산)",
        "disease_prevalence": f"{meta.get('therapeutic_area', '해당 치료영역')} 관련 유병률 데이터 확인 필요",
        "target_market_size": "추가 조사 필요",
        "macro_summary": (
            "폴란드는 중동부 유럽 최대 의약품 시장으로 인구 약 3,800만 명 규모이며 "
            "의약품 수입 의존도는 약 70%에 달합니다. "
            "EU 회원국으로 EMA 상호인정 절차(MRP/DCP)를 통한 신속 등록 경로 활용이 가능합니다."
        ),
        "registration_status": f"URPL 미등재 — {trade}({inn}) 신규 등록 필요",
        "entry_channel":       "URPL 신규 등록 후 NFZ Refundacja 급여 신청 또는 민간 약국 유통",
        "tariff":              "한국산: MFN 관세 적용 (의약품류 0~6.5%), EU-Korea FTA 협정 관세 0%",
        "reference_price":     "현지 동일 성분 참고가 조사 필요 (PLN 기준)",
        "competitor_prices":   [],
        "pricing_note":        "NFZ 급여 등재 시 고시가 통제, 민간 시장 자유가. PLN/USD 환율 변동 고려 필요.",
        "approval_timeline":   "URPL 신규 등록 약 12~24개월 (EMA MRP/DCP 활용 시 단축 가능)",
        "competition":         f"{trade} 동일 성분 경쟁품 조사 필요. 폴란드 내 제네릭 시장 점유율 높음.",
        "formulary":           "NFZ Refundacja 급여 목록 등재 신청 가능 — 등재 여부는 비용효과 평가(HTA) 결과에 따라 결정.",
        "sources": [
            {"name": "URPL (Urząd Rejestracji)", "url": "https://www.urpl.gov.pl/"},
            {"name": "NFZ Refundacja", "url": "https://www.nfz.gov.pl/"},
            {"name": "eZamówienia", "url": "https://ezamowienia.gov.pl/"},
        ],
    }


# ── 메인 분석 함수 ────────────────────────────────────────────────────────────

async def analyze_product(
    product_id: str,
    db_row: dict[str, Any] | None = None,
    *,
    use_perplexity: bool = True,
) -> dict[str, Any]:
    """단일 품목 폴란드 수출 적합성 분석.

    Returns:
        분석 결과 dict — key_factors가 dict 형태로 포함됨 (_run_p1_v2 호환)
    """
    meta = _PL_PRODUCT_META.get(product_id)
    if meta is None:
        return {
            "product_id":   product_id,
            "error":        f"알 수 없는 product_id: {product_id}",
            "key_factors":  _static_key_factors({"trade_name": product_id, "inn": ""}),
            "analyzed_at":  datetime.now(timezone.utc).isoformat(),
        }

    claude_key = _read_env_secret("CLAUDE_API_KEY", "ANTHROPIC_API_KEY")
    perplexity_key = _read_env_secret("PERPLEXITY_API_KEY") if use_perplexity else None
    claude_model_id = _claude_model_id()
    claude_error_detail: str | None = None

    result: dict[str, Any] | None = None
    analysis_model = "static_fallback"
    analysis_error: str | None = None

    # Step 1: 먼저 Perplexity 검색 (폴란드 시장 데이터 보강)
    perplexity_context: str | None = None
    if perplexity_key:
        query = _PL_PERPLEXITY_QUERIES.get(product_id, "")
        if query:
            perplexity_context = await _perplexity_search(query, perplexity_key)

    # Step 2: Claude 1차 분석
    if claude_key:
        result, claude_error_detail = await _claude_analyze(
            meta, claude_key,
            perplexity_context=perplexity_context,
            model=claude_model_id,
        )
        if result:
            analysis_model = (
                f"{claude_model_id}+perplexity" if perplexity_context
                else claude_model_id
            )

    # API 미설정/실패 폴백
    if result is None:
        no_api = not bool(claude_key)
        analysis_error = "no_api_key" if no_api else "claude_failed"
        result = {
            "verdict":              None,
            "verdict_en":           None,
            "rationale": (
                "Claude API 키 미설정 — CLAUDE_API_KEY 또는 ANTHROPIC_API_KEY "
                "환경변수를 설정하면 실제 분석이 실행됩니다."
                if no_api else
                "Claude API 분석 실패 — API 키를 확인하거나 잠시 후 다시 시도하세요."
            ),
            "basis_market_medical": "",
            "basis_regulatory":     "",
            "basis_trade":          "",
            "key_factors":          _static_key_factors(meta),
            "entry_pathway":        "",
            "price_positioning":    "",
            "risks_conditions":     "",
            "confidence_note":      "API 미설정" if no_api else "분석 실패",
        }
    else:
        # key_factors가 dict가 아니면 폴백으로 교체
        kf = result.get("key_factors")
        if not isinstance(kf, dict):
            result["key_factors"] = _static_key_factors(meta)

    # key_factors 내 누락 필드 보완
    kf = result.get("key_factors") or {}
    static = _static_key_factors(meta)
    for field, default_val in static.items():
        if not kf.get(field):
            kf[field] = default_val
    result["key_factors"] = kf

    return {
        "product_id":           product_id,
        "trade_name":           meta["trade_name"],
        "inn":                  meta["inn"],
        "market_segment":       meta["market_segment"],
        "product_type":         meta.get("product_type", ""),
        "urpl_status":          meta.get("urpl_status", ""),
        "verdict":              result.get("verdict"),
        "verdict_en":           result.get("verdict_en"),
        "rationale":            result.get("rationale", ""),
        "basis_market_medical": result.get("basis_market_medical", ""),
        "basis_regulatory":     result.get("basis_regulatory", ""),
        "basis_trade":          result.get("basis_trade", ""),
        "key_factors":          result.get("key_factors", {}),
        "entry_pathway":        result.get("entry_pathway", ""),
        "price_positioning":    result.get("price_positioning", ""),
        "risks_conditions":     result.get("risks_conditions", ""),
        "sources":              (result.get("key_factors") or {}).get("sources") or result.get("sources") or [],
        "confidence_note":      result.get("confidence_note", ""),
        "analysis_model":       analysis_model,
        "analysis_error":       analysis_error,
        "claude_model_id":      claude_model_id,
        "claude_error_detail":  claude_error_detail if analysis_error == "claude_failed" else None,
        "analyzed_at":          datetime.now(timezone.utc).isoformat(),
    }
