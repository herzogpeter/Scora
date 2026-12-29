@echo off
cd /d "%~dp0"
where uv >nul 2>nul
if not errorlevel 1 (
  uv run --no-project --python 3.11 start_scora.py %*
) else (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 start_scora.py %*
  ) else (
    python start_scora.py %*
  )
)
if errorlevel 1 (
  echo Install Python 3.11 from python.org and check START HERE.txt.
  pause
  exit /b 1
)
