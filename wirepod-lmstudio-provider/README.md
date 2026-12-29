# wirepod-lmstudio-provider

Провайдер LM Studio для `wirepod-agent-server`. Плагин — прозрачный прокси/трансмутатор OpenAI-совместимых запросов: получает запрос в формате OpenAI и пересылает его в API провайдера по всем правилам провайдера.

Собственных настроек (`options.json`) не имеет: ключ и `base_url` (если применимо) настраиваются в `wirepod-agent-server` и передаются в запросах.

## Методы

| Метод | Путь | Описание |
|-------|------|----------|
| `GET` | `/health` | Проверка работоспособности |
| `GET` | `/info` | Возможности провайдера: `requires_api_key`, `supports_base_url`, `default_base_url`, `base_url_required` |
| `GET` | `/v1/models` | Динамический список моделей (проксирует `/models` провайдера) |
| `POST` | `/v1/chat/completions` | OpenAI-совместимый chat completions (non-streaming) |

## Заголовки запроса

| Заголовок | Назначение |
|-----------|------------|
| `Authorization: Bearer <key>` | API-ключ LM Studio (опционально: если задан в agent-server — передаётся) |
| `X-Wirepod-Base-Url` | Адрес LM Studio, например `http://<host>:1234/v1` (обязателен) |

## Разработка

```bash
pip install -r requirements.txt
pytest
```
