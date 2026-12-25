# OpenMath Linux Standalone Packaging (`.deb` + `.AppImage`)

Автономная сборка OpenMath для **Astra Linux 1.7/1.8**, **РЕД ОС 7.3/8**, **Ubuntu 20.04+** и **Debian 11+** без установки Python и pip в целевую систему.

## Состав поставки

1. **`openmath_<version>_amd64.deb`** — системный пакет для Astra Linux / Ubuntu / Debian:
   - устанавливает самодостаточный бинарник в `/opt/openmath/openmath-backend/`;
   - добавляет команды `/usr/bin/openmath` и `/usr/bin/openmath-desktop`;
   - регистрирует ярлык меню приложений (`/usr/share/applications/openmath.desktop`) и MIME-ассоциации для `.mcdx` (`application/x-mathcad-prime`) и `.omath.json` (`application/x-openmath-sheet`);
   - в `Depends` только `libc6` (0% системных Python-зависимостей и 0% GPL-библиотек в рантайме).
2. **`OpenMath-<version>-x86_64.AppImage`** — портативный образ для РЕД ОС, Astra Linux и любого Linux x86_64:
   - запускается без прав `root` и без установки системных пакетов;
   - поддерживает запуск в контейнерах без FUSE через `APPIMAGE_EXTRACT_AND_RUN=1`.

## Локальная сборка

```bash
python3 -m pip install -e . pyinstaller
bash packaging/linux/build_linux_bundle.sh
```

## Установка и запуск

```bash
# Astra Linux / Ubuntu / Debian (.deb)
sudo dpkg -i dist/linux/openmath_*_amd64.deb
openmath --version
openmath-desktop examples/shaft_machine_design.omath.json

# РЕД ОС / любой Linux (.AppImage)
chmod +x dist/linux/OpenMath-*-x86_64.AppImage
./dist/linux/OpenMath-*-x86_64.AppImage --version
./dist/linux/OpenMath-*-x86_64.AppImage
```
