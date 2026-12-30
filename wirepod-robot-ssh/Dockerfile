FROM python:3.12-alpine

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements-base.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements-base.txt

COPY requirements-ssh.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements-ssh.txt

COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
