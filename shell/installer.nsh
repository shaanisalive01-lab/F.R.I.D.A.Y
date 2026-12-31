; One page before Ultron is installed: what leaves your computer, and whether it may start with Windows. An update doesn't show it.
; It takes the place of the licence page of electron-builder (templates/nsis/oneClick.nsh).

!define PRIVACY_TEXT "${__FILEDIR__}\build\privacy.txt" ; here, because inside a macro this would be another folder

!macro licensePage
  !define ULTRON_SKIP "${MUI_PAGE_CUSTOMFUNCTION_PRE}"
  !undef MUI_PAGE_CUSTOMFUNCTION_PRE ; made for that page; left here, it would skip the installing itself on an update
  !include nsDialogs.nsh
  Var StartTick
  Var StartChoice

  Function privacyPage
    Call ${ULTRON_SKIP} ; the builder's own check, which has to be used somewhere
    ${if} ${isUpdated}
      Abort
    ${endif}
    !insertmacro MUI_HEADER_TEXT "Before Ultron is installed" "What leaves your computer, and what stays."
    nsDialogs::Create 1018
    Pop $0
    ; a box to read in: more than one line, a bar to scroll with, nothing to type
    nsDialogs::CreateControl EDIT ${DEFAULT_STYLES}|${WS_TABSTOP}|${WS_VSCROLL}|${ES_MULTILINE}|${ES_READONLY} ${WS_EX_CLIENTEDGE} 0 0 100% 112u ""
    Pop $1
    SendMessage $1 ${EM_LIMITTEXT} 0 0
    InitPluginsDir
    File "/oname=$PLUGINSDIR\privacy.txt" "${PRIVACY_TEXT}"
    FileOpen $2 "$PLUGINSDIR\privacy.txt" r
    ClearErrors ; one may be left from before, and it would end the reading at once
    ${do}
      FileReadUTF16LE $2 $3
      ${if} ${errors}
        ${break}
      ${endif}
      SendMessage $1 ${EM_REPLACESEL} 0 "STR:$3"
    ${loop}
    FileClose $2
    SendMessage $1 ${EM_SETSEL} 0 0
    SendMessage $1 ${EM_SCROLLCARET} 0 0
    ${NSD_CreateCheckbox} 0 120u 100% 12u "&Start Ultron when Windows starts (you can change this in its menu)"
    Pop $StartTick
    ${ifNot} $StartChoice == "0"
      ${NSD_Check} $StartTick
    ${endif}
    ${NSD_SetFocus} $StartTick
    ClearErrors
    nsDialogs::Show
  FunctionEnd

  Function privacyPageLeave
    ${NSD_GetState} $StartTick $0
    ${if} $0 == ${BST_CHECKED}
      StrCpy $StartChoice "1"
    ${else}
      StrCpy $StartChoice "0"
    ${endif}
  FunctionEnd

  Page custom privacyPage privacyPageLeave
!macroend

; Ultron reads this at its first start: see settleIn in main.js.
!macro customInstall
  ${if} $StartChoice != ""
    FileOpen $0 "$INSTDIR\resources\start-with-windows" w
    FileWrite $0 $StartChoice
    FileClose $0
  ${endif}
!macroend

; Windows would go on looking for an Ultron that is gone.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "electron.app.Ultron"
  ${endif}
!macroend
