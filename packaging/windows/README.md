# OpenMath Windows Portable Packaging

Параметризованный скрипт `build_windows_portable.ps1` собирает автономный портативный архив `out/OpenMath-Windows-x64.zip` (без необходимости установки Python у конечного пользователя).

## Что входит в архив

- `OpenMath Desktop.exe` (Tauri v2 GUI оболочка);
- `openmath-backend/` (PyInstaller `--onedir` с `examples`, `web/dist`, `openmath/mcdx/xsd`, `pint`, `latex2mathml`);
- `register_mcdx_association.ps1` (регистрация ассоциации `.mcdx` в Windows без прав администратора);
- `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md`.

## Запуск сборки

```powershell
pwsh -File packaging/windows/build_windows_portable.ps1
```

Все кэши (`pip`, `npm`, `pyinstaller`, `cargo-target`) автоматически изолируются в `<RepoRoot>/.cache` (можно переопределить через `-CacheDir`).
