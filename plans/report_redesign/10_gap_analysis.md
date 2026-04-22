# 10. 현재 상태 vs SG 양식 — 갭 분석

> Phase B: 현재 코드·DB·크롤러가 무엇을 가지고 있고, [01~05 spec](.)을 만족시키기 위해 무엇이 부족한지 정리.

## 1. 파이프라인 개요

### 현재 구조
```
제품 선택 → /api/analyze (Claude+Perplexity)
          → /api/pipeline/{product} (크롤링)
          → /api/report (PDF 생성, ReportLab)
          → /api/p2/report (가격전략 PDF, ReportLab)
          → /api/buyers/run (바이어 발굴)
```

### SG 스펙 요구사항
```
제품 선택 → 시장조사 버튼 (P1) → .docx P1
          → AI 가격 산출 버튼 (P2) → 공공/민간 시나리오 .docx P2
          → 바이어 발굴 버튼 (P3) → TOP10 전원 .docx P3
          → 최종 보고서 다운로드 (all run_id done) → 병합 .docx
```

**핵심 갭:** 현재 **DOCX 생성 0%, PDF 100%**. SG 양식은 전부 DOCX 기준.

## 2. 진입점 (report_generator.py)

| 함수 | 라인 | 역할 | SG 스펙 대비 |
|------|-----|------|-------------|
| `build_report()` | L136 | 제품별 2페이지 리포트 dict 조립 | **재사용 가능** (구조체 확장 필요) |
| `render_pdf()` | L408 | ReportLab PDF 렌더 | ❌ DOCX 버전 신규 필요 |
| `render_p2_pdf()` | L790 | P2 가격 전략 PDF 렌더 | ❌ DOCX 버전 신규 필요 |
| (없음) | — | 바이어 DOCX 렌더 | ❌ 신규 필요 |
| (없음) | — | 표지 생성 | ❌ 신규 필요 |
| (없음) | — | 최종 병합 | ❌ 신규 필요 |

**확인 결과:** `grep python-docx` 결과 = **0건**. 전체 PDF 렌더는 ReportLab 기반 (`canvas`/reportlab 패턴 17건).

## 3. FastAPI 엔드포인트 (frontend/server.py)

### 보고서 관련 현존
| 경로 | 라인 | 용도 |
|------|-----|------|
| `POST /api/analyze` | L116 | 제품 분석 시작 |
| `GET  /api/analyze/status` | L157 | 진행 상태 |
| `GET  /api/analyze/result` | L144 | 결과 JSON |
| `POST /api/report` | L574 | PDF 생성 잡 시작 |
| `GET  /api/report/status` | L603 | 진행률 |
| `GET  /api/report/download` | L615 | PDF 다운로드 |
| `POST /api/p2/report` | L654 | P2 PDF |
| `POST /api/p2/pipeline` | L978 | P2 크롤+산출 |
| `POST /api/buyers/run` | L1239 | 바이어 발굴 |
| `GET  /api/buyers/status` | L1258 | 바이어 진행률 |

### 신설 필요
| 경로 | 용도 |
|------|-----|
| `POST /api/reports/p1` | 시장조사 DOCX 생성 (run_id 생성·리턴) |
| `POST /api/reports/p2` | 가격전략 DOCX 생성 (기존 run_id 재사용) |
| `POST /api/reports/p3` | 바이어 DOCX 생성 (기존 run_id 재사용) |
| `GET  /api/reports/status?run_id=` | P1/P2/P3 각 단계 완료 여부 |
| `GET  /api/reports/download?run_id=&stage=` | 개별 DOCX |
| `GET  /api/reports/final?run_id=` | 표지+P2+P3+P1 병합 DOCX |
| `POST /api/reports/p2/fob-params` | FOB 역산식 요소 편집 (사진 2) |

**채택 결정:** 기존 `/api/p2/*`, `/api/report/*`는 폐기 대신 병행 유지. 신규는 `/api/reports/` 네임스페이스로 격리해 후방 호환.

## 4. DB 스키마 (supabase/schema_sg_tables.sql)

