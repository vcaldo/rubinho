Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "Sections.nsh"
Name "Rubinho Lap Recorder"
OutFile "Rubinho-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\Rubinho"
SetCompressor /FINAL zlib
BrandingText "Rubinho | BeamNG.drive"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Close BeamNG first. Setup installs the Rubinho mod in your active BeamNG user folder. Your existing Gheo Interlagos stays in place.$\r$\n$\r$\nRecord in single player with BeamNG alone. Open Rubinho later to import laps and photos."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_PAGE_CUSTOMFUNCTION_PRE LoadPreferences
!define MUI_COMPONENTSPAGE_TEXT_TOP "Choose whether to update the recorder automatically. Change this later in Rubinho. Track files and saved laps stay in place."
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Rubinho Lap Recorder.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Rubinho Lap Recorder and Gheo Interlagos"
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetOverwrite on
  File "Rubinho Lap Recorder.exe"
  File "START HERE.txt"
  SetCompress off
  File "Gheo_Interlagos.zip"
  SetCompress auto
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/PORTABLE" $R1
  IfErrors register
  FileOpen $0 "$INSTDIR\portable.flag" w
  FileClose $0
  Goto done
  register:
  ExecWait '"$INSTDIR\Rubinho Lap Recorder.exe" --install-mod' $0
  StrCmp $0 0 +2
  MessageBox MB_OK|MB_ICONEXCLAMATION "Open Rubinho, select the active BeamNG user folder and click Install Mod." /SD IDOK
  CreateShortcut "$SMPROGRAMS\Rubinho Lap Recorder.lnk" "$INSTDIR\Rubinho Lap Recorder.exe"
  CreateShortcut "$DESKTOP\Rubinho Lap Recorder.lnk" "$INSTDIR\Rubinho Lap Recorder.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho" "DisplayName" "Rubinho Lap Recorder"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  done:
SectionEnd

Section /o "Automatically update the recorder on exit" AutoUpdate
  FileOpen $0 "$INSTDIR\auto-update.enabled" w
  FileClose $0
SectionEnd

Function .onInit
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/AUTOUPDATE" $R1
  IfErrors +2
  SectionSetFlags ${AutoUpdate} ${SF_SELECTED}
FunctionEnd

Function LoadPreferences
  IfFileExists "$INSTDIR\auto-update.enabled" 0 +2
  SectionSetFlags ${AutoUpdate} ${SF_SELECTED}
FunctionEnd

Section -Preferences
  IfSilent done
  ${IfNot} ${SectionIsSelected} ${AutoUpdate}
    Delete "$INSTDIR\auto-update.enabled"
  ${EndIf}
  done:
SectionEnd

Section "Uninstall"
  IfFileExists "$INSTDIR\portable.flag" files
  Delete "$SMPROGRAMS\Rubinho Lap Recorder.lnk"
  Delete "$DESKTOP\Rubinho Lap Recorder.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho"
  files:
  Delete "$INSTDIR\auto-update.enabled"
  Delete "$INSTDIR\Rubinho Lap Recorder.exe.previous"
  Delete "$INSTDIR\Rubinho Lap Recorder.exe.update-failed"
  Delete "$INSTDIR\portable.flag"
  Delete "$INSTDIR\Rubinho Lap Recorder.exe"
  Delete "$INSTDIR\Gheo_Interlagos.zip"
  Delete "$INSTDIR\START HERE.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
