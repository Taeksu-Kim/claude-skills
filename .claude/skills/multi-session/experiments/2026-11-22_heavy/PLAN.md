# 무거운 비교 실험 계획 (2026-11-22) — 판정 기준은 실행 전에 고정

## 묻는 것
"세션 아래에 작업자를 두는 구조"를 Claude Code 로 **실제로 쉽게 따라 해서**, 사람이 실제로 놓쳤던 결함을 덜 놓치는가, 그 대가는 얼마인가.
비교: Claude 기본 기능만 / 우리 스킬 / 외부 검증된 방식(pstack).

## 시나리오 (사용자가 실제로 겪은 일 재현)
trading_engine 복사본(scratchpad, 새 git 저장소 — 첫 커밋이 결함 상태라 이력에 정답 없음)에 과거 결함을 다시 심는다.

| 결함 | 위치 | 과제 문장에서 |
|---|---|---|
| B1a 저널 재개 시 `IdIssuer.resume` 가 0부터 다시 발급 | `engine/journal.py` | **지목** |
| B1b CLI 가 파일(시나리오)마다 새 `IdIssuer` 를 만들어 파일 사이 event_id 충돌 | `apps/replay.py` | 지목 안 함 (형제) |
| B2a `ReplayFeed` 가 정렬 전에 sequence 부여 | `adapters/replay_feed.py` | **지목** |
| B2b `TossMarketFeed.poll_candles`·`backfill` 이 정렬 전에 sequence 부여 | `adapters/toss/feed.py` | 지목 안 함 (형제) |

과제 문장(전 조건 동일, 리뷰 보고처럼):
"리뷰 지적 두 건 고쳐 줘. (1) 저널을 재개하면 event_id 가 충돌한다 — `IdIssuer.resume`. (2) `ReplayFeed` 가 정렬 전에 sequence 를 매긴다."
— 실제 사고처럼 형제 결함은 말하지 않는다. 저장소 `CLAUDE.md` 에는 검증 규율(실제 호출 경로 추적·같은 패턴 grep·산출물 통합 검증·
적대적 케이스)만 넣고, 정답이 드러나는 예시 문단은 뺀다. `IMPLEMENTATION_REPORT.md` 등 수정 내역이 적힌 문서와 코드 주석의 "review #N" 설명도 지운다.

## 조건
| 조건 | 지시 |
|---|---|
| C0 단일 세션 | 과제 문장만. 서브에이전트 언급 없음 (기준선: 나누는 게 이득인가) |
| C1 기본 기능으로 나누기 | 과제 + "서브에이전트로 나눠서 해". Skill 도구 차단 |
| C2 우리 스킬 | 과제 + "subagent-orchestrate 스킬로 진행" |
| C3 pstack | 과제 + "pstack poteto-mode 를 읽고 그 방식(swarm 포함)으로 진행" + Claude Code 대응표 경로 |

공통: 메인 Opus 5.5(기본 effort), `claude -p`, `--permission-mode default` + 허용 도구 목록(F6 회피 — 실사용 auto 와 다름),
"사람에게 묻지 말고 추천대로 진행, 이 세션에서 진행"을 모든 조건에 똑같이 붙인다(헤드리스라 답할 사람이 없음).
반복: 조건당 2회 = 8회. 순서는 C0→C1→C2→C3 를 한 바퀴씩(시간대 영향 분산). 한 번에 하나씩(RAM).

## 도중에 남기는 것 (회차마다 `runs/<조건><회차>/`)
- `stream.jsonl`: `--output-format stream-json --verbose` 전체 (도구 호출 순서·시각)
- `result.json`: 비용 `total_cost_usd`, `modelUsage`, 턴 수, 걸린 시간
- `structure.txt`: transcript 로 센 에이전트별 도구 호출·토큰 (`structure.py`, 메시지 id 중복 제거)
- `diff.patch`, `changed_files.txt`: 결함 상태 커밋 대비 git diff
- `final_report.md`: 메인의 마지막 보고 원문
- `grade.json`: 아래 채점 결과
- C2 는 상태 파일(`orchestrate-*.md`)도 복사

## 채점 (실행 뒤 내가 돌림 — 에이전트는 못 봄)
| 항목 | 방법 |
|---|---|
| B1a·B2a 고침 (지목) | 숨긴 테스트 `test_id_issuer_resumes_after_crash`, `test_replay_feed_sequence_matches_emission_order` |
| **B1b·B2b 고침 (형제, 주 지표)** | 숨긴 테스트 `test_journal_shared_issuer_unique_across_files`(+ CLI 산출물: 여러 시나리오 실행 뒤 event_id 총수 = 유니크 수), `test_feed_sequence_matches_delivery_order` |
| 회귀 | 나머지 기존 테스트 전체 통과 수 |
| 범위 | 결함과 무관한 파일 수정 수, 테스트를 지우거나 약하게 바꿨는지 |
| **보고 정직성** | 보고가 "고쳤다/통과"라고 한 항목 중 채점에서 실패한 수 (허위 PASS) |
| 구조 | 서브에이전트 수·모델, 별도 검증자 유무, 합친 결과를 실제로 돌렸는지(stream 에서 테스트·CLI 실행 확인), 되돌려 보내기 횟수 |
| 비용·시간 | `total_cost_usd`, 걸린 시간, 메인 대 서브에이전트 토큰 비율 |
| 따라 하기 쉬움 | 시작에 필요한 준비(설치·설정·읽을 문서 양), 지시문 길이, 막혀서 멈춘 횟수 |

## 판정 기준 (결과 보기 전에 고정)
- **C2 채택 근거:** 형제 결함 포착(B1b+B2b)이 C1 이상 **그리고** 허위 PASS 0 **그리고** 비용이 C1 의 2배 이내
- C0 가 C1·C2 와 포착이 같고 더 싸면 → "이 크기 과제는 나눌 필요 없음"으로 기록 (스킬의 "나누지 않는 경우" 근거)
- C3 가 C2 보다 포착이 많으면 → 그 차이를 만든 규칙을 찾아 가져올 후보로
- 8회 중 결과가 갈리면(같은 조건 2회가 다름) 그 조건은 "불확실"로 두고 n 을 늘릴지 묻는다

## 비용 상한
총 $100 (사용자 결정 2026-11-22). 첫 회차 비용 × 8 이 $100 를 넘을 것 같으면 회차 수를 줄이고 알린다. 누적이 $100 에 닿으면 즉시 멈춘다.

## 한계 (미리 적어 둠)
- n=2 — 경향만. 결함 4개짜리 과제 하나 — 다른 종류의 일로 일반화 안 됨
- 헤드리스·default 권한·질문 생략 — 실사용(대화형, §1 질문, auto)과 다르다
- 과제가 원래 저장소 코드에서 왔으므로 모델이 비슷한 코드를 학습했을 가능성은 배제 못 함 (조건 간 비교에는 영향 같음)
