# wirepod-tts

Синтез речи Piper с пост-обработкой под голос Vector и озвучка через `wirepod-steering-wheel` → `wirepod-grpc-adapter` (`ExternalAudioStreamPlayback`).

## Как работает

1. Голоса Piper не скачиваются при установке. Каталог отдаётся в настройки, загрузка `.onnx` и `.onnx.json` начинается только после `POST /models/confirm` (кнопка «Скачать выбранную модель» в WUI). Файлы кешируются в `/cache/voices/<voice>` (Docker volume) и переживают пересоздание контейнера.
2. `POST /synthesize` синтезирует текст выбранным голосом Piper и прогоняет через ffmpeg:
   - сдвиг питча вместе с формантами (`asetrate` + `aresample` + `atempo`) — классический приём «под Вектора»;
   - дополнительный темп;
   - при `robot_fx=true`: полосовой фильтр (highpass/lowpass), лёгкий эквалайзер, биткраш/сатурация `acrusher`, компрессия;
   - выравнивание громкости `loudnorm` и ресемпл в 16 кГц mono 16-bit PCM.
3. `POST /speak` делает то же самое и отправляет PCM в `wirepod-steering-wheel /speak`, который через gRPC-адаптер проигрывает его на роботе. Текущая громкость робота запрашивается у `wirepod-steering-wheel /volume` (0–5) и переводится в шкалу TTS 0–100 умножением на 20. Агент вызывает `/speak` для каждого текстового ответа в агентском цикле.
4. Дефолты (`pitch=1.16`, `tempo=1.0`, `robot_fx=true`) — стартовая точка; голос и эффекты настраиваются в `options.json` без пересборки.

## Методы

| Метод | Путь | Описание |
|-------|------|----------|
| `GET` | `/health` | Проверка работоспособности |
| `POST` | `/options/voices` | Каталог голосов Piper с `meta.downloaded` |
| `POST` | `/options/robots` | Список роботов из ядра |
| `POST` | `/models/confirm` | Подтвердить загрузку выбранного голоса |
| `GET` | `/models/status` | Статусы загрузки |
| `POST` | `/synthesize` | Текст → PCM16 16кГц (или WAV) base64 с post-FX |
| `POST` | `/speak` | Текст → синтез + post-FX → озвучка через steering-wheel |

## Настройки

- `voice` — голос Piper (ru/en/de/fr/es/it/uk);
- `pitch`, `tempo`, `speed` — высота тона, темп после сдвига, скорость синтеза Piper;
- `robot_fx` — цифровая окраска под робота;
- `robot` — робот по умолчанию, если ESN не передан.
