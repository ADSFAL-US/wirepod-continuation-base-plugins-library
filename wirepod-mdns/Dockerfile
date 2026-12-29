FROM nginx:1.27-alpine

RUN apk add --no-cache openssl python3 py3-pip \
    && pip install --no-cache-dir --break-system-packages zeroconf

WORKDIR /app

COPY app ./app

EXPOSE 80 443

ENTRYPOINT ["python3", "-u", "/app/app/controller.py"]
