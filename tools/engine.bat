@echo off
rem local-image-studio engine CLI.  Usage: tools\engine.bat <command> [options]
setlocal
pushd "%~dp0.."
call "%~dp0_python.bat"
if not defined LIS_PY (
  echo Python 3.11+ not found.
  popd
  exit /b 9009
)
"%LIS_PY%" -X utf8 -m engine %*
set "RC=%ERRORLEVEL%"
popd
exit /b %RC%
