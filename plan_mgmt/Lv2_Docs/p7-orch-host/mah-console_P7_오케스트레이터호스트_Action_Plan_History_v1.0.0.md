# mah-console P7 오케스트레이터 호스트 확장 Action Plan History

- 문서 상태: 승인됨 (사용자 "1~4번 항목을 적용하도록 하고 문서는 1~2, 3~4 나눠서 넣자", 2026-12-11; 승인 "승인할게 작업 진행하자", 2026-12-11)
- 버전: 1.0.0 (초안 `old/mah-console_P7_오케스트레이터호스트_Action_Plan_Draft_v0.1.0.md`)
- 작성일: 2026-12-11
- 상위 문서: `plan_mgmt/mah-console_Building_Plan_v1.1.0.md` (승인 시 §2·§7·§8 개정, 아래 §7)
- 계층: Lv2
- 참고: T3 Code(pingdotgg/t3code v0.1.14) 벤치마킹 — 기록 목록에서 세션 가져오기, 다른 벤더로 넘기기

## 1. 문제

오케스트레이터가 Claude Code로 고정돼 있다. `tab_argv`는 `claude` 실행 파일과 플래그(`--add-dir`·`--append-system-prompt`·`--model`·`--resume`)를 직접 쓰고, 세션 가져오기·재개는 `~/.claude/sessions`·`~/.claude/projects`에 묶여 있다.

## 2. 범위

| 포함 | 제외 |
|---|---|
| 호스트 선택: claude(기존), codex(이번), gemini(Antigravity ACP 또는 Gemini CLI, 다음) | 로컬 LLM 오케스트레이터(사용자 결정 2026-12-11) |
| codex 탭: 실행·모델·📁 하네스 안내·재개 | codex **실행 중** 세션 가져오기(프로세스 추정 위험, P7-D4) |
| 기록 목록에서 세션 골라 이어 가기(claude·codex) | 채팅 화면 재구현(pty 원칙 유지) |
| 다른 호스트로 넘기기(하네스 재진입 프로토콜) | |

## 3. 실측 필요 (구현 전)

| # | 확인 | 쓰는 곳 |
|---|---|---|
| 1 | codex 대화형에 시스템 안내를 붙이는 방법(`-c developer_instructions=…` 등) 또는 첫 프롬프트로 대신 | 📁 탭 하네스 안내(P7-D2) |
| 2 | `~/.codex/sessions/**/rollout-*.jsonl` 첫 줄(session_meta)에 id·cwd·시작 시각이 있는가 | 재개 id 확보·기록 목록(P7-D3) |
| 3 | `codex resume <id>`가 다른 cwd에서도 같은 대화를 잇는가, `-C`와 함께 쓰는 법 | 재개(P7-D3) |
| 4 | codex `--add-dir`로 하네스를 붙였을 때 `tasks/` 쓰기·하네스 스크립트 실행이 샌드박스에 막히지 않는 최소 설정 | 📁 탭(P7-D2) |
| 5 | Claude가 아닌 오케스트레이터에서 claude-main을 읽기 전용 CLI로 부를 때 결과 형식 | 하네스 측(§6) |

## 4. 결정

