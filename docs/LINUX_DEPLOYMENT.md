# Развёртывание OpenMath на Linux (Astra Linux, РЕД ОС, Ubuntu) и Docker

OpenMath поддерживает два автономных сценария развёртывания на Linux без установки системного Python у пользователей:
1. Автономные пакеты **`.deb`** и **`.AppImage`** (для рабочих станций на Astra Linux 1.7/1.8, РЕД ОС 7.3/8, Ubuntu 20.04+, Debian 11+).
2. **On-premise Docker / Docker Compose** (для локального сервера конструкторского бюро, проектного института или кафедры вуза).

## 1. Установка `.deb` (Astra Linux / Debian / Ubuntu)

Пакет `openmath_<version>_amd64.deb` содержит встроенный рантайм в `/opt/openmath/openmath-backend/`, команды `/usr/bin/openmath` и `/usr/bin/openmath-desktop`, ярлык меню приложений и MIME-ассоциации для `.mcdx` (`application/x-mathcad-prime`) и `.omath.json` (`application/x-openmath-sheet`). В `Depends` указан только `libc6` (системный `python3` не требуется).

```bash
sudo dpkg -i openmath_*_amd64.deb

# Проверка автономного запуска
openmath --version
openmath cad doctor

# Запуск интерфейса с открытием расчётного листа
openmath-desktop examples/shaft_machine_design.omath.json
```

## 2. Запуск `.AppImage` (РЕД ОС / любой Linux x86_64)

Портативный образ `OpenMath-<version>-x86_64.AppImage` не требует прав `root` и системного Python:

```bash
chmod +x OpenMath-*-x86_64.AppImage
./OpenMath-*-x86_64.AppImage --version
./OpenMath-*-x86_64.AppImage
```

В средах без FUSE (контейнеры, изолированные серверы) используйте переменную окружения:

```bash
APPIMAGE_EXTRACT_AND_RUN=1 ./OpenMath-*-x86_64.AppImage serve --host 127.0.0.1 --port 8000
```

## 3. Самостоятельная сборка `.deb` и `.AppImage` из исходников

Скрипт `packaging/linux/build_linux_bundle.sh` собирает фронтенд `web/dist`, замораживает `openmath-backend` через PyInstaller (`--onedir` с `examples`, `web/dist`, `openmath/mcdx/xsd`, `pint`, `latex2mathml`) и упаковывает оба пакета + `SHA256SUMS.txt`:

```bash
sudo apt-get update && sudo apt-get install -y dpkg-dev fonts-dejavu-core desktop-file-utils curl
python3 -m pip install -e . pyinstaller
bash packaging/linux/build_linux_bundle.sh
```

Автоматическая сборка и smoke-проверка в стерильном окружении `env -i PATH=/usr/bin:/bin` (без системного Python) настроены в `.github/workflows/release-linux.yml`.

## 4. On-premise развёртывание через Docker Compose

Корневой `Dockerfile` использует multi-stage сборку (`node:22-alpine` -> `python:3.12-slim`), работает от непривилегированного пользователя `openmath` (`UID 10001`), включает шрифты DejaVu для корректного кириллического PDF-экспорта и встроенный `HEALTHCHECK` на `/api/health`.

```bash
# Сборка и запуск локального сервера на порту 8000
docker compose up -d --build

# Проверка состояния и healthcheck
docker compose ps
curl -fsS http://127.0.0.1:8000/api/health
```

Переопределение порта:

```bash
OPENMATH_PORT=8080 docker compose up -d
```

### Ограничения и безопасность в закрытом контуре

- Контейнер запускается с `no-new-privileges:true` и без прав `root`.
- Внешние облачные вызовы не выполняются: все вычисления, парсинг `.mcdx`, экспорт PDF/DOCX/XLSX и CAD-синхронизация `.FCStd`/DXF/OpenSCAD работают полностью локально.
- Для публикации внутри корпоративной сети рекомендуется поставить обратный прокси (Nginx/Caddy) с TLS перед портом `8000`.
