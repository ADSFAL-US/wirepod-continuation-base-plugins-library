# wirepod-mdns

Плагин локальных доменных имён и маршрутизации TLS. Запускается в host network.

- mDNS A-записи: `escapepod.local` (всегда ведёт на chipper), `<panel_domain>` (домен веб-панели) и опционально `<ssh_domain>` (для SSH-подключения к серверу).
- mDNS SRV `_app-proto._tcp`: `escapepod.local:8084` (как в оригинальном wire-pod, для совместимости с Vector 2.0.1).
- Логи mDNS-регистрации/переанонсов (каждые 30 сек) и access-логи nginx (HTTP и TLS stream) выводятся в stdout контейнера `wirepod-mdns` — по ним видно, дошёл ли робот до `escapepod.local`.
- nginx stream (SNI): `escapepod.local` → raw TCP passthrough на chipper (`127.0.0.1:8084`, без терминации TLS); `<panel_domain>` → внутренний nginx HTTPS (самоподписанный сертификат) → `wirepod-wui`.
- HTTP :80: `escapepod.local` → chipper check (`127.0.0.1:8085`); `<panel_domain>` → redirect на HTTPS.

## Настройки

| Ключ | По умолчанию | Описание |
|------|--------------|----------|
| `panel_domain` | `wirepod.local` | Домен панели (`.local`), не может быть `escapepod.local` |
| `ssh_domain` | `vector-server.local` | Дополнительный домен (`.local`) для SSH; пусто — не публиковать; не может совпадать с доменом панели и `escapepod.local` |

## Порты/адреса

| Переменная | По умолчанию | Назначение |
|------------|--------------|------------|
| `WIREPOD_WUI_UPSTREAM` | `127.0.0.1:18080` | Внутренний HTTP WUI |
| `WIREPOD_CHIPPER_TLS_UPSTREAM` | `127.0.0.1:8084` | TLS-порт chipper (raw passthrough) |
| `WIREPOD_CHIPPER_TLS_PORT` | `8084` | Порт в mDNS SRV `_app-proto._tcp` |
| `WIREPOD_CHIPPER_HTTP_UPSTREAM` | `127.0.0.1:8085` | HTTP check chipper |
| `WIREPOD_MDNS_HEALTH_ADDR` | `127.0.0.1:18082` | Локальный health-эндпоинт |
| `WIREPOD_MDNS_DISABLE` | `0` | Отключить mDNS-анонсы (для локальных тестов) |
| `WIREPOD_MDNS_IP` | авто | Явный IP для A-записей |
