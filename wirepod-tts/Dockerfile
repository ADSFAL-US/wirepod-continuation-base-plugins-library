FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    WIREPOD_CACHE_DIR=/cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements-base.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements-base.txt

COPY requirements-audio.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements-audio.txt

COPY requirements-piper.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements-piper.txt

COPY requirements-ffmpeg.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements-ffmpeg.txt \
    && ln -sf "$(python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')" /usr/local/bin/ffmpeg \
    && ffmpeg -hide_banner -version >/dev/null

COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