| # | 내용 | 이유 |
|---|---|---|
| P7-D1 | **호스트 표**: `HOSTS = {claude: …, codex: …}`에 실행 파일·모델 플래그·추가 폴더·안내·재개 인자 만드는 법만 둔다. 탭 기록(`tabs.json`)에 `host`(없으면 `claude`) | 호스트 수만큼 분기가 늘지 않게 한 곳에 모은다. 하위 호환 |
| P7-D2 | **📁 탭 안내**: claude는 기존 `--append-system-prompt`, codex는 실측 1의 방법. 하네스 규칙은 하네스 `AGENTS.md`(§6)를 가리킨다 | codex는 cwd 기준 AGENTS.md만 읽으므로 하네스 규칙 위치를 알려 줘야 한다 |
| P7-D3 | **재개**: 콘솔이 띄운 탭은 시작 직후 그 호스트 기록에서 세션 id를 찾아 탭에 저장한다(claude: 기존 `~/.claude/sessions/<pid>.json`, codex: 실측 2). 재시작 시 그 id로 이어 연다 | 추정 없이 콘솔이 직접 띄운 세션만 다룬다 |
| P7-D4 | **기록 목록에서 가져오기**: 탭의 [지난 세션]이 그 탭 폴더(cwd)의 지난 대화를 최근 순 10개 보여 주고, 고르면 그 탭에서 이어 연다. claude는 `~/.claude/projects/<슬러그>/*.jsonl`, codex는 rollout 기록. 실행 중인 세션은 목록에서 뺀다(같은 대화를 두 곳에서 이으면 꼬인다) | T3의 "List sessions" 방식. 실행 중 프로세스를 찾아 끄는 기존 가져오기(SE)는 claude만 유지 |
| P7-D5 | **역할 배정**: 오케스트레이터 배정을 `{host, model}`로. `host` 없으면 `claude`. 모델 목록은 호스트 벤더 것만 | `assignments.json`을 master 판과 같이 읽으므로 하위 호환 필수 |
| P7-D6 | **다른 호스트로 넘기기**: 탭의 [호스트 전환] → 대상 호스트 선택 → 지금 세션이 쉬는 중(idle)일 때 종료(SE-D3·D4와 같은 조건·방식) → 같은 탭에서 새 호스트를 `(호스트 전환) tasks/<작업> 재진입 프로토콜로 이어서`(고정 문구)로 시작. 작업은 그 탭 PID가 잡은 `.owner`로 정하고, 없으면 프롬프트 없이 시작 | 하네스 상태가 파일(task·log·context)에 있어 대화 내용을 옮길 필요가 없다. 소유권은 PID 종료로 기존 task-claim 규칙에 따라 넘어간다 |
| P7-D7 | **사용량 막대**: 오케스트레이터 호스트 벤더 표시만 추가(막대 자체는 이미 3벤더) | 변경 최소 |

### 사람이 닿는 곳 (전역 규칙 12)

| 지점 | 처리 |
|---|---|
| 호스트 선택 | 탭 추가 때 1회, 기본값 = 역할 배정의 오케스트레이터 호스트 |
| 재개 | 자동(P7-D3) |
| 지난 세션 고르기·호스트 전환 | 클릭 1회. 어느 대화를 이을지는 사람의 판단 |

### 보안 검토

