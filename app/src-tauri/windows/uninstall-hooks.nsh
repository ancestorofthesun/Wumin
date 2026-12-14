; Wumin uninstaller: full cleanup of the Forge Neo folder that Wumin installed.
; Runs only when "Delete the application data" is ticked, and never during an update.
; Only a folder that Wumin recorded AND that still holds Wumin's marker (.wumin-install.json) is removed;
; the default folder C:\Wumin\Forge-Neo is checked the same way. Nothing else is deleted.
!include LogicLib.nsh

!define WUMIN_FORGE_LIST "$TEMP\wumin-uninstall-forge.txt"

; Ask, then remove one Wumin-installed Forge folder. Input: $R1 = folder.
Function un.WuminRemoveForge
  ${If} $R1 != ""
  ${AndIf} ${FileExists} "$R1\.wumin-install.json"
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "Full cleanup: also permanently delete Wumin's Forge Neo installation?$\n$\n$R1$\n$\nThis deletes Forge Neo together with every model, LoRA, extension and downloaded file inside that folder. It can't be undone.$\n$\nChoose No to keep Forge Neo, its models and LoRAs (Wumin's settings and logs are still removed)." /SD IDNO IDYES +2
    Return
    RMDir /r "$R1"
  ${EndIf}
FunctionEnd

; Full cleanup of LM Studio (not Wumin's own program, so it is always asked, with No as the default).
Function un.WuminRemoveLMStudio
  ${IfNot} ${FileExists} "$LOCALAPPDATA\Programs\LM Studio\*.*"
  ${AndIfNot} ${FileExists} "$PROFILE\.lmstudio\*.*"
  ${AndIfNot} ${FileExists} "$APPDATA\LM Studio\*.*"
  ${AndIfNot} ${FileExists} "$PROFILE\.cache\lm-studio\*.*"
    Return
  ${EndIf}
  MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "Full cleanup: also permanently delete LM Studio?$\n$\nThis removes LM Studio itself and ALL of its data: every downloaded model (including Wumin's assistant model), settings, conversations and extensions. It can't be undone.$\n$\nChoose No to keep LM Studio and everything in it." /SD IDNO IDYES +2
  Return
  ; Run LM Studio's own uninstaller if it is still registered, then remove what is left.
  StrCpy $R3 0
  ${Do}
    EnumRegKey $R4 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall" $R3
    ${If} $R4 == ""
      ${ExitDo}
    ${EndIf}
    IntOp $R3 $R3 + 1
    ReadRegStr $R5 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\$R4" "DisplayName"
    StrCpy $R6 $R5 9
    ${If} $R6 == "LM Studio"
      ReadRegStr $R5 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\$R4" "UninstallString"
      ${If} $R5 != ""
        ExecWait '$R5 /S'
      ${EndIf}
      DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\$R4"
      IntOp $R3 $R3 - 1
    ${EndIf}
  ${Loop}
  RMDir /r "$LOCALAPPDATA\Programs\LM Studio"
  RMDir /r "$PROFILE\.lmstudio"
  RMDir /r "$APPDATA\LM Studio"
  RMDir /r "$PROFILE\.cache\lm-studio"
  Delete "$SMPROGRAMS\LM Studio.lnk"
  Delete "$DESKTOP\LM Studio.lnk"
FunctionEnd

!macro NSIS_HOOK_PREUNINSTALL
  ; Wumin's data folder is deleted before the post hook runs, so keep a copy of the list of Forge folders.
  Delete "${WUMIN_FORGE_LIST}"
  ${If} $DeleteAppDataCheckboxState = 1
  ${AndIf} $UpdateMode <> 1
    CopyFiles /SILENT "$LOCALAPPDATA\${BUNDLEID}\managed_forge.txt" "${WUMIN_FORGE_LIST}"
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $DeleteAppDataCheckboxState = 1
  ${AndIf} $UpdateMode <> 1
    Push $R0
    Push $R1
    Push $R2
    ClearErrors
    FileOpen $R0 "${WUMIN_FORGE_LIST}" r
    ${IfNot} ${Errors}
      ${Do}
        ClearErrors
        FileRead $R0 $R1
        ${If} ${Errors}
          ${ExitDo}
        ${EndIf}
        ${Do}
          StrCpy $R2 $R1 1 -1
          ${If} $R2 == "$\r"
          ${OrIf} $R2 == "$\n"
            StrCpy $R1 $R1 -1
          ${Else}
            ${ExitDo}
          ${EndIf}
        ${Loop}
        Call un.WuminRemoveForge
      ${Loop}
      FileClose $R0
    ${EndIf}
    Delete "${WUMIN_FORGE_LIST}"
    ; The default folder, for installs made before Wumin kept this list.
    StrCpy $R1 "C:\Wumin\Forge-Neo"
    Call un.WuminRemoveForge
    RMDir "C:\Wumin" ; only if it is now empty
    ; Wumin's saved Civitai key (Windows Credential Manager); nothing else is touched
    ExecWait '"$SYSDIR\cmdkey.exe" /delete:Wumin/civitai'
    Push $R3
    Push $R4
    Push $R5
    Push $R6
    Call un.WuminRemoveLMStudio
    Pop $R6
    Pop $R5
    Pop $R4
    Pop $R3
    Pop $R2
    Pop $R1
    Pop $R0
  ${EndIf}
!macroend
