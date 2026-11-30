# mah-console 외부 세션 가져오기 Action Plan Draft

- 문서 상태: 초안 (사용자 "네 설계대로 진행하자. 초안 저장 및 실측 진행해", 2026-11-30)
- 버전: 0.1.0
- 작성일: 2026-11-30
- 상위 문서: `plan_mgmt/mah-console_Building_Plan_v1.0.1.md`, P1(탭·보드)
- 계층: Lv2

## 1. 문제

GUI 밖 터미널에서 띄운 Claude Code 세션은 GUI에 보이지 않는다.

- 콘솔 탭은 GUI가 pywinpty로 직접 띄운 프로세스만 가진다.
- 작업 보드는 그 세션이 작업을 claim해 `.owner`를 남겼을 때만 소유자로 보인다. claim 전에는 어디에도 없다.

이미 실행 중인 프로세스의 콘솔 입출력은 만들 때 정해지므로(Windows ConPTY), 그 프로세스를 GUI로 "옮길" 수는 없다. 대신 원래 프로세스를 끝내고 같은 대화를 `claude --resume <sessionId>`로 GUI 콘솔에서 이어 간다.

## 2. 실측 결과 (2026-11-30)

| # | 확인 | 결과 |
|---|---|---|
| 1 | Claude Code가 세션 목록을 남기는가 | 예. `~/.claude/sessions/<pid>.json`에 `pid`·`sessionId`·`cwd`·`kind`(interactive/bg)·`status`·`statusUpdatedAt`·`procStart`·`startedAt`가 있다. 같은 폴더의 `<pid>.<hash>.key`는 비밀이라 읽지 않는다 |
| 2 | `status`가 쉬는 중을 알려 주는가 | 예. 대화형 세션에 입력하면 `idle → busy → idle`. 백그라운드 세션은 작업 중 `busy`. 셸 명령 중에는 `shell` |
| 3 | 프로세스를 끝내면 기록이 사라지는가 | 바로는 아니다. 강제 종료 직후에도 파일이 남고 나중에 정리된다 → PID 생존·`procStart` 일치를 함께 본다 |
| 4 | `--resume`이 같은 세션을 이어 가는가 | 예. `--fork-session` 없이 같은 `sessionId`로, 새 PID의 세션 기록이 생기고 대화 기록 파일(`~/.claude/projects/<cwd 슬러그>/<sessionId>.jsonl`)에 이어 붙는다. `-p` 실측에서 앞 대화 내용을 기억했다. 대화형으로 이어 연 화면에 앞 대화가 그대로 보인다 |
| 5 | 부수 발견 | Claude 세션 안에서 띄운 자식 프로세스는 `CLAUDE_CODE_CHILD_SESSION` 등 표식을 물려받아 **대화 기록 저장이 꺼지고 세션 목록에 오르지 않는다**. GUI가 Claude 세션 안에서 시작되면(예: 오케스트레이터가 띄움) 그 콘솔 탭도 같은 문제가 생긴다 → GUI가 콘솔을 띄울 때 `CLAUDE_CODE_*`·`CLAUDECODE`·`CLAUDE_JOB_DIR`·`CLAUDE_PID`를 지운다(SE-D6). **정정**: `__main__.py` `console_env`가 이미 대부분을 지우고 있었고, 빠진 것은 `CLAUDE_CODE_BRIDGE_SESSION_ID`·`CLAUDE_EFFORT`·`CLAUDE_PLUGIN_DATA` 3개. 접두어 일괄 삭제는 `CLAUDE_CODE_USE_BEDROCK` 같은 사용자 설정까지 지워 쓰지 않는다 |
| 6 | 이어 연 세션 입력 | 확인됨(SE-A5). GUI 탭 WebSocket으로 넣은 입력이 전달되고 앞 대화(alpha)를 기억해 "alpha beta"로 답했다. 실측 스크립트의 미전달은 스크립트 문제였다 |
| 7 | 대화 없는 세션 | 한 번도 입력하지 않은 세션은 대화 기록 파일이 없어 `--resume`이 바로 끝난다 → 기록 파일이 없으면 같은 폴더에서 새로 연다(잃을 대화 없음). 확인도 "기록 생김 + 3초 뒤 콘솔 살아 있음"으로 강화 |

## 3. 결정

