# ClipForge engine + interface. CPU only.
#   docker build -t clipforge .
#   docker run --rm -p 127.0.0.1:8766:8766 -v clipforge-data:/app/data clipforge
FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 PORT=8766 CLIPFORGE_DATA=/app/data HF_HOME=/app/data/models

# ffmpeg (with libass), a caption font, and Node.js 20 (Debian trixie) as yt-dlp's JS runtime for YouTube
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core nodejs ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY clipforge ./clipforge
COPY server.py index.html ./

RUN useradd --create-home --uid 1000 clipforge && mkdir -p /app/data && chown -R clipforge /app/data
USER clipforge
VOLUME ["/app/data"]
EXPOSE 8766
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8766/api/health',timeout=4)" || exit 1
CMD ["python", "server.py"]
