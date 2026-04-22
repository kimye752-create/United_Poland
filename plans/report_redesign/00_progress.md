# 보고서 양식 재설계 진행 상태

> 세션이 중단돼도 이어갈 수 있도록 이 파일에 체크포인트를 업데이트한다.
> 재시작 시 이 파일만 읽으면 현재 위치를 알 수 있어야 한다.

## 최종 목표
- SG 팀 가이드 docx 5종(표지, 시장, 가격, 바이어, 최종) 양식을 Poland 대시보드에 적용
- 백엔드: DB + 크롤링 + Anthropic API(Haiku/Opus) 조합으로 양질의 보고서 생성
- 프론트: 시장조사 / AI 가격산출 / 바이어발굴 3개 버튼이 각 잡을 트리거, 완료 후 최종보고서 병합
- 팀원 가이드: 한글 고딕체, Perplexity 결측값 "-", 최종보고서 순서 = 표지 + 가격 + 바이어 + 시장

## 체크리스트

### Phase A — 양식 분석 ✅ 완료 (2026-04-22)
- [x] docx 5종 worktree로 복사 + unpack
- [x] SG_00 표지 양식 분석 → [04_spec_cover.md](04_spec_cover.md)
- [x] SG_01 시장조사 보고서 분석 → [01_spec_p1_market.md](01_spec_p1_market.md)
- [x] SG_02 가격전략 보고서 분석 → [02_spec_p2_price.md](02_spec_p2_price.md)
- [x] SG_03 바이어 리스트 분석 → [03_spec_p3_buyers.md](03_spec_p3_buyers.md)
- [x] SG 최종 보고서 분석 → [05_spec_final_merge.md](05_spec_final_merge.md)

### Phase B — 현재 상태 갭 분석 ✅ 완료
- [x] 현재 `report_generator.py` 보고서 구조 파악 (ReportLab PDF, 1113줄)
- [x] 현재 DB 스키마 파악 (sg_ 테이블만, run_id/fx_snapshot 부재)
- [x] 현재 Perplexity·크롤러 출력 필드 파악
- [x] 각 spec 파일과 대조하여 [10_gap_analysis.md](10_gap_analysis.md) 작성
- 핵심 결론: DOCX 생성 전무, Poland 특화 코드 0, run_id 개념 없음. 오늘 배포용 MUST 5개 항목으로 스코프 축소 필요

### Phase C — 구현 계획 ✅ 스코프 결정됨 (구현 직행)
- [x] run_id 도입 설계 (팀원 Australia_1st_logic v1 반영)
- [x] SG docx 양식 직접 분석으로 스코프 자체 확정 후 구현 진행

### Phase D — 코드 구현 ✅ 완료 (2026-04-22)
- [x] `analysis/report_styles.py`  — 공통 NanumGothic 폰트·색상·스타일
- [x] `analysis/report_p1.py`      — P1 시장조사 보고서 (5개 섹션, SG 양식 100%)
- [x] `analysis/report_p2.py`      — P2 가격전략 보고서 (공공/민간 시나리오 + FOB 역산식)
- [x] `analysis/report_p3.py`      — P3 바이어리스트 보고서 (TOP10 전원 상세)
- [x] `analysis/report_cover.py`   — 표지 ("폴란드 진출 전략 보고서")
- [x] `analysis/report_final.py`   — 최종 병합 (표지 + P2 + P3 + P1, pypdf)
- [x] `scripts/download_fonts.py`  — NanumGothicBold.ttf 추가
- [x] `frontend/server.py`         — run_id 기반 v2 API 6개 엔드포인트 추가
  - POST /api/v2/p1/start, /p2/start, /p3/start, /final/start
  - GET  /api/v2/status/{run_id}, /download/{run_id}/{stage}
- [x] 단위 테스트 전체 통과 (cover/p1/p2/p3/final PDF 생성 확인)

### Phase E — 배포
- [ ] **[다음 작업]** frontend/static/app.js — v2 API 연결
  - "시장 조사" 버튼 → POST /api/v2/p1/start + run_id sessionStorage 저장
  - "AI 가격 산출" → P2 데이터 구성 후 POST /api/v2/p2/start
  - "바이어 발굴" 완료 콜백 → POST /api/v2/p3/start
  - "최종 보고서 다운로드" → /api/v2/final/start → /download/{run_id}/final
  - 각 버튼 완료 전 비활성화 (run_id 상태 폴링)
- [ ] Render 환경변수 확인
- [ ] Render 재배포

## 현재 체크포인트
- **완료**: Phase A·B·C·D 전체 — 보고서 생성기 6개 파일 구현·테스트 완료
- **다음 액션**: Phase E-1 — `frontend/static/app.js` 수정하여 v2 API 연결
- **재시작 가이드**: 이 파일 읽고 Phase E-1 항목 순서대로 진행

## 중요 결정 사항 기록
- 원본 SG docx는 `temp_docx/`, 언팩은 `temp_unpack/`에 있고 둘 다 .gitignore 처리됨
- 레포는 private github.com/kimye752-create/United_Poland (오늘 배포 예정)
- Supabase service_role 키는 코드에 하드코딩된 상태 유지 (Private이라 허용)
- 배포 환경변수 목록은 render.yaml + 팀 공유 채널 참고
