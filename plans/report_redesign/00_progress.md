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

### Phase C — 구현 계획
- [ ] run_id 도입 설계 (팀원 Australia_1st_logic v1 반영)
- [ ] DB 스키마 최소 확장안 작성
- [ ] Anthropic 프롬프트 v2 설계 (Perplexity 수집 → Haiku 점검 → Haiku 작성)
- [ ] [20_implementation_plan.md](20_implementation_plan.md) 작성 후 사용자 승인

### Phase D — 코드 구현
- [ ] run_id 저장/전달 경로 연결
- [ ] P1 (시장조사) 생성기 교체
- [ ] P2 (가격전략) 생성기 교체 + 공공/민간 시나리오 + FOB 역산식 편집 UI
- [ ] P3 (바이어) 생성기 교체 + TOP10 상세 전원
- [ ] 최종 병합 API (표지 + P2 + P3 + P1)
- [ ] 한글 고딕체 폰트 적용
- [ ] Perplexity 결측값 "-" 처리 정책 일괄 적용

### Phase E — 배포
- [ ] 로컬 테스트 (시장조사·가격·바이어 3개 버튼 end-to-end)
- [ ] Render 환경변수 확인 (진행.md 안 `deploy_env.md` 참고)
- [ ] Render 재배포

## 현재 체크포인트
- **완료**: Phase A (spec 문서 6개), Phase B (갭 분석)
- **다음 액션**: **사용자 확인 대기** — [10_gap_analysis.md](10_gap_analysis.md)의 "12. 오늘 배포 가능 범위" 섹션 MUST/SHOULD/CAN WAIT 스코프에 대한 사용자 승인 필요
- **블로커**: 스코프 확정 전까지는 구현 시작 불가 (오늘 배포 분량이 매우 크기 때문)
- **재시작 가이드**: 새 세션에서는 `plans/report_redesign/` 디렉터리의 모든 파일과 이 00_progress.md의 체크리스트를 먼저 읽고, "다음 액션"에서 이어서 진행

## 중요 결정 사항 기록
- 원본 SG docx는 `temp_docx/`, 언팩은 `temp_unpack/`에 있고 둘 다 .gitignore 처리됨
- 레포는 private github.com/kimye752-create/United_Poland (오늘 배포 예정)
- Supabase service_role 키는 코드에 하드코딩된 상태 유지 (Private이라 허용)
- 배포 환경변수 목록은 render.yaml + 팀 공유 채널 참고
