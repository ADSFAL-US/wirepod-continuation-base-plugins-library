# wirepod-grpc-adapter

Низкоуровневый gRPC-адаптер для управления роботами Vector. Принимает запросы по внутренней REST-сети wirepod и вызывает RPC на gRPC-интерфейсе робота (`ExternalInterface`, порт 443).

## Возможности

- `AppIntent` — отправка интентов, известных прошивке как App Intent;
- `UpdateSettings` — цвет глаз и громкость;
- `PullJdocs` — чтение `vic.RobotSettings` (текущая громкость робота);
- `SayText` — озвучивание текста;
- `BehaviorControl` + `DriveWheels` + `StopAllMotors` — короткое движение вперёд/назад/поворот;
- `ExternalAudioStreamPlayback` — проигрывание PCM-аудио (16 кГц, s16le) на динамике;
- `CaptureSingleImage` — снимок с камеры (JPEG в base64);
- `AudioFeed` — поток микрофонов (PCM s16le 15625 Гц, общий хаб для подписчиков).

## Как работает

1. По ESN робота адаптер запрашивает у ядра `GET /api/robots/{esn}/connection` и получает IP и SDK-токен (`guid`).
2. Устанавливает TLS-соединение с `ip:443`, доверяя сертификату робота (он берётся из TLS-рукопожатия).
3. Вызывает нужный gRPC-метод с заголовком `authorization: Bearer <guid>`.

## Методы

| Метод | Путь | Описание |
|-------|------|----------|
| `GET` | `/health` | Проверка работоспособности |
| `POST` | `/intent` | `{"esn": "...", "intent": "intent_imperative_dance", "param": ""}` — вызвать `AppIntent` |
| `POST` | `/move` | `{"esn": "...", "left": 120, "right": 120, "duration": 0.8}` — проехать/повернуть |
| `POST` | `/settings` | `{"esn": "...", "eye_color": "COLOR_BLUE"}` или `{"esn": "...", "volume_level": "VOLUME_3"}` |
| `POST` | `/say` | `{"esn": "...", "text": "Hello!"}` — произнести текст |
| `POST` | `/play` | `{"esn": "...", "audio_base64": "...", "sample_rate": 16000, "volume": 100}` — проиграть PCM на роботе |
| `POST` | `/volume` | `{"esn": "..."}` — текущая громкость робота (0–5) |
| `POST` | `/photo` | `{"esn": "...", "high_resolution": true}` — фото с камеры (base64 JPEG) |
| `GET` | `/audio/stream?esn=...` | Поток микрофонов (chunked PCM s16le, 15625 Гц) |

## Переменные окружения

- `WIREPOD_CORE_URL` — адрес ядра (по умолчанию `http://core:8000`);
- `WIREPOD_ROBOT_GRPC_PORT` — порт SDK-gRPC робота (по умолчанию `443`);
- `WIREPOD_ROBOT_GRPC_TIMEOUT` — таймаут gRPC-запроса в секундах (по умолчанию `10`).

## Разработка

```bash
pip install -r requirements.txt
pytest
```
