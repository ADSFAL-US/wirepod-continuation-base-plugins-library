# wpc-base-plugin

Базовый плагин-библиотека wirepod continuation: задаёт контракт плагинов и даёт разработчикам SDK, шаблон и инструменты для создания и проверки плагинов.

Встроенные базовые плагины лежат в корне репозитория библиотеки рядом с этой директорией (`../wirepod-wui`, ...).

## Состав

| Путь | Назначение |
|------|------------|
| [sdk/](sdk/) | Python SDK `wirepod-sdk`: клиент ядра (`CoreClient`), окружение плагина, фабрика FastAPI-приложения |
| [tools/plugin_contract.py](tools/plugin_contract.py) | Валидатор плагина по контракту (stdlib, без зависимостей) |
| [tools/new_plugin.py](tools/new_plugin.py) | Генерация нового плагина из шаблона |
| [template/plugin-template/](template/plugin-template/) | Эталонный минимальный плагин (FastAPI + Dockerfile + манифесты + тесты) |

## Контракт плагина

Плагин — директория, имя которой совпадает с именем docker-контейнера (`^[a-z0-9][a-z0-9_-]*$`).

| Файл | Обязателен | Назначение |
|------|------------|------------|
| `Dockerfile` | да | Сборка образа. Контейнер слушает внутренний HTTP-порт `8000` |
| `methods.json` | да | Объявленные REST-методы, проброс портов на хост, флаг `pinned` |
| `options.json` | нет | Схема настроек для автогенерации формы в WUI |
| `dependencies.json` | нет | JSON-массив имён обязательных плагинов |
| `recommends.json` | нет | JSON-массив имён рекомендованных плагинов |
| `resources.json` | нет | Оценки потребления памяти, диска, сети и слоёв образа (см. ниже) |

Формат `methods.json`:

```json
{
  "methods": [
    {"id": "health", "http_method": "GET", "path": "/health", "description": "Проверка"}
  ],
  "ports": [{"container": 443, "host": 443}],
  "pinned": false
}
```

- `http_method`: `GET`, `POST`, `PUT`, `DELETE`, `PATCH`.
- `path` начинается с `/`; `id` — `^[a-zA-Z][a-zA-Z0-9_-]*$`, уникален.
- `ports` — проброс «хост → контейнер», выполняет ядро при запуске.
- `pinned: true` запрещает остановку плагина из ядра (пересборка/перезапуск разрешены). Используется для `wirepod-wui`.

Формат `options.json`:

```json
{
  "options": [
    {"key": "theme", "label": "Тема", "type": "select", "choices": ["dark", "light"], "default": "dark"},
    {"key": "api_key", "label": "API ключ", "type": "string", "secret": true, "default": ""}
  ]
}
```

Типы: `string`, `number`, `boolean`, `select`. `select` требует либо статический `choices`, либо `choices_source`; `default` должен соответствовать типу. `secret: true` скрывает ввод в UI.

Динамические опции (движок ядра умеет исполнять запросы за содержимым настроек):

```json
{
  "key": "model",
  "label": "Модель",
  "type": "select",
  "searchable": true,
  "default": "",
  "choices_source": {"method": "option_models"},
  "visible_if": {"option": "provider", "meta": "requires_api_key", "equals": true}
}
```

- `choices_source.method` — id метода из `methods.json` этого же плагина; ядро вызывает его с текущими значениями формы и ждёт `{"options": [{"value", "label", "meta"}]}`.
- `searchable: true` — dropdown с поиском в WUI.
- `visible_if` — условие видимости по `meta` выбранного значения другой опции (`meta` можно опустить — тогда сравнивается само значение).

Формат `resources.json` (необязательный, значения в мегабайтах):

```json
{
  "runtime": {"memory_mb": 128, "disk_mb": 256, "network_mb": 16},
  "build": {"memory_mb": 512, "disk_mb": 1024, "network_mb": 64, "layers": 6}
}
```

- `runtime` — оценка потребления запущенного контейнера (без скачиваемых моделей и кешей).
- `build` — оценка пикового потребления памяти при сборке образа, объёма скачивания из сети и количества слоёв. Ядро использует эти оценки, чтобы параллелить сборки в пределах свободной памяти машины (с резервом 500 МБ) и показывать прогресс пересборки в WUI.
- Все поля необязательны, значения — неотрицательные числа; `layers` — целое число.

Правила среды:

- контейнер общается с ядром и другими плагинами по docker-сети `wirepod` по имени контейнера;
- переменные окружения: `WIREPOD_CORE_URL` (по умолчанию `http://core:8000`), `WIREPOD_PLUGIN_NAME`, `WIREPOD_NETWORK`;
- плагин обязан отвечать на `GET /health` статусом 200;
- каждый метод из `methods.json` должен быть реализован по пути и HTTP-методу;
- наружу порты пробрасываются только через `methods.json.ports`; TLS-терминация — задача публичнующего плагина (эталон — `wirepod-wui`).

## Создание плагина

```bash
python tools/new_plugin.py wirepod-my-plugin --target ../wire-pod-continuation/plugins
```

Скрипт копирует `template/plugin-template`, подставляет имя и описание, проверяет контракт.

## Проверка контракта

```bash
python tools/plugin_contract.py ../wirepod-wui
```

Возвращает код 1 и список ошибок, если плагин не соответствует контракту. Пригодно для CI и pre-commit.

## SDK

```bash
pip install -e sdk   # локально
```

```python
from wirepod_sdk import CoreClient, PluginEnvironment, create_plugin_app

env = PluginEnvironment.from_env()
app = create_plugin_app(env.plugin_name)

@app.get("/greet")
def greet() -> dict[str, str]:
    with CoreClient.from_env() as core:
        return {"message": core.get_options().get("greeting", "Hello")}
```

Подробнее: [sdk/README.md](sdk/README.md).

## Стандарты разработки

- Python 3.12-alpine, FastAPI + uvicorn, лёгкие образы (nginx-alpine для статики/прокси).
- TDD: сначала тесты, затем реализация; `pytest` в каждом плагине.
- LDD: `ruff check` без ошибок (`ruff.toml` в корне библиотеки).
- Плагины не публикуют наружу ничего, кроме объявленного в `methods.json.ports`.
- Ссылки-заглушки на репозитории помечаются TODO и заменяются на реальные при публикации.

## Встроенные плагины

Расположены в корне репозитория библиотеки (по одной директории на плагин):

| Плагин | Описание |
|--------|----------|
| [`../wirepod-wui`](../wirepod-wui) | Веб-интерфейс управления (Svelte 5 + Vite, nginx TLS reverse proxy, самоподписанный сертификат при сборке, `pinned`) |
| [`../wirepod-agent-server`](../wirepod-agent-server) | Агентная среда: провайдеры, tool calls, MCP; рекомендует `wirepod-steering-wheel` |
| [`../wirepod-steering-wheel`](../wirepod-steering-wheel) | Управление роботами Vector: каталог интентов, отправка через `wirepod-grpc-adapter`, инструменты для агента |
| [`../wirepod-grpc-adapter`](../wirepod-grpc-adapter) | gRPC-адаптер `AppIntent` к роботу Vector |

## Тесты библиотеки

```bash
pytest                 # инструменты и SDK
cd template/plugin-template && pytest   # эталонный плагин
ruff check .
```
