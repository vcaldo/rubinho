Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "FileFunc.nsh"
Name "Rubinho Lap Recorder"
OutFile "Rubinho-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\Rubinho"
SetCompressor /FINAL zlib
BrandingText "Rubinho | BeamNG.drive"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Install Rubinho Lap Recorder for Windows x64 and the original Gheo Interlagos ZIP by GheoLei (runorunoruno).$\r$\n$\r$\nOpen Rubinho and use Install Track to verify the track and add it to BeamNG.drive. Single player only."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Rubinho Lap Recorder.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section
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

Section "Uninstall"
  IfFileExists "$INSTDIR\portable.flag" files
  Delete "$SMPROGRAMS\Rubinho Lap Recorder.lnk"
  Delete "$DESKTOP\Rubinho Lap Recorder.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rubinho"
  files:
  Delete "$INSTDIR\portable.flag"
  Delete "$INSTDIR\Rubinho Lap Recorder.exe"
  Delete "$INSTDIR\Gheo_Interlagos.zip"
  Delete "$INSTDIR\START HERE.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
