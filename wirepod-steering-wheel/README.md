# wirepod-steering-wheel

Плагин высокоуровневого управления роботами Vector: каталог облачных интентов, выбор робота и отправка интентов через `wirepod-grpc-adapter`. Также предоставляет инструменты (`tools` / `tool_call`) для агента `wirepod-agent-server`.

## Зависимости

- `wirepod-grpc-adapter` — обязательный плагин, выполняет gRPC-вызовы `AppIntent` к роботу.

## Как работает

1. Список роботов берётся из ядра (`GET /api/robots`).
2. `POST /speak` пересылает PCM-аудио в `wirepod-grpc-adapter` (`POST /play`).
3. `POST /intent` проверяет имя интента по каталогу и выбирает способ доставки:
   - облачные интенты с записью в `App Intent` прошивки переводятся в app-intent имя и уходят в `wirepod-grpc-adapter` (`POST /intent`);
   - движение (`вперёд/назад/налево/направо/разворот`) — в `POST /move` (SDK behavior control + колёса);
   - цвет глаз, громкость и «без звука» — в `POST /settings`;
   - приветствия/эмоции без App Intent — в `POST /say` (озвучка через `SayText`);
   - интенты, которые прошивка не принимает через SDK/AppIntent (например, `intent_clock_time`), возвращают понятную ошибку 400.
4. `GET /intents` отдаёт каталог всех 65 облачных интентов (с полями `supported` и `transport`) и готовых действий для кнопок WUI.
5. `GET /tools` и `POST /tools/call` реализуют контракт HTTP-addon для `wirepod-agent-server`:
   - `list_robots` — список роботов;
   - `list_intents` — каталог интентов и действий;
   - `send_intent` — отправить интент роботу (`esn`, `intent`, опционально `param`);
   - `take_photo` — сделать фото с камеры робота (base64 JPEG для vision-моделей).

## Методы

| Метод | Путь | Описание |
|-------|------|----------|
| `GET` | `/health` | Проверка работоспособности |
| `GET` | `/robots` | Список роботов из ядра |
| `GET` | `/intents` | Каталог интентов и действий |
| `POST` | `/intent` | `{"esn": "...", "intent": "intent_imperative_dance", "param": ""}` |
| `POST` | `/speak` | `{"esn": "...", "audio_base64": "...", "sample_rate": 16000, "volume": 80}` |
| `POST` | `/volume` | `{"esn": "..."}` — текущая громкость робота (0–5) |
| `GET` | `/tools` | Инструменты для агента |
| `POST` | `/tools/call` | Вызов инструмента агентом |

## Переменные окружения

- `WIREPOD_CORE_URL` — адрес ядра (по умолчанию `http://core:8000`);
- `WIREPOD_GRPC_ADAPTER_URL` — адрес адаптера (по умолчанию `http://wirepod-grpc-adapter:8000`);
- `WIREPOD_STEERING_TIMEOUT` — таймаут запросов к ядру/адаптеру в секундах (по умолчанию `15`).

## Разработка

```bash
pip install -r requirements.txt
pytest
```