| # | 내용 | 이유 |
|---|---|---|
| SE-D1 | **발견**: 서버가 `~/.claude/sessions/*.json`만 읽는다(`.key` 제외). 살아 있는 `claude.exe` PID + `procStart` 일치 + `kind: interactive`만 남기고, GUI가 띄운 콘솔 PID는 뺀다. cwd로 프로젝트 탭에 묶고 탭에 "외부 세션 N" 배지 | 사람 설정 없이 Claude Code가 이미 남기는 기록을 쓴다. PID 재사용에 속지 않는다 |
| SE-D2 | **표시**: PID·cwd·시작 시각·`status`·그 PID가 잡은 작업(`.owner` 대조)만 보인다. `sessionId`·소켓 경로는 화면에 내지 않는다 | 최소 정보 |
| SE-D3 | **가져오기 조건**: `status == idle`이고 그 PID 아래에 워커 자식 프로세스(codex·agy·node)가 없을 때만. 아니면 "쉬면 가져오기" 대기로 바꾸고 조건이 맞는 순간 자동 진행 | 실행 중 끊김 방지(실측 2) |
| SE-D4 | **가져오기 순서**: ① 조건 재확인 ② 그 PID 하나만 종료(트리 아님) ③ 같은 cwd에서 `claude --resume <sessionId>`를 GUI 콘솔로 띄워 프로젝트 탭에 붙임 ④ 새 PID의 세션 기록이 같은 `sessionId`로 생겼는지 확인(실측 4), 아니면 탭에 오류 표시 | 작업 소유권은 원래 PID가 죽어 기존 `task-claim` 규칙으로 넘어간다(하네스 변경 없음) |
| SE-D5 | **사람 손길**: 가져오기 클릭 1회. 파라미터 탭에 "쉬는 외부 세션 자동 가져오기"(기본 끔)를 둔다 | 사람이 보고 있는 터미널을 말없이 닫으면 놀란다. 원하면 끌 수 있게 |
| SE-D6 | **콘솔 환경 정리**: GUI가 띄우는 모든 콘솔에서 Claude 세션 표식 환경 변수를 지운다 | 실측 5. 이게 없으면 GUI가 띄운 세션도 기록이 남지 않아 가져오기·재개가 안 된다 |

### 사람이 닿는 곳 (전역 규칙 12)

| 지점 | 처리 |
|---|---|
| 세션 등록·설정 | 없앰(SE-D1) |
| 가져올 시점 판단 | 자동화(SE-D3 대기) |
| 가져오기 결정 | 클릭 1회 남김, 자동 스위치 선택 가능(SE-D5) |

### 보안 검토

- **비밀**: `.key` 파일과 메시지 소켓 경로·토큰은 읽거나 내보내지 않는다. 세션 기록 JSON에는 이 값들이 없음을 키 이름으로 확인했다(`messagingSocketPath`는 있으나 화면·API로 내지 않는다).
- **엉뚱한 종료**: 세션 기록에 있고 이미지가 `claude.exe`이며 `procStart`가 일치하는 PID 하나만 끝낸다.
- **권한**: 이어 연 세션은 원래 세션의 실행 옵션(권한 모드·모델)을 물려받지 않고 GUI 콘솔 기본값으로 뜬다. 넓어지는 쪽이 아니다.
- **새 의존성**: 없음(pywinpty·tasklist 기존).

## 4. 파일별 변경

| 파일 | 변경 |
|---|---|
| `mah_console/sessions.py`(새) | 세션 기록 읽기·생존 검사·워커 자식 검사·가져오기 |
| `mah_console/__main__.py` | `PARENT_SESSION_VARS`에 3개 추가(SE-D6), 탭 콘솔 팩토리에 `resume`·`cwd`, 5초 대기 루프 |
| `mah_console/tabs.py` | `free_tab`·`resume` |
| `mah_console/server.py` | `/api/sessions`, `/api/sessions/<pid>/adopt` |
| `mah_console/static/app.js`·CSS | 탭 배지·외부 세션 목록·가져오기 버튼·대기 표시 |
| `mah_console/params.py` | (쓰지 않음) 스위치는 `sessions.py` `Adopter.auto` + `/api/sessions/auto`, 예약 시작 토글처럼 메모리에만 둔다 |
| 테스트 | 아래 체크리스트 |

## 5. 실행 체크리스트

- [x] 🔬 실측 1~5(위 표)
- [x] SE-A1 콘솔 환경 정리 + 테스트(자식 환경에 표식 없음)
- [x] SE-A2 발견: 가짜 세션 폴더로 생존·`procStart`·`kind`·GUI 콘솔 제외·`.key` 미열람 테스트
- [x] SE-A3 가져오기: 조건 미충족 → 대기, 충족 → 종료·이어 열기·같은 sessionId 확인. 가짜 claude로 테스트
- [x] SE-A4 화면: 배지·목록·버튼·자동 스위치(mah 세션 한정)
- [x] SE-A5 실측: 실제 터미널 세션 하나를 가져와 GUI 탭에서 이어 입력(실측 6 재확인)

## 6. 진행 기록

- 2026-11-30 초안 0.1.0. 실측 1~5 완료(임시 폴더, haiku, 1회성 세션 2개).
- 2026-11-30 구현: 514a738(API·발견·가져오기), f258386(대화 없는 세션·확인 강화), 647f232(화면). 테스트 106 통과. 생존 확인은 tasklist 대신 ctypes(`CreateToolhelp32Snapshot`·`GetProcessTimes`)로 부모 PID·시작 시각을 바로 읽는다(새 의존성 없음). SE-A5 실측 통과(실측 6·7).
- 보류: SE-D5 "쉬는 외부 세션 자동 가져오기" 스위치. 클릭 1회 + 작업 중이면 쉬는 순간 자동 진행으로 사람 손길은 이미 1회다. 자동 스위치는 사람이 보던 터미널을 말없이 닫는 기능이라 필요해질 때 넣는다.
- 2026-11-30 SE-D5 구현(995f22f, 사용자 "후자면 지금 가져오기 스위치를 넣자"): 목록·수동 가져오기는 모든 대화형 세션, **자동 스위치는 mah 세션만**(cwd가 하네스 폴더 안이거나 하네스 작업 `.owner`를 잡은 세션). 기본 끔, 서버 재시작 시 끔. 한 번 처리한 PID는 다시 시도하지 않는다. 테스트 108 통과.
