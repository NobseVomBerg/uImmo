# uImmo - self-hosted property management
FROM python:3.13-slim

# Tesseract reads scans and photos of receipts; without it only PDFs with a text layer are read.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py LICENSE ./
COPY uimmo ./uimmo

# All data lives in one directory; mount a volume here.
ENV UIMMO_DATA=/data
VOLUME /data
EXPOSE 8090

RUN useradd --create-home --uid 10001 uimmo && mkdir -p /data && chown uimmo /data
USER uimmo

CMD ["python", "main.py", "--host", "0.0.0.0", "--port", "8090"]
