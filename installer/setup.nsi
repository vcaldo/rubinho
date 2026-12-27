Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "Sections.nsh"
Name "Rubinho Installer"
OutFile "Rubinho-Setup.exe"
VIProductVersion "${RUBINHO_VERSION}.0"
VIAddVersionKey "ProductName" "Rubinho Installer"
VIAddVersionKey "ProductVersion" "${RUBINHO_VERSION}"
VIAddVersionKey "FileDescription" "Rubinho Installer for BeamNG.drive"
VIAddVersionKey "FileVersion" "${RUBINHO_VERSION}"
VIAddVersionKey "LegalCopyright" ""
InstallDir "$LOCALAPPDATA\Programs\Rubinho"
SetCompressor /FINAL zlib
ShowInstDetails show
BrandingText "Rubinho | BeamNG.drive"
!define MUI_ICON "rubinho.ico"
!define MUI_UNICON "rubinho.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Close BeamNG, its launcher and any older copy of Rubinho. Setup installs the app and recording mod, then checks your tracks. Add maps separately in Tracks.$\r$\n$\r$\nRecord with BeamNG alone. Open Rubinho to import and share laps. Your first launch copies old recordings and settings without removing the originals."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_PAGE_CUSTOMFUNCTION_PRE LoadPreferences
!define MUI_COMPONENTSPAGE_TEXT_TOP "Automatic app updates are optional. Change this later in Settings. This choice does not publish laps."
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Rubinho Lap Recorder.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Rubinho Installer and recording mod"
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetOverwrite on
  File "Rubinho Lap Recorder.exe"
  File "START HERE.txt"
  SetOutPath "$INSTDIR\licenses"
  File "licenses\*.txt"
  SetOutPath "$INSTDIR"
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
  MessageBox MB_OK|MB_ICONEXCLAMATION "The app is installed. Open Overview to check the mod version and BeamNG folder, then follow the next step." /SD IDOK
  Goto shortcuts
  game_open:
  MessageBox MB_OK|MB_ICONINFORMATION "Rubinho is installed. The mod was left unchanged. Close BeamNG and its launcher, then open Rubinho and check again." /SD IDOK
  Goto shortcuts
  missing:
  MessageBox MB_OK|MB_ICONINFORMATION "Recorder installed. Open Tracks in Rubinho and use Install ZIP to add your original GheoLei map." /SD IDOK
  Goto maps
  incompatible:
  MessageBox MB_OK|MB_ICONEXCLAMATION "Recorder installed. Check the map status in Rubinho. Enable one compatible release per track. Your files were left in place." /SD IDOK
  maps:
  DetailPrint "Select a track and click Get Map in Rubinho for the original ZIP."
  DetailPrint "Interlagos GP  https://buymeacoffee.com/gheolei/e/577459"
  DetailPrint "Spa-Francorchamps GP  https://buymeacoffee.com/gheolei/e/570029"
  DetailPrint "Suzuka  https://www.beamng.com/threads/suzuka-circuit-free.111784/"
  DetailPrint "Marina Bay  https://www.beamng.com/threads/singapore-marina-bay-circuit-free.112962/"
  DetailPrint "Nürburgring  https://www.beamng.com/threads/nordschleife-n%C3%BCrburgring-2026-free.111335/"
  shortcuts:
  CreateShortcut "$SMPROGRAMS\Rubinho Installer.lnk" "$INSTDIR\Rubinho Lap Recorder.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho" "DisplayName" "Rubinho Installer"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho" "DisplayVersion" "${RUBINHO_VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho" "InstallLocation" "$INSTDIR"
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

Section /o "Install signed app updates on exit" AutoUpdate
  FileOpen $0 "$INSTDIR\auto-update.enabled" w
  FileClose $0
SectionEnd

Function .onInit
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/PORTABLE" $R1
  IfErrors 0 options
  ; Version 1.x only registered the quoted path to Uninstall.exe.
  ReadRegStr $R2 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho" "UninstallString"
  StrCmp $R2 "" portableLegacy
  StrCpy $R3 $R2 1
  StrCmp $R3 '"' 0 options
  StrCpy $R2 $R2 -1 1
  ${GetParent} "$R2" $R3
  Goto previous
  portableLegacy:
  StrCpy $R3 "$DESKTOP\Rubinho Lap Recorder"
  previous:
  IfFileExists "$R3\Rubinho Lap Recorder.exe" 0 options
  IfFileExists "$R3\auto-update.enabled" 0 options
  SectionSetFlags ${AutoUpdate} ${SF_SELECTED}
  options:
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
  Delete "$SMPROGRAMS\Rubinho Installer.lnk"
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
  Delete "$INSTDIR\licenses\GPL-3.txt"
  Delete "$INSTDIR\licenses\LGPL-3.txt"
  Delete "$INSTDIR\licenses\NOTICE.txt"
  RMDir "$INSTDIR\licenses"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
