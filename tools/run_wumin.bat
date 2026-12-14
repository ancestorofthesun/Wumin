@echo off
rem Starts the development build of Wumin (after tools\dev_task.bat built it).
if exist "%~dp0..\app\src-tauri\target\release\wumin.exe" if "%1"=="release" (start "" "%~dp0..\app\src-tauri\target\release\wumin.exe" & exit /b)
start "" "%~dp0..\app\src-tauri\target\debug\wumin.exe"
