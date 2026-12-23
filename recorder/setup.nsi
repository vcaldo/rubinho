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
!define MUI_WELCOMEPAGE_TEXT "Install Rubinho Lap Recorder for Windows x64 and the original Gheo Interlagos ZIP by GheoLei (runorunoruno).$\r$\n$\r$\nOpen Rubinho and click Install Track and Install Mod. Restart BeamNG.drive and search Controls for Rubinho. Keep the recorder open while driving. Single player only."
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
