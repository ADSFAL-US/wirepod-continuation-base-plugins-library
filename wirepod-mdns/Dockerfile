FROM python:3.12-alpine AS pydeps

RUN pip install --no-cache-dir --no-compile --target /out zeroconf

FROM nginx:1.27-alpine-slim

RUN apk add --no-cache openssl python3

ENV PYTHONPATH=/out

WORKDIR /app

COPY --from=pydeps /out /out
COPY app ./app

EXPOSE 80 443

ENTRYPOINT ["python3", "-u", "/app/app/controller.py"]
