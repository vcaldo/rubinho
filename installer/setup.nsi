Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "Sections.nsh"
Name "Rubinho Lap Recorder"
OutFile "Rubinho-Setup.exe"
VIProductVersion "${RUBINHO_VERSION}.0"
VIAddVersionKey "ProductName" "Rubinho Lap Recorder"
VIAddVersionKey "ProductVersion" "${RUBINHO_VERSION}"
VIAddVersionKey "FileDescription" "Rubinho Lap Recorder Setup"
VIAddVersionKey "FileVersion" "${RUBINHO_VERSION}"
VIAddVersionKey "LegalCopyright" ""
InstallDir "$LOCALAPPDATA\Programs\Rubinho"
SetCompressor /FINAL zlib
ShowInstDetails show
BrandingText "Rubinho | BeamNG.drive"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Close BeamNG first. Setup installs the Rubinho mod and verifies any installed Interlagos and Spa GP maps. Keep your original map ZIPs. You can install a local ZIP from Rubinho.$\r$\n$\r$\nRecord in single player with BeamNG alone. Open Rubinho later to import laps and photos."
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

Section "Rubinho Lap Recorder and native mod"
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetOverwrite on
  File "Rubinho Lap Recorder.exe"
  File "START HERE.txt"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/PORTABLE" $R1
  IfErrors register
  FileOpen $0 "$INSTDIR\portable.flag" w
  FileClose $0
  Goto done
  register:
  InitPluginsDir
  ClearErrors
  ExecWait '"$INSTDIR\Rubinho Lap Recorder.exe" --install-mod --report-file "$PLUGINSDIR\rubinho-status.txt"' $0
  IfErrors failed
  Call ShowRecorderStatus
  StrCmp $0 0 shortcuts
  StrCmp $0 2 missing
  StrCmp $0 3 incompatible
  StrCmp $0 4 game_open
  failed:
  MessageBox MB_OK|MB_ICONEXCLAMATION "Could not install the mod. See Setup details for the mod status." /SD IDOK
  Goto shortcuts
  game_open:
  MessageBox MB_OK|MB_ICONEXCLAMATION "Rubinho is installed. The mod was left unchanged. Close BeamNG and its launcher, then open Rubinho and click Install Mod." /SD IDOK
  Goto shortcuts
  missing:
  MessageBox MB_OK|MB_ICONINFORMATION "Recorder installed. Select a track in Rubinho and use Install Map ZIP to add your original GheoLei map." /SD IDOK
  Goto maps
  incompatible:
  MessageBox MB_OK|MB_ICONEXCLAMATION "Recorder installed. Check the map status in Rubinho. Enable one compatible release per track. Your files were left in place." /SD IDOK
  maps:
  DetailPrint "Select a track and click Get Map in Rubinho for the original ZIP."
  DetailPrint "Interlagos GP  https://buymeacoffee.com/gheolei/e/577459"
  DetailPrint "Spa-Francorchamps GP  https://buymeacoffee.com/gheolei/e/570029"
  shortcuts:
  CreateShortcut "$SMPROGRAMS\Rubinho Lap Recorder.lnk" "$INSTDIR\Rubinho Lap Recorder.exe"
  CreateShortcut "$DESKTOP\Rubinho Lap Recorder.lnk" "$INSTDIR\Rubinho Lap Recorder.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho" "DisplayName" "Rubinho Lap Recorder"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  done:
SectionEnd

Function ShowRecorderStatus
  ClearErrors
  FileOpen $1 "$PLUGINSDIR\rubinho-status.txt" r
  IfErrors done
  read:
  FileReadUTF16LE $1 $2
  IfErrors close
  StrCpy $2 $2 -2
  DetailPrint "$2"
  Goto read
  close:
  FileClose $1
  done:
FunctionEnd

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
  Delete "$INSTDIR\START HERE.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
