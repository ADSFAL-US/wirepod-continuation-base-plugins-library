# wirepod-sdk

Python SDK для разработки плагинов wirepod continuation: работа с настройками, вызов методов других плагинов и стандартное FastAPI-приложение плагина.

## Установка

В `Dockerfile` плагина (замените URL на реальный, когда библиотека будет опубликована):

```dockerfile
RUN pip install --no-cache-dir "wirepod-sdk @ git+https://github.com/ADSFAL-US/wirepod-continuation-base-plugins-library.git#subdirectory=wpc-base-plugin/sdk"
```

Локально для разработки:

```bash
pip install -e sdk
```

## Использование

```python
from wirepod_sdk import CoreClient, PluginEnvironment, create_plugin_app

env = PluginEnvironment.from_env()
app = create_plugin_app(env.plugin_name)

@app.get("/greet")
def greet() -> dict[str, str]:
    with CoreClient.from_env() as core:
        options = core.get_options()
    return {"message": options.get("greeting", "Hello")}
```

Плагин запускается на порту `8000` (стандарт для всех плагинов, задаётся ядром через `WIREPOD_PLUGIN_PORT`).

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|------------|--------------|------------|
| `WIREPOD_CORE_URL` | `http://core:8000` | Адрес API ядра во внутренней docker-сети |
| `WIREPOD_PLUGIN_NAME` | — | Имя плагина (совпадает с именем контейнера) |
| `WIREPOD_NETWORK` | `wirepod` | Имя docker-сети |

## API

- `CoreClient.from_env()` / `CoreClient(base_url, plugin_name)` — клиент ядра.
- `get_options()` / `update_options(values)` — чтение и сохранение настроек плагина (валидируются по `options.json`).
- `list_plugins()` — список плагинов и их статусов.
- `call_method(plugin, method_id, payload)` — вызов REST-метода другого плагина через ядро; возвращает `MethodResult(status_code, body)`.
- `create_plugin_app(name)` — FastAPI-приложение с обязательным `GET /health`.
- `PluginEnvironment.from_env()` — переменные окружения плагина.
