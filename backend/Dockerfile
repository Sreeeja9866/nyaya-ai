# Nyaya AI API and pilot page. Build from backend/:  docker build -t nyaya .
# Configuration comes only from the environment (see docs/deploy.md); no secrets in the image.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080

WORKDIR /app
COPY pyproject.toml ./
COPY nyaya ./nyaya
RUN pip install . && useradd --create-home --uid 10001 app
USER app

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz')"
# --proxy-headers: the host's HTTPS proxy sits in front. --no-access-log is not used: access
# logs hold only the method, path and status, never request bodies.
CMD ["sh", "-c", "exec uvicorn nyaya.api.app:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --no-server-header --timeout-keep-alive 75"]
