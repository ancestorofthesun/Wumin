@echo off
rem Runs the offline engine test suite (fake servers, no GPU). Log: data\logs\tests_latest.log
setlocal
pushd "%~dp0.."
if not exist data\logs mkdir data\logs
call "%~dp0_python.bat"
echo [%DATE% %TIME%] python: %LIS_PY%> data\logs\tests_latest.log
"%LIS_PY%" -X utf8 -m unittest discover -s tests -t . -v >> data\logs\tests_latest.log 2>&1
echo [%DATE% %TIME%] exit code %ERRORLEVEL%>> data\logs\tests_latest.log
popd
