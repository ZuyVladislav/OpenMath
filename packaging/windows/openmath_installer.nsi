; OpenMath Windows x64 Installer (NSIS Modern UI 2, Apache-2.0)
; Supports silent enterprise deployment (`/S`), offline operation, and double-click
; associations for `.omath`, `.omath.json`, and `.mcdx`.

!ifndef APP_VERSION
  !define APP_VERSION "0.7.1"
!endif
!ifndef STAGE_DIR
  !define STAGE_DIR "..\..\build\windows-portable\dist-portable"
!endif
!ifndef OUT_FILE
  !define OUT_FILE "..\..\out\OpenMath-Setup-${APP_VERSION}-x64.exe"
!endif

!include "MUI2.nsh"

Name "OpenMath ${APP_VERSION}"
OutFile "${OUT_FILE}"
Unicode True
InstallDir "$LOCALAPPDATA\Programs\OpenMath"
InstallDirRegKey HKCU "Software\OpenMath" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "..\..\LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Russian"
!insertmacro MUI_LANGUAGE "English"

Section "OpenMath Desktop" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  File /r "${STAGE_DIR}\*.*"

  WriteRegStr HKCU "Software\OpenMath" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\OpenMath" "Version" "${APP_VERSION}"

  ; File associations: .omath and .mcdx (per-user HKCU, zero admin required)
  WriteRegStr HKCU "Software\Classes\.omath" "" "OpenMath.Worksheet"
  WriteRegStr HKCU "Software\Classes\.omath" "Content Type" "application/x-openmath-sheet"
  WriteRegStr HKCU "Software\Classes\.mcdx" "" "OpenMath.MathcadWorksheet"
  WriteRegStr HKCU "Software\Classes\.mcdx" "Content Type" "application/x-mathcad-prime"

  WriteRegStr HKCU "Software\Classes\OpenMath.Worksheet" "" "OpenMath Engineering Worksheet"
  WriteRegStr HKCU "Software\Classes\OpenMath.Worksheet\DefaultIcon" "" "$INSTDIR\OpenMath Desktop.exe,0"
  WriteRegStr HKCU "Software\Classes\OpenMath.Worksheet\shell\open\command" "" '"$INSTDIR\OpenMath Desktop.exe" "%1"'

  WriteRegStr HKCU "Software\Classes\OpenMath.MathcadWorksheet" "" "Mathcad Prime Worksheet (OpenMath)"
  WriteRegStr HKCU "Software\Classes\OpenMath.MathcadWorksheet\DefaultIcon" "" "$INSTDIR\OpenMath Desktop.exe,0"
  WriteRegStr HKCU "Software\Classes\OpenMath.MathcadWorksheet\shell\open\command" "" '"$INSTDIR\OpenMath Desktop.exe" "%1"'

  ; Start Menu & Desktop shortcuts
  CreateDirectory "$SMPROGRAMS\OpenMath"
  CreateShortcut "$SMPROGRAMS\OpenMath\OpenMath.lnk" "$INSTDIR\OpenMath Desktop.exe"
  CreateShortcut "$SMPROGRAMS\OpenMath\Uninstall OpenMath.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\OpenMath.lnk" "$INSTDIR\OpenMath Desktop.exe"

  ; Add/Remove Programs registration
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "DisplayName" "OpenMath ${APP_VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "Publisher" "Vladislav Zyuzin"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath" "NoRepair" 1

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  System::Call 'shell32.dll::SHChangeNotify(i, i, i, i) v (0x08000000, 0, 0, 0)'
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\OpenMath.lnk"
  RMDir /r "$SMPROGRAMS\OpenMath"
  DeleteRegKey HKCU "Software\Classes\.omath"
  DeleteRegKey HKCU "Software\Classes\OpenMath.Worksheet"
  DeleteRegKey HKCU "Software\Classes\OpenMath.MathcadWorksheet"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenMath"
  DeleteRegKey HKCU "Software\OpenMath"
  RMDir /r "$INSTDIR"
  System::Call 'shell32.dll::SHChangeNotify(i, i, i, i) v (0x08000000, 0, 0, 0)'
SectionEnd
