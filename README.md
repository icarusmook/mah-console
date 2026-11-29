# mah-console

mah 하네스(`D:\AI\multiagent-harness`)를 노트북(A)에서 모니터링하고 실행을 관리하는 로컬 GUI다. 화면 오른쪽에 하네스 폴더의 실제 Claude Code(오케스트레이터) 콘솔을 두고, 위쪽에 벤더별 사용량 막대를 보여 준다.

현재 단계는 P0(서버 골격·보안·콘솔 1개·사용량 막대)이다. 계획은 `plan_mgmt/`에 있다.

## 실행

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

## 보안

콘솔은 셸 실행 권한과 같다. 그래서 다음을 모두 지킨다.

- `127.0.0.1`에만 바인딩한다(포트는 실행마다 OS가 고른다).
- 실행마다 새 토큰을 만든다. 출력된 주소(`/?t=…`)로 처음 열면 `HttpOnly`·`SameSite=Strict` 쿠키로 바뀐다. 쿠키 없는 요청은 401이다.
- 모든 요청의 `Host`와 WebSocket의 `Origin`이 서버 주소와 같아야 한다.
- xterm.js는 `static/vendor/`에 동봉한다(실행 중 외부 스크립트를 받지 않는다).
- 콘솔 `claude`에는 부모 Claude Code 세션의 표식(`CLAUDE_JOB_DIR` 등)을 넘기지 않는다.

## 하네스와의 계약

- 읽기: `_shared/usage.json`, 사용량 판정은 하네스 `_shared/adapters/route_by_usage.py`의 `resource_gate()`를 그대로 쓴다.
- 쓰기: `_local/machine.json`(없을 때만).

## 테스트

```powershell
.venv\Scripts\python -m pytest -q
```