### 현존 테이블 (SG 한정)
- `sg_product_context` — 품목별 분석 캐시 (unique on product_id)
- `sg_cancer_incidence`, `sg_who_eml`, `sg_world_population`, `sg_health_expenditure`, `sg_ghed_expenditure` — 참고 데이터
- `sg_documents` — Supabase Storage 메타
- `sg_market_targets` — 목표 제품 마스터

### 누락 컬럼 (팀원 Australia_1st_logic v1 기준 전원)
| 컬럼 | 목적 | 추가 위치 |
|------|-----|----------|
| `run_id` | P1/P2/P3 연결 식별자 | 신규 `pl_reports_history`, `pl_reports_r2`, `pl_reports_r3` |
| `prompt_version` | 프롬프트 버전 추적 | 동일 |
| `fx_snapshot` | 생성시점 환율 재현 | 동일 |
| `source_snapshot` | Perplexity·크롤 결과 재현 | 동일 |
| `pdf_filename` / `docx_filename` | 실제 파일 경로 | 동일 |

### 최소 확장안
```sql
-- Poland 전용 보고서 이력 테이블
create table if not exists pl_reports_history (
  id                    uuid primary key default gen_random_uuid(),
  run_id                text not null,
  product_id            text not null,
  stage                 text check (stage in ('p1','p2','p3','final')),
  docx_filename         text,
  pdf_filename          text,
  prompt_version        text,
  source_snapshot       jsonb,
  fx_snapshot           jsonb,
  status                text check (status in ('pending','running','done','error')),
  step                  text,
  progress              int default 0,
  error                 text,
  started_at            timestamptz default now(),
  finished_at           timestamptz
);
create index if not exists idx_pl_reports_run on pl_reports_history(run_id);
create index if not exists idx_pl_reports_product on pl_reports_history(product_id, stage);
```

**단기 대안:** 오늘 배포엔 DB 변경 최소화. **메모리 딕셔너리** (`_RUNS: dict[run_id, RunState]`)로 시작하고, DB는 Phase C 이후 반영.

## 5. 분석 엔진

### 현존
| 파일 | 줄 | 역할 |
|------|---|------|
| `analysis/sg_export_analyzer.py` | 1267 | SG 풀 파이프라인 — Claude + Perplexity + HSA 보조 |
| `analysis/uy_export_analyzer.py` | 230 | UY 간단 버전 |
| `analysis/perplexity_references.py` | 244 | 품목별 논문 검색 (8개 SG 제품만 정의) |
| `analysis/buyer_report_generator.py` | 320 | 바이어 파이프라인 |
| `analysis/buyer_scorer.py` | 163 | 8차원 점수 (기업규모/유통실적/GMP/공공채널/민간채널/파트너적합성/한국거래/MAH) |
| `analysis/ahp_matcher.py` | 287 | AHP 매칭 (버이어 순위 결정) |
| `analysis/fob_calculator.py` | 211 | Logic A/B FOB 역산 (3 시나리오 지원) |

### Poland용 신설 필요
| 파일 | 역할 |
|------|-----|
| `utils/pl_macro.py` | Poland 거시 지표 (URPL, NFZ, VAT 8%, eZamówienia) |
| `analysis/pl_export_analyzer.py` | 또는 `sg_export_analyzer`를 제품/국가 파라미터화 |
| `utils/pl_registry.py` | URPL 의약품 등록 DB 크롤러 (HSA 유사) |
| `utils/pl_procurement.py` | eZamówienia 공공조달 가격 크롤러 |
| `utils/pl_pharmacies.py` | 민간 약국 시장가 수집 (옵션) |

**판단:** 오늘 배포 기준, 크롤러 신설은 비현실적. 첫 배포는 **Perplexity + 정적 macro fallback** 조합으로 Poland 보고서 가능하게 하고, DB 적재·크롤러는 다음 스프린트.

## 6. 바이어 파이프라인

### 현존 점수 차원 (`buyer_scorer.py`)
- 기업규모, 유통실적, GMP, 공공채널, 민간채널, 파트너적합성, 한국거래, MAH → **8개**

### SG 스펙의 5요소 (사진 1 체크박스)
- ① 매출규모 ② 파이프라인 ③ 제조소 보유 ④ 수입 경험 ⑤ 약국체인 운영

