@echo off
rem Starts the local engine API (127.0.0.1, random port). Connection details: data\run\api.json
rem Log: data\logs\api_latest.log
pushd "%~dp0.."
if not exist data\logs mkdir data\logs
set "PYTHONUNBUFFERED=1"
call "%~dp0engine.bat" serve > data\logs\api_latest.log 2>&1
popd
