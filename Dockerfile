# uImmo as a container.
#   Ready-made image:  nobsevomberg/uimmo on Docker Hub, ghcr.io/nobsevomberg/uimmo   (built by GitHub Actions, see .github/workflows/release.yml)
#   Build it yourself: docker compose up -d --build  (see compose.yaml)
FROM python:3.13-slim

# Tesseract reads scans and photos of receipts; without it only PDFs with a text layer are read.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first: a layer of their own that survives code changes in the build cache.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py LICENSE docker-entrypoint.sh ./
COPY uimmo ./uimmo

# All data lives in one directory; mount a volume or a host folder there.
ENV UIMMO_DATA=/data \
    PYTHONUNBUFFERED=1

# Unprivileged app user. The entrypoint starts as root, hands the data directory to this user
# and then drops its rights - so a bind mount that Docker created as root (Unraid, Proxmox)
# works without manual steps. sed removes Windows line ends from the script, should a build
# on Windows have brought them along.
RUN useradd --create-home --uid 1000 uimmo \
    && mkdir -p /data \
    && chown -R uimmo:uimmo /data /app \
    && sed -i 's/\r$//' docker-entrypoint.sh \
    && chmod +x docker-entrypoint.sh

VOLUME /data
EXPOSE 8090

# Healthy as soon as the app answers. /healthz needs no login and is not written to the log.
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8090/healthz', timeout=4)"

ENTRYPOINT ["/app/docker-entrypoint.sh"]
