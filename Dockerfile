# syntax=docker/dockerfile:1
# Multi-stage hardened on-premise OpenMath Studio image (Apache-2.0; fail-closed server profile).

FROM node:22-alpine AS frontend-builder
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM rust:1.90-slim-bookworm AS rust-builder
WORKDIR /build
RUN apt-get update -qq \
    && apt-get install -y --no-install-recommends python3 python3-pip \
    && rm -rf /var/lib/apt/lists/* \
    && pip3 install --no-cache-dir --break-system-packages "maturin>=1.10,<2"
COPY crates/openmath-excel ./crates/openmath-excel
COPY crates/openmath-fem ./crates/openmath-fem
COPY crates/openmath-units ./crates/openmath-units
COPY crates/openmath-cas ./crates/openmath-cas
COPY crates/openmath-num ./crates/openmath-num
ENV RUSTFLAGS="--remap-path-prefix=/build=/src --remap-path-prefix=/usr/local/cargo=/cargo -C strip=symbols"
RUN maturin build \
        --manifest-path crates/openmath-excel/Cargo.toml \
        --release \
        --locked \
        --out /wheels \
    && maturin build \
        --manifest-path crates/openmath-fem/Cargo.toml \
        --release \
        --locked \
        --out /wheels \
    && maturin build \
        --manifest-path crates/openmath-units/Cargo.toml \
        --release \
        --locked \
        --out /wheels \
    && maturin build \
        --manifest-path crates/openmath-cas/Cargo.toml \
        --release \
        --locked \
        --out /wheels \
    && maturin build \
        --manifest-path crates/openmath-num/Cargo.toml \
        --release \
        --locked \
        --out /wheels

FROM python:3.12-slim AS runtime

ARG OPENMATH_VERSION=0.9.9

LABEL org.opencontainers.image.title="OpenMath Studio" \
      org.opencontainers.image.description="Open-source engineering calculation notebook compatible with PTC Mathcad Prime (.mcdx)" \
      org.opencontainers.image.version="${OPENMATH_VERSION}" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/ZuyVladislav/OpenMath"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OPENMATH_HOST=0.0.0.0 \
    OPENMATH_PORT=8000 \
    OPENMATH_PROFILE=server \
    OPENMATH_ISOLATED_WORKER=1 \
    OPENMATH_WORKER_POOL_SIZE=2 \
    OPENMATH_EVAL_TIMEOUT_SEC=30 \
    OPENMATH_WORKER_MEMORY_MB=1024 \
    OPENMATH_RATE_LIMIT_RPM=120 \
    OPENMATH_MAX_SESSIONS=128 \
    OPENMATH_SESSION_TTL_SEC=1800 \
    OPENMATH_MAX_BODY_BYTES=33554432 \
    OPENMATH_MAX_CONCURRENT_EVALS=16 \
    OPENMATH_ROOT=/app \
    OPENMATH_DATA_DIR=/data

RUN apt-get update -qq \
    && apt-get install -y --no-install-recommends fonts-dejavu-core curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 openmath \
    && useradd --uid 10001 --gid openmath --create-home --shell /usr/sbin/nologin openmath

WORKDIR /app

COPY pyproject.toml MANIFEST.in README.md LICENSE NOTICE THIRD_PARTY_NOTICES.md ./
COPY openmath/ ./openmath/
COPY schemas/ ./schemas/
COPY examples/ ./examples/
COPY --from=frontend-builder /app/web/dist ./web/dist
COPY --from=rust-builder /wheels /tmp/wheels

RUN python -m pip install --no-cache-dir \
        /tmp/wheels/openmath_excel-*.whl \
        /tmp/wheels/openmath_fem-*.whl \
        /tmp/wheels/openmath_units-*.whl \
        /tmp/wheels/openmath_cas-*.whl \
        /tmp/wheels/openmath_num-*.whl \
        . \
    && rm -rf /tmp/wheels \
    && mkdir -p /data \
    && chown -R openmath:openmath /app /data

USER openmath

EXPOSE 8000
STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

CMD ["openmath", "serve", "--host", "0.0.0.0", "--port", "8000"]
