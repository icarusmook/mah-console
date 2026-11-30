# mah-console

mah 하네스(`D:\AI\multiagent-harness`)를 노트북(A)에서 모니터링하고 실행을 관리하는 로컬 GUI다. 화면 오른쪽에 하네스 폴더의 실제 Claude Code(오케스트레이터) 콘솔을 두고, 위쪽에 벤더별 사용량 막대를 보여 준다.

현재 단계는 P2a(파라미터 탭)까지다. 역할 배정(P2b)은 하네스 5·8단계를 기다린다. 계획은 `plan_mgmt/`에 있다.

## 실행

`mah-console.bat`을 더블클릭하면 된다(처음이면 `.venv`를 만들고 설치까지 한다). 함께 뜨는 창을 닫으면 GUI와 탭 콘솔이 모두 끝난다. 직접 실행하려면:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m mah_console            # 브라우저가 열린다
.venv\Scripts\python -m mah_console --no-browser  # 주소만 출력
```

- 하네스 경로: `--harness <경로>` → 환경 변수 `MAH_HARNESS` → 기본 `D:\AI\multiagent-harness`.
- 하네스 `_local/machine.json`이 없으면 laptop 프로필로 한 번 만든다.
- 브라우저를 닫아도 콘솔의 `claude`는 계속 돈다. 서버를 끄면 함께 끝난다.
- 콘솔 머리의 탭으로 오케스트레이터와 PowerShell을 오간다(둘 다 화면 내용 유지). ✕·🖥️는 콘솔을 숨기거나 보이게 할 뿐 세션을 끄지 않는다.
- **프로젝트 탭**: 탭마다 오케스트레이터 콘솔이 하나씩 있다(모두 하네스 폴더에서 돈다). 탭 목록은 `%LOCALAPPDATA%\mah-console\tabs.json`이고, 처음 실행하면 진행·대기 작업이 있는 프로젝트로 채운다. 콘솔은 [시작]을 누를 때 뜬다. 동시 실행이 하네스 `policy.sessions.max_concurrent`(기본 2)에 닿으면 "대기"와 [그래도 시작]을 보인다. 실행 중인 탭의 ✕는 두 번 눌러야 닫힌다.
- **작업 보드**: 현재 프로젝트의 `tasks/`를 대기열·진행·검증·완료로 보여 준다(읽기 전용, 5초마다 갱신). 작업의 프로젝트는 `task.md` 메타 `project:` → `target_repo` 폴더 이름 → `promote_to`의 `projects\<이름>` → `기타` 순으로 정한다. 카드를 누르면 `task.md`·`log.md` 원문을 보여 준다.
- **예약 시작**(⏱, 기본 켬): 60초마다 하네스 `scheduler.sh next`를 보고, 시작할 작업이 있으면 그 프로젝트의 빈 탭에 `claude "(예약 시작) tasks/<작업> …"`을 띄운다. 이미 콘솔이 도는 탭에는 입력하지 않는다. 예약 시작 세션은 하네스 규칙상 push·배포·발송을 하지 않는다. Git Bash는 git 설치 폴더에서 찾고, 다르면 `MAH_BASH`로 지정한다.
- **파라미터**(🎚️): 동시 실행 한도, 사용량 중지 기준, 벤더 선호 전환 차이, 사용량 정보 유효 시간, 워커 타임아웃을 바꾼다. 프리셋(절약·균형·품질)은 폼만 채우고, 저장 전에 diff를 보여 준다. 저장하면 하네스 `_local/overrides.json`에 기본값과 다른 값만 쓰고, 하네스 검증기(`config.sh`·`route_by_usage.py --policy`)가 거부하면 원래 파일로 돌린다. 다른 곳에서 파일이 바뀌었으면 덮어쓰지 않는다.

## 보안

콘솔은 셸 실행 권한과 같다. 그래서 다음을 모두 지킨다.

- `127.0.0.1`에만 바인딩한다(포트는 실행마다 OS가 고른다).
- 실행마다 새 토큰을 만든다. 출력된 주소(`/?t=…`)로 열면 화면이 토큰을 그 주소(포트별 출처)의 브라우저 저장소에 두고 주소창에서 지운다. API는 `x-mah-token` 헤더, WS는 같은 헤더나 `?t=`로 토큰을 받는다. 없으면 401(WS는 연결 거부)이다. 쿠키는 쓰지 않는다. 쿠키는 포트를 가리지 않아 같은 `127.0.0.1`의 다른 서비스에도 실려 가기 때문이다(레드팀 r1).
- 상태를 바꾸는 요청(POST·DELETE)은 `Origin`이 이 화면 주소와 같아야 한다. 화면(`/`)과 정적 파일은 비밀이 없어 토큰 없이 준다.
- 모든 요청의 `Host`와 WebSocket의 `Origin`이 서버 주소와 같아야 한다.
- xterm.js는 `static/vendor/`에 동봉한다(실행 중 외부 스크립트를 받지 않는다).
- 콘솔 `claude`에는 부모 Claude Code 세션의 표식(`CLAUDE_JOB_DIR` 등)을 넘기지 않는다.

## 하네스와의 계약

- 읽기: `_shared/usage.json`, 사용량 판정은 하네스 `_shared/adapters/route_by_usage.py`의 `resource_gate()`를 그대로 쓴다.
- 쓰기: `_local/machine.json`(없을 때만), `_local/overrides.json`(파라미터 저장, 직전 판은 `.bak`). 보드는 `tasks/`를 읽기만 한다.
- 실행: `_shared/scheduler.sh next`(예약 시작 판정).

## 테스트

```powershell
.venv\Scripts\python -m pytest -q
```