### 매핑
| 스펙 요소 | 현재 대응 |
|----------|----------|
| ① 매출규모 | ≈ 기업규모 |
| ② 파이프라인 | ≈ 파트너적합성 (CPHI 등록제품) |
| ③ 제조소 보유 | ≈ GMP |
| ④ 수입 경험 | ≈ 유통실적 + 한국거래 |
| ⑤ 약국체인 운영 | ≈ 민간채널 |

**결정:** 기존 8차원 유지하되, 프론트 체크박스는 5개(스펙 준수)로 노출 → 백엔드에서 5→8 매핑해서 재정렬 계산. 상세 출력은 **SG 스펙의 5개 항목 형식**을 그대로 사용.

### TOP10 전원 상세 출력
- **현재 가정:** PDF는 TOP10 전체 생성하되 첫 몇 개만 상세 (확인 필요)
- **요구:** TOP10 전원 상세 (스펙 명시)
- **처리:** DOCX 렌더러에서 상위 10건 모두 `render_buyer_detail_block` 호출

## 7. 가격 전략

### 현존 (`fob_calculator.py`)
- Logic A (공공): `FOB = award × (1-duty) × (1-logistics) × (1-margin) × (1-buffer)`
- Logic B (민간): 동일 공식, 파라미터만 변경
- 3 시나리오: low / base / high

### SG 스펙 대비
| 스펙 | 현재 |
|------|-----|
| 공공/민간 분리 | ✓ |
| 저가/기준/프리미엄 3단 | ✓ |
| FOB 역산식 서술 | ✓ 내부 계산만, 보고서 본문 서술 문장 생성 없음 |
| UI에서 역산식 요소 편집 (사진 2) | ❌ |
| 편집 가능 요소 (에이전트 수수료·운임·조달청 입찰·GPO) | ❌ |
| 사용자 추가/삭제/수정 | ❌ |

**신설 필요:**
- `POST /api/reports/p2/fob-params`: `{run_id, market: public|private, options: [{name, type: pct|mult|fixed, value}]}`
- 프론트 모달: 카드 클릭 → 요소 목록 + 입력 폼 + 결과 자동 재계산
- 역산식 서술 템플릿: `{통화} {price} ÷ (1+{VAT%}) ÷ (1+{margin%}) ÷ (1+{import%}) × 환율({fx}) ≈ USD {fob}`

## 8. Perplexity 통합

### 현존 (`utils/perplexity_searcher.py`, `analysis/perplexity_references.py`)
- 모델: `sonar`
- 쿼리: SG 전용 8제품 하드코딩
- 결과 파싱: 정규식 기반 제목·URL 추출

### 갭
- Poland용 쿼리 템플릿 없음
- 결측 시 `-` 처리 정책 없음
- `source_snapshot`에 기록하는 로직 없음

### 신설 필요
```python
# utils/pl_perplexity_queries.py
MARKET_QUERIES = {
    'macro': '폴란드 의약품 시장 규모 2024 IQVIA EBIM',
    'regulation_urpl': 'Poland URPL {inn} registration status 2024',
    'reimbursement_nfz': 'Poland NFZ Refundacja {inn} price 2025',
    'competitors': 'Poland pharmacy price {brand} {inn} 2025',
    'risks': 'Poland {inn} patent expiry clinical trial timeline',
}
```

## 9. Poland 특화 코드 존재 여부

| 검색어 | 결과 |
|--------|-----|
| `Poland` | 주로 README·프로젝트명, 코드 로직 0 |
| `PLN` | 없음 |
| `NFZ` | 없음 |
| `URPL` | 없음 |
| `eZamówienia` | 없음 |

**결론:** Poland 전용 코드는 **전무**. SG/UY 코드의 제품·국가 하드코딩 값을 모두 Poland용으로 분기/치환해야 함.

## 10. DOCX 생성 기반 구축 필요

### 현재
- ReportLab PDF 렌더러만 존재 (`report_generator.py`)
- `python-docx` 미사용

### 신설 파일 (신규)
```
utils/docx/
  __init__.py
  styles.py           # 한글 고딕체, Heading 스타일, 표 스타일
  cover.py            # SG_00 양식
  p1_market.py        # SG_01 양식
  p2_price.py         # SG_02 양식
  p3_buyers.py        # SG_03 양식
  final_merge.py      # SG_final: Document.element.body 병합 + 3통화 재렌더
  helpers.py          # 2열 표, dash-for-missing, fx 변환, run_id 푸터
```

