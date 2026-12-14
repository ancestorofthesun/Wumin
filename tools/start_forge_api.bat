@echo off
rem local-image-studio - Forge Neo API launcher (Phase 0/1 tests)
rem --nowebui : API only (no Gradio UI, no browser tab, less RAM). Default port 7861.
rem --api-server-stop : allows a clean shutdown via POST /sdapi/v1/server-stop
rem Does NOT modify webui-user.bat, config.json or anything else in the Forge folder.
title Forge Neo (API only) - local-image-studio
cd /d "C:\AI\sd-webui-forge-classic"
call webui.bat --nowebui --api-server-stop
