FROM python:3.12-slim-trixie
LABEL org.opencontainers.image.title="SBI Pallet Management Store Edition" org.opencontainers.image.version="3.6.4-store.1"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SBI_DOCKER=1 SBI_STORE=1 SBI_TESSERACT_PATH=/usr/bin/tesseract
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng ca-certificates tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
RUN groupadd --gid 10001 sbi && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin sbi && install -d -m 0750 -o sbi -g sbi /data && install -m 0600 -o sbi -g sbi /dev/null /data/.volume-ready
COPY --chown=10001:10001 app/ /app/
USER 10001:10001
RUN python server.py --check-ocr
EXPOSE 8082
CMD ["python","store_start.py"]
