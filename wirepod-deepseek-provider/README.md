# wirepod-deepseek-provider

Провайдер DeepSeek для `wirepod-agent-server`. Плагин — прозрачный прокси/трансмутатор OpenAI-совместимых запросов: получает запрос в формате OpenAI и пересылает его в API провайдера по всем правилам провайдера.

Собственных настроек (`options.json`) не имеет: ключ и `base_url` (если применимо) настраиваются в `wirepod-agent-server` и передаются в запросах.

## Методы

| Метод | Путь | Описание |
|-------|------|----------|
| `GET` | `/health` | Проверка работоспособности |
| `GET` | `/info` | Возможности провайдера: `requires_api_key`, `supports_base_url`, `default_base_url`, `base_url_required` |
| `GET` | `/v1/models` | Динамический список моделей: API DeepSeek отдаёт 2 активные модели, провайдер дополняет список легаси-алиасами (`deepseek-v4-flash`, `deepseek-v4-flash-vision-exp`) и выставляет человекочитаемые `name` (4 модели, как в платформе DeepSeek) |
| `POST` | `/v1/chat/completions` | OpenAI-совместимый chat completions (non-streaming) |

## Заголовки запроса

| Заголовок | Назначение |
|-----------|------------|
| `Authorization: Bearer <key>` | API-ключ провайдера (обязателен, если `requires_api_key`) |
| `X-Wirepod-Base-Url` | Переопределение base URL (по умолчанию `https://api.deepseek.com/v1`) |

## Разработка

```bash
pip install -r requirements.txt
pytest
```
