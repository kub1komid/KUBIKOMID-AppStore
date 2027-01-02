FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CCTV_REQUIRE_MOUNT=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tzdata ca-certificates && rm -rf /var/lib/apt/lists/*
RUN install -d -m 0700 -o 1000 -g 1000 /data
WORKDIR /app
COPY requirements-docker.txt .
RUN pip install --no-cache-dir -r requirements-docker.txt
COPY server/ /app/
EXPOSE 8092 8093
CMD ["python","-m","uvicorn","app:app","--host","0.0.0.0","--port","8092","--workers","1","--no-access-log","--timeout-graceful-shutdown","10"]
