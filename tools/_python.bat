@echo off
rem Resolve a Python 3.11+ interpreter WITHOUT changing PATH or any install.
set "LIS_PY="
for %%V in (313 312 311) do (
  if not defined LIS_PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "LIS_PY=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
)
if not defined LIS_PY for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "LIS_PY=%%P"
