# geointel v2 —— 多阶段构建，非 root 运行，只装运行时依赖
FROM python:3.13-slim AS build

WORKDIR /app
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip wheel --no-deps -w /wheels .

FROM python:3.13-slim

RUN useradd -m -u 10001 geointel
WORKDIR /app
COPY --from=build /wheels /wheels
COPY pyproject.toml README.md ./
COPY src ./src
COPY sources.json market_series.json questions.json ./
RUN pip install --no-cache-dir /wheels/*.whl "fastapi>=0.115" "uvicorn[standard]>=0.30" \
    && rm -rf /wheels && chown -R geointel:geointel /app

USER geointel
ENV GEOINTEL_DATA_DIR=/app/data GEOINTEL_DOCS_DIR=/app/docs \
    GEOINTEL_API_HOST=0.0.0.0 GEOINTEL_API_PORT=8000
VOLUME ["/app/data", "/app/docs"]
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=4)"
CMD ["geointel", "serve"]
