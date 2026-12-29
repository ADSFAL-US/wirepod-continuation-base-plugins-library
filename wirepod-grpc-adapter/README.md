# wirepod-grpc-adapter

Низкоуровневый gRPC-адаптер для управления роботами Vector. Принимает запросы по внутренней REST-сети wirepod и вызывает `AppIntent` на gRPC-интерфейсе робота (`ExternalInterface`, порт 443).

## Как работает

1. По ESN робота адаптер запрашивает у ядра `GET /api/robots/{esn}/connection` и получает IP и SDK-токен (`guid`).
2. Устанавливает TLS-соединение с `ip:443`, доверяя сертификату робота (он берётся из TLS-рукопожатия).
3. Вызывает gRPC-метод `/Anki.Vector.external_interface.ExternalInterface/AppIntent` с заголовком `authorization: Bearer <guid>`.
4. `param` — необязательная строка параметров интента (обычно JSON-строка, см. `IntentResponse`/`AppIntentRequest`).

## Методы

| Метод | Путь | Описание |
|-------|------|----------|
| `GET` | `/health` | Проверка работоспособности |
| `POST` | `/intent` | `{"esn": "...", "intent": "intent_imperative_dance", "param": ""}` — отправить интент роботу |

## Переменные окружения

- `WIREPOD_CORE_URL` — адрес ядра (по умолчанию `http://core:8000`);
- `WIREPOD_ROBOT_GRPC_PORT` — порт SDK-gRPC робота (по умолчанию `443`);
- `WIREPOD_ROBOT_GRPC_TIMEOUT` — таймаут gRPC-запроса в секундах (по умолчанию `10`).

## Разработка

```bash
pip install -r requirements.txt
pytest
```
