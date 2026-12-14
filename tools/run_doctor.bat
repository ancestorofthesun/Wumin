@echo off
rem Phase 1 diagnostics. Read-only. Output: docs\phase1_environment_report.(json|md) + data\logs\doctor_latest.log
setlocal
pushd "%~dp0.."
if not exist data\logs mkdir data\logs
call "%~dp0_python.bat"
if not defined LIS_PY (
  echo Python 3.11+ not found> data\logs\doctor_latest.log
  popd
  exit /b 9009
)
echo [%DATE% %TIME%] python: %LIS_PY%> data\logs\doctor_latest.log
"%LIS_PY%" -X utf8 tools\doctor.py >> data\logs\doctor_latest.log 2>&1
echo [%DATE% %TIME%] exit code %ERRORLEVEL%>> data\logs\doctor_latest.log
popd