- **권한 범위**: codex 📁 탭에 하네스를 `--add-dir`로 붙이면 하네스 전체가 쓰기 가능해진다. claude `--add-dir`와 같은 수준이고, 승인 근거(`%LOCALAPPDATA%\mah\`)는 하네스 밖이라 변하지 않는다. 그 이상(`danger-full-access` 등)은 쓰지 않는다.
- **게이트 우회**: Claude가 아닌 오케스트레이터는 claude-main을 native로 부를 수 없으므로 디스패처 경유(§6)로만 부른다 → 게이트가 기계로 걸린다.
- **환경 변수**: codex 탭에도 `console_env`(부모 세션 표식 제거)를 그대로 적용한다.
- **기록 읽기**: 세션 기록에서 id·cwd·시작 시각·첫 사용자 문장(제목용, 80자)만 읽고 화면에 낸다. `auth.json` 등은 열지 않는다.
- **새 의존성**: 없음.

## 5. 파일별 변경

| 파일 | 변경 |
|---|---|
| `mah_console/hosts.py`(새) | 호스트 표, argv 만들기, 세션 id 찾기, 지난 세션 목록 |
| `mah_console/__main__.py` | `tab_argv`를 `hosts`로 옮김, 탭 팩토리에 host |
| `mah_console/tabs.py` | 탭 기록에 `host`·세션 id |
| `mah_console/sessions.py` | 재개·지난 세션 경로를 호스트별로 |
| `mah_console/assign.py` | 오케스트레이터 `{host, model}` |
| `mah_console/server.py` | `/api/tabs/<id>/history`, `/api/tabs/<id>/switch-host` |
| `static/app.js`·CSS | 탭 추가 호스트 선택, [지난 세션]·[호스트 전환], 탭 호스트 표시 |
| 테스트 | 아래 체크리스트 |

## 6. 하네스 측 변경 (짝 문서에 항목 추가)

- `AGENTS.md`: `CLAUDE.md`를 정본으로 두고 동기화(생성 스크립트 또는 같은 내용 + `check-invariants.sh` 일치 검사).
- `backends.json` claude-main: Claude가 아닌 오케스트레이터용 읽기 전용 CLI 경로(`write_cli`와 같은 격리 플래그, 쓰기 도구 제외).
- `orchestrator-rules.md`: G0는 Claude 호스트 신호라는 문장 유지, codex 호스트의 백그라운드 판정은 산문 규칙.

## 7. Building_Plan 개정안 (승인 시 1.1.0)

- §2 포함: "프로젝트별 오케스트레이터 콘솔(실제 `claude` 터미널)" → "프로젝트별 오케스트레이터 콘솔(실제 CLI 터미널: claude·codex·gemini)".
- §7 단계: `P7 | 오케스트레이터 호스트 확장(codex), 지난 세션 이어 가기, 호스트 전환 | AGENTS.md, claude-main 읽기 전용 CLI`, `P8 | 한도 리셋 자동 재개, 탭 대기 배지·알림 | 없음(기존 피드·사용량)`.
- §8 결정: "오케스트레이터 후보는 claude·codex·gemini이고 로컬 LLM은 제외한다 — 긴 규칙 준수와 도구 호출 안정성이 부족하다(2026-12-11 사용자 결정)".

## 8. 작업 방식

사용 중인 콘솔(master 폴더)을 건드리지 않도록 코드 작업은 git worktree(`D:\AI\projects\mah-console-orch`, 브랜치 `feat/orchestrator-host`)에서 하고 다른 포트로 띄워 확인한 뒤 master에 병합한다. 하네스 변경도 같은 방식.

## 9. 실행 체크리스트

- [x] 🔬 실측 1~5
- [x] p7-A1 호스트 표 + `tab_argv` 이동, claude argv가 기존과 같음을 테스트(회귀)
- [x] p7-A2 codex 탭 실행·모델·📁 안내 + 테스트
- [x] p7-A3 탭 기록 `host`·세션 id, 재개(claude·codex) + 테스트
- [x] p7-A4 역할 배정 `{host, model}` 하위 호환 + 테스트(옛 형식 파일)
- [x] p7-A5 지난 세션 목록·이어 가기(실행 중 제외) + 테스트
- [x] p7-A6 호스트 전환 + 테스트(가짜 호스트)
- [x] p7-A7 화면(호스트 선택·[지난 세션]·[호스트 전환])
- [x] p7-A8 하네스 측 §6 (하네스 저장소 커밋)
- [x] p7-A9 실측: codex 📁 탭에서 하네스 작업 하나를 claude-main 경유까지 실행, claude→codex 전환 후 같은 작업 재진입

## 10. 진행 기록

- 2026-12-11 초안 0.1.0. T3 Code 벤치마킹 1·2번 반영.
- 2026-12-11 승인, 1.0.0으로 올림.
- 2026-12-11 실측(codex-cli 0.173.0, 임시 폴더, exec 2회):
  - 실측 1: `-c 'developer_instructions="…"'`가 적용된다(모든 답에 지정 단어가 붙음). 재개한 세션에도 남는다 → 📁 탭 하네스 안내는 이 방식.
  - 실측 2: rollout 첫 줄 `session_meta.payload`에 `id`·`cwd`·`timestamp`·`originator`(`codex-tui`/`codex_exec`)·`source`가 있다 → 대화형만 고르려면 `originator == codex-tui`. 지난 세션 목록·재개 id 확보 가능.
  - 실측 3: 다른 폴더에서 `resume <id>`가 같은 대화(같은 rollout 파일에 이어 씀)를 잇는다. 기록의 `cwd`는 처음 폴더로 남는다.
  - 실측 4: `-s workspace-write --add-dir <폴더>`로 그 폴더에 파일 쓰기가 된다 → 📁 탭은 `--add-dir <하네스>`, 더 넓은 샌드박스는 쓰지 않는다.
  - 실측 5: 하네스 작업이라 p7-A8에서 확인.
- 2026-12-11 구현(브랜치 feat/orchestrator-host): 721e16b(호스트·codex 인자·배정 host), 5c1003a(지난 세션·이어 가기·호스트 전환 API), 화면(＋ 호스트 선택·🕘 지난 세션·🔁 호스트 전환). P7-D3 단순화: 탭 재시작 자동 재개는 넣지 않고 🕘 목록으로 대신(기존 claude 재시작 동작 유지). pty 실측: 대화형 codex는 사용자 설정 샌드박스에서 `--add-dir`를 무시함 → 📁 codex 탭에 `-s workspace-write`를 붙임.
- 2026-12-11 p7-A8 하네스(브랜치 feat/orchestrator-host, `D:\AI\multiagent-harness-orch`): ebcb987(task-claim이 `CODEX_THREAD_ID`·codex.exe를 소유자로 인식, scheduler가 소유 이미지로 생존 판정), 69e9fa1(Claude 밖 오케스트레이터의 claude-main 읽기 호출을 디스패처 `read_cli`로, `AGENTS.md`), 622c229(reviewer 슬롯 Claude 검토자 `claude-critic` — Codex 오케스트레이터의 교차 벤더 검토, 이름에 critic이 있어 G11 상한 적용). 하네스 검증: server 프로필 셸 테스트 전부·pytest 166 통과, laptop 프로필 셸 테스트 전부 통과. 실측 5(실제 `claude -p` 결과 형식)는 p7-A9에서 실제 호출로 확인.
- 2026-12-11 p7-A9 실측(브랜치 콘솔을 따로 된 상태 폴더로 띄움, 브랜치 하네스, 사용자 승인 claude-main·claude-critic 각 1회):
  - 화면: ＋ 호스트 토글·Codex 배지·🕘 지난 세션 목록과 이어 가기·🔁 전환 버튼이 동작. codex 첫 실행에 업데이트 안내(Skip)·폴더 신뢰(사용자 승인 후 신뢰)·훅 검토(신뢰 안 함) 질문이 차례로 뜬다.
  - 발견 1: Windows codex는 셸 명령을 샌드박스 서비스가 별도 계정 `CodexSandboxOffline`(네트워크 없음)으로 띄운다 → 조상에 codex.exe가 없어 task-claim 실패. 수정: 탭이 `MAH_OWNER_FILE`에 탭 프로세스(cmd.exe) pid를 적고 task-claim이 읽음(mah-console 8d51d9b, 하네스 dd268ef).
  - 발견 2: 그 계정은 사용자 `claude`·`python`·인증·네트워크를 못 써 디스패처 호출이 exit 127. 수정(사용자 A안 결정): AGENTS.md에 `call_worker.sh`는 샌드박스 밖 실행을 요청하라고 적음(하네스 3991a4d). 그 뒤 claude-main(read_cli)·claude-critic 호출 성공, critic이 줄 번호 근거로 revise 판정 — 교차 벤더 검토 동작. 실측 5: read_cli 결과는 디스패처 envelope로 result.md에 저장됨.
  - 호스트 전환: Codex→Claude(🔁, codex는 /quit 뒤) → Claude가 1단계 후 idle → Claude→Codex(🔁) → Codex가 재진입 프로토콜로 죽은 소유자 인계([DECISION])·2단계·done·release.
  - 남은 관찰: 샌드박스 안 `tasklist`는 접근 거부라 소유자 status가 unknown(죽음으로 보지 않음 — 안전 쪽). harness-on 스킬이 master 하네스 경로(`D:\AI\multiagent-harness\`)를 박아 두어 브랜치 하네스와 다르게 안내함(병합 뒤엔 같아짐). 빠르게 긴 한글을 입력하면 터미널 입력 글자 순서가 섞이는 현상(브라우저 자동 입력에서 관찰, 사람 입력 재현은 미확인).
- 남은 것: P8 전체. 병합은 하네스 먼저(사용자 확인 뒤).
- 2026-12-12 병합·푸시(사용자 승인): 하네스 main `2377981`(원격의 다른 커밋 3개를 먼저 받음, 겹치는 파일 없음), mah-console master fast-forward. 병합 뒤 `test_params`의 timeout 워커 목록에 claude-critic을 더함(`23b8ddc`). pytest 181건 통과. worktree 두 개와 `feat/orchestrator-host` 브랜치는 지움.
- 2026-12-12 gemini 호스트 보류(사용자 결정). 다시 할 때: Antigravity CLI(`agy`, 이 PC 1.5.29)로 붙인다 — Gemini CLI는 개인 계정 지원 종료. `agy`도 `AGENTS.md`를 읽으므로 하네스 AGENTS.md를 호스트별로 나눠야 하고, 대화형·재개·안내·권한·한도 문구 실측이 먼저다. agy는 한도를 한 풀로 써 gemini 워커와 나눈다.