### 의존성
- `requirements.txt`에 `python-docx>=1.1.0` 추가 필요 (현재 없음)

## 11. SUMMARY OF GAPS

| # | 항목 | 현재 | SG 스펙 | 영향 | 예상 LOC |
|---|------|------|---------|------|--------|
| 1 | DOCX 생성 엔진 | ❌ | ✅ 필수 | 모든 보고서 형식 | ~800 |
| 2 | Poland 매크로 | ❌ | ✅ 필수 | 거시 데이터 공백 | ~80 |
| 3 | 표지(P0)+최종 병합 | ❌ | ✅ 필수 | 최종 산출물 | ~250 |
| 4 | run_id 전달·저장 | ❌ | ✅ 필수 | P1/P2/P3 일관성 | ~150 |
| 5 | FOB 파라미터 편집 UI | ❌ | ✅ 필수 | 사용자 시나리오 튜닝 | ~400 (FE 포함) |
| 6 | 공공/민간 토글 UI | ⚠️ 부분 | ✅ 필수 | 시나리오 선택 | ~150 (FE) |
| 7 | 바이어 5요소 체크박스 | ❌ | ✅ 필수 | TOP10 재정렬 | ~150 |
| 8 | 바이어 TOP10 전원 상세 | ⚠️ 확인 | ✅ 필수 | 상세 확장 | ~100 |
| 9 | 한글 고딕체 폰트 | ⚠️ 부분 (ReportLab 내) | ✅ 필수 | 일관성 | ~30 |
| 10 | Perplexity 결측 `-` 처리 | ❌ | ✅ 필수 | 빈값 처리 | ~30 |
| 11 | Perplexity Poland 쿼리 | ❌ | ✅ 필수 | 분석 품질 | ~60 |
| 12 | 3통화 병기 (최종만) | ❌ | ✅ 필수 | 국제 비교 | ~50 |
| 13 | fx_snapshot | ❌ | ✅ 필수 | 재현성 | ~60 |
| 14 | `/api/reports/*` 신규 엔드포인트 | ❌ | ✅ 필수 | FE 연결 | ~300 |
| 15 | DB 스키마 확장 (pl_reports_history) | ❌ | ✅ 권장 | 이력 추적 | ~40 (SQL) + ~150 (Py) |
| 16 | URPL / NFZ / eZamówienia 크롤러 | ❌ | 🟡 옵션 | 1차 배포는 Perplexity로 대체 가능 | ~900 |
| 17 | SG 코드 잔재 제거 | ⚠️ | 🟡 정리 | 혼란 방지 | — |

## 12. 오늘 배포 가능 범위 (최소)

### MUST (배포일 내 반드시)
- (1) DOCX 엔진 최소 구현 — P1/P2/P3/cover/final 각 1함수
- (2) Poland 매크로 정적 fallback
- (3) `/api/reports/*` 엔드포인트 5개 (p1/p2/p3/status/final)
- (4) FE: 3개 버튼 + 최종 다운로드 버튼 연결
- (5) run_id 인메모리 관리
- (9) 한글 고딕체 font embed

### SHOULD
- (7/8) 바이어 5요소 체크박스 + TOP10 전원
- (10) 결측 `-`
- (12) 3통화 병기

### CAN WAIT (다음 스프린트)
- (5) FOB 역산식 편집 UI → 읽기 전용 보여주기만
- (6) 공공/민간 토글 → 기본 둘 다 생성
- (11) Perplexity Poland 쿼리 최적화 → SG 템플릿 재사용
- (13/15) fx_snapshot / DB 스키마
- (16) 크롤러 신설
- (17) SG 정리

## 13. 다음 액션 (Phase C)

1. [20_implementation_plan.md](20_implementation_plan.md) 작성:
   - 위 MUST 항목들을 실제 파일·함수 단위로 분해
   - 각 항목 완료 기준(DoD) 명시
   - 의존관계 그래프 (DB → 엔진 → API → FE)
2. 사용자 승인 받으면 Phase D 코드 구현 시작
