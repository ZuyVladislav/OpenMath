; OpenMath Windows x64 Installer (NSIS Modern UI 2, Apache-2.0)
; Bundles OpenMath Desktop.exe + openmath-backend sidecar for 100% offline use.
; Supports interactive and silent enterprise deployment (`/S`), Start Menu &
; Desktop shortcuts, per-user HKCU double-click associations for `.omath`,
; `.omath.json`, `.mcdx`, and `.xmcd`, and clean uninstallation.

!ifndef APP_VERSION
  !define APP_VERSION "0.7.10"
!endif
!ifndef STAGE_DIR
  !define STAGE_DIR "..\..\build\windows-portable\dist-portable"
!endif
!ifndef OUT_FILE
  !define OUT_FILE "..\..\out\OpenMath-Setup-x64.exe"
!endif
!ifndef LICENSE_FILE
  !define LICENSE_FILE "..\..\LICENSE"
!endif

!include "MUI2.nsh"
!include "FileFunc.nsh"

Name "OpenMath ${APP_VERSION}"
Caption "OpenMath ${APP_VERSION} Setup"
OutFile "${OUT_FILE}"
Unicode True
InstallDir "$LOCALAPPDATA\Programs\OpenMath"
InstallDirRegKey HKCU "Software\OpenMath" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\OpenMath Desktop.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Launch OpenMath Desktop"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${LICENSE_FILE}"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Russian"
!insertmacro MUI_LANGUAGE "English"

Section "OpenMath Desktop & Engine (required)" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"

  ; Install OpenMath Desktop.exe, openmath-backend sidecar, licenses and helper scripts
  File /r "${STAGE_DIR}\*.*"

  WriteRegStr HKCU "Software\OpenMath" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\OpenMath" "Version" "${APP_VERSION}"

  ; Start Menu shortcuts
  CreateDirectory "$SMPROGRAMS\OpenMath"
  CreateShortcut "$SMPROGRAMS\OpenMath\OpenMath.lnk" "$INSTDIR\OpenMath Desktop.exe"
  CreateShortcut "$SMPROGRAMS\OpenMath\Uninstall OpenMath.lnk" "$INSTDIR\Uninstall.exe"

  ; Add/Remove Programs registration (HKCU, zero Administrator rights required)
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "DisplayName" "OpenMath ${APP_VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "DisplayIcon" "$INSTDIR\OpenMath Desktop.exe,0"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "Publisher" "Vladislav Zyuzin"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "URLInfoAbout" "https://github.com/ZuyVladislav/OpenMath"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "EstimatedSize" "$0"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "NoRepair" 1

  WriteUninstaller "$INSTDIR\Uninstall.exe"
SectionEnd

Section "File associations (.omath, .mcdx, .xmcd)" SecAssociations
  ; Per-user HKCU double-click file associations (zero Administrator rights required)
  WriteRegStr HKCU "Software\Classes\.omath" "" "OpenMath.Worksheet"
  WriteRegStr HKCU "Software\Classes\.omath" "Content Type" "application/x-openmath-sheet"
  WriteRegStr HKCU "Software\Classes\.omath.json" "" "OpenMath.Worksheet"
  WriteRegStr HKCU "Software\Classes\.omath.json" "Content Type" "application/json"

  WriteRegStr HKCU "Software\Classes\.mcdx" "" "OpenMath.MathcadWorksheet"
  WriteRegStr HKCU "Software\Classes\.mcdx" "Content Type" "application/x-mathcad-prime"

  WriteRegStr HKCU "Software\Classes\.xmcd" "" "OpenMath.Mathcad15Worksheet"
  WriteRegStr HKCU "Software\Classes\.xmcd" "Content Type" "application/x-mathcad-xml"

  WriteRegStr HKCU "Software\Classes\OpenMath.Worksheet" "" "OpenMath Engineering Worksheet"
  WriteRegStr HKCU "Software\Classes\OpenMath.Worksheet\DefaultIcon" "" "$INSTDIR\OpenMath Desktop.exe,0"
  WriteRegStr HKCU "Software\Classes\OpenMath.Worksheet\shell\open\command" "" '"$INSTDIR\OpenMath Desktop.exe" "%1"'

  WriteRegStr HKCU "Software\Classes\OpenMath.MathcadWorksheet" "" "Mathcad Prime Worksheet (OpenMath)"
  WriteRegStr HKCU "Software\Classes\OpenMath.MathcadWorksheet\DefaultIcon" "" "$INSTDIR\OpenMath Desktop.exe,0"
  WriteRegStr HKCU "Software\Classes\OpenMath.MathcadWorksheet\shell\open\command" "" '"$INSTDIR\OpenMath Desktop.exe" "%1"'

  WriteRegStr HKCU "Software\Classes\OpenMath.Mathcad15Worksheet" "" "Mathcad 15 XML Worksheet (OpenMath)"
  WriteRegStr HKCU "Software\Classes\OpenMath.Mathcad15Worksheet\DefaultIcon" "" "$INSTDIR\OpenMath Desktop.exe,0"
  WriteRegStr HKCU "Software\Classes\OpenMath.Mathcad15Worksheet\shell\open\command" "" '"$INSTDIR\OpenMath Desktop.exe" "%1"'

  System::Call 'shell32.dll::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd

Section "Desktop shortcut" SecDesktopShortcut
  CreateShortcut "$DESKTOP\OpenMath.lnk" "$INSTDIR\OpenMath Desktop.exe"
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\OpenMath.lnk"
  RMDir /r "$SMPROGRAMS\OpenMath"

  DeleteRegKey HKCU "Software\Classes\.omath"
  DeleteRegKey HKCU "Software\Classes\.omath.json"
  DeleteRegKey HKCU "Software\Classes\.mcdx"
  DeleteRegKey HKCU "Software\Classes\.xmcd"
  DeleteRegKey HKCU "Software\Classes\OpenMath.Worksheet"
  DeleteRegKey HKCU "Software\Classes\OpenMath.MathcadWorksheet"
  DeleteRegKey HKCU "Software\Classes\OpenMath.Mathcad15Worksheet"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath"
  DeleteRegKey HKCU "Software\OpenMath"

  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR"

  System::Call 'shell32.dll::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd
