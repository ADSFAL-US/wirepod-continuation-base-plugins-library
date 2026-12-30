# wirepod-agent-server

Агентная среда wirepod continuation: принимает сообщения, выбирает установленного провайдера, поддерживает tool calls (function calling) и MCP-инструменты из addon-плагинов. Плагин самостоятельный (FastAPI + httpx, без SDK).

## Как работает

1. Настройки читаются из ядра (`GET /api/plugins/wirepod-agent-server/options`).
2. Провайдеры ищутся динамически: ядро отдаёт список запущенных плагинов, agent-server опрашивает `/info` тех, кто объявил метод `info`, и берёт оттуда возможности (`requires_api_key`, `supports_base_url`, `default_base_url`, ...).
3. Модели запрашиваются у выбранного провайдера (`GET /v1/models`).
4. Инструменты собираются из addon-плагинов:
   - HTTP-addon: плагин объявляет методы с `id: "tools"` (`GET`, список OpenAI-инструментов) и `id: "tool_call"` (`POST`, вызов инструмента);
   - MCP-addon: плагин объявляет метод с `id: "mcp"` (streamable HTTP JSON-RPC endpoint), agent-server сам делает `initialize`, `tools/list`, `tools/call`.
5. Запрос к провайдеру идёт в формате OpenAI chat completions через внутреннюю docker-сеть:
   - `POST http://<provider>:8000/v1/chat/completions`
   - `Authorization: Bearer <api_key>` (если ключ задан)
   - `X-Wirepod-Base-Url: <base_url>` (если задан)
6. Цикл tool calls повторяется до финального ответа или `max_tool_rounds`.

## Методы

| Метод | Путь | Описание |
|-------|------|----------|
| `GET` | `/health` | Проверка работоспособности |
| `GET` | `/providers` | Установленные провайдеры и их возможности |
| `GET` | `/models` | Модели выбранного провайдера |
| `GET` | `/tools` | Мерж инструментов из addon-плагинов и MCP |
| `POST` | `/message` | `{"message": "...", "history": [...]}` → `{"reply", "messages", "tool_calls"}` |
| `POST` | `/voice_message` | `{"esn": "...", "message": "...", "history": [...]}` — агентский цикл с озвучкой каждого текстового ответа через `wirepod-tts` |

Контракт HTTP-addon:

- `GET /tools` → `{"tools": [{"type": "function", "function": {"name": "...", "description": "...", "parameters": {...}}}]}`
- `POST /tools/call` ← `{"name": "<оригинальное имя>", "arguments": {...}}` → `{"content": <что угодно>}`

Инструменты получают префикс от имени плагина (например `tools-addon__weather`, для MCP — `mcp-addon__mcp_echo`), чтобы избежать коллизий имён.

## Голосовой режим и vision

- В `/voice_message` каждый непустой текстовый ответ ассистента в рамках агентского цикла (включая ответы перед tool calls и после них) отправляется отдельно в `POST <wirepod-tts>/speak` с `esn`. Так один вопрос может породить несколько озвученных реплик.
- `reasoning_content`/`reasoning` провайдера не озвучиваются; блоки `<think>...</think>` вырезаются из `content` перед озвучкой и сохранением в историю.
- Если инструмент вернул `{"image_base64": "...", "mime_type": "image/jpeg"}` (например `take_photo` из `wirepod-steering-wheel`), агент заменяет tool-сообщение коротким описанием и добавляет следующее user-сообщение с `image_url` data URI — vision-модель видит снимок на следующем раунде.
- Ошибка TTS не прерывает агентский цикл: она попадает в `voice_errors`, а текстовый ответ возвращается.

## Настройки (`options.json`)

- `provider` — id или имя плагина провайдера (`openai`, `deepseek`, `openrouter`, `lmstudio` или `wirepod-...-provider`)
- `model` — имя модели
- `api_key` — ключ провайдера (`secret: true`; для LM Studio опционален)
- `base_url` — переопределение base URL (для LM Studio обязателен)
- `system_prompt` — системная инструкция
- `max_tool_rounds` — максимум запросов к провайдеру в рамках одного сообщения
- `speak_responses` — озвучивать ответы в голосовом режиме (по умолчанию `true`)

## Разработка

```bash
pip install -r requirements.txt
pytest
```
