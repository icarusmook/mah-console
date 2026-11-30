@rem mah-console GUI 실행: 더블클릭하면 브라우저가 열린다. 이 창을 닫으면 GUI와 탭 콘솔이 모두 끝난다.
@echo off
chcp 65001 >nul
cd /d "%~dp0"
title mah-console
if not exist ".venv\Scripts\python.exe" (
  echo [mah-console] 처음 실행: .venv 만들고 requirements.txt 설치
  python -m venv .venv || goto :fail
  ".venv\Scripts\python" -m pip install -r requirements.txt || goto :fail
)
".venv\Scripts\python" -m mah_console %*
if errorlevel 1 goto :fail
exit /b 0
:fail
echo [mah-console] 실행 실패 - 위 메시지를 확인하세요.
pause
exit /b 1
