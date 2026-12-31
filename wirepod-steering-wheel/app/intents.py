from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class IntentSpec:
    name: str
    label: str
    group: str
    params_hint: str = ""
    documented: bool = False

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "label": self.label,
            "group": self.group,
            "supported": is_supported(self.name),
            "transport": plan_transport(self.name),
            "documented": self.documented,
        }
        if self.params_hint:
            payload["params_hint"] = self.params_hint
        return payload


@dataclass(frozen=True)
class ActionSpec:
    id: str
    label: str
    group: str
    intent: str
    param: str = ""
    documented: bool = False
    quick: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "group": self.group,
            "intent": self.intent,
            "param": self.param,
            "documented": self.documented,
            "quick": self.quick,
        }


@dataclass(frozen=True)
class DispatchPlan:
    kind: str
    intent: str = ""
    param: str = ""
    left: float = 0.0
    right: float = 0.0
    duration: float = 0.0
    eye_color: str | None = None
    volume_level: str | None = None
    text: str = ""


class IntentParamError(ValueError):
    pass


INTENTS: tuple[IntentSpec, ...] = (
    # Приветствия и сезонные
    IntentSpec("intent_greeting_hello", "Приветствие", "Приветствие"),
    IntentSpec("intent_greeting_goodbye", "Прощание", "Приветствие"),
    IntentSpec("intent_greeting_goodmorning", "Доброе утро", "Приветствие"),
    IntentSpec("intent_greeting_goodnight", "Спокойной ночи", "Приветствие"),
    IntentSpec("intent_character_age", "Сколько тебе лет", "Приветствие"),
    IntentSpec("intent_seasonal_happyholidays", "С праздниками", "Приветствие"),
    IntentSpec("intent_seasonal_happynewyear", "С Новым годом", "Приветствие"),
    # Эмоции и характер
    IntentSpec("intent_imperative_abuse", "Ругать", "Эмоции"),
    IntentSpec("intent_imperative_affirmative", "Да", "Эмоции"),
    IntentSpec("intent_imperative_apologize", "Извиниться", "Эмоции"),
    IntentSpec("intent_imperative_love", "Любовь", "Эмоции"),
    IntentSpec("intent_imperative_negative", "Нет", "Эмоции"),
    IntentSpec("intent_imperative_praise", "Хвалить", "Эмоции"),
    IntentSpec("intent_imperative_scold", "Журить", "Эмоции"),
    IntentSpec("intent_imperative_quiet", "Тише", "Эмоции"),
    IntentSpec("intent_imperative_shutup", "Замолчать", "Эмоции"),
    IntentSpec("intent_status_feeling", "Как дела", "Эмоции"),
    # Движение
    IntentSpec("intent_imperative_come", "Подойти", "Движение"),
    IntentSpec("intent_imperative_backup", "Назад", "Движение"),
    IntentSpec("intent_imperative_forward", "Вперёд", "Движение"),
    IntentSpec("intent_imperative_turnaround", "Развернуться", "Движение"),
    IntentSpec("intent_imperative_turnleft", "Налево", "Движение"),
    IntentSpec("intent_imperative_turnright", "Направо", "Движение"),
    IntentSpec("intent_imperative_lookatme", "Посмотреть на меня", "Движение"),
    IntentSpec("intent_imperative_lookoverthere", "Посмотреть туда", "Движение"),
    IntentSpec("intent_imperative_dance", "Танцевать", "Движение"),
    IntentSpec("intent_explore_start", "Исследовать", "Движение"),
    # Куб и игры
    IntentSpec("intent_imperative_fetchcube", "Принести куб", "Куб и игры"),
    IntentSpec("intent_imperative_findcube", "Найти куб", "Куб и игры"),
    IntentSpec("intent_play_anygame", "Сыграть в игру", "Куб и игры"),
    IntentSpec("intent_play_anytrick", "Показать трюк", "Куб и игры"),
    IntentSpec("intent_play_blackjack", "Блэкджек", "Куб и игры"),
    IntentSpec("intent_play_fistbump", "Дай пять", "Куб и игры"),
    IntentSpec("intent_play_pickupcube", "Поднять куб", "Куб и игры"),
    IntentSpec("intent_play_popawheelie", "Встать на дыбы", "Куб и игры"),
    IntentSpec("intent_play_rollcube", "Катить куб", "Куб и игры"),
    IntentSpec(
        "intent_play_specific_extend",
        "Конкретная игра",
        "Куб и игры",
        'JSON {"entity_behavior": '
        '"blackjack|fist_bump|roll_cube|pop_a_wheelie|pick_up_cube|keep_away"}',
    ),
    IntentSpec("intent_play_keepaway", "Игра в догонялки", "Куб и игры"),
    IntentSpec("intent_blackjack_hit", "Блэкджек: ещё", "Куб и игры"),
    IntentSpec("intent_blackjack_playagain", "Блэкджек: ещё раз", "Куб и игры"),
    IntentSpec("intent_blackjack_stand", "Блэкджек: хватит", "Куб и игры"),
    # Свет и звук
    IntentSpec(
        "intent_imperative_eyecolor",
        "Цвет глаз",
        "Свет и звук",
        'JSON {"eye_color": '
        '"COLOR_BLUE|COLOR_GREEN|COLOR_LIME|COLOR_ORANGE|COLOR_PURPLE|COLOR_TEAL|'
        'COLOR_YELLOW"}; произвольный цвет — палитрой (hue и saturation 0..1)',
        documented=True,
    ),
    IntentSpec(
        "intent_imperative_eyecolor_specific_extend",
        "Конкретный цвет глаз",
        "Свет и звук",
        'JSON {"eye_color": "COLOR_..."}; произвольный цвет — палитрой '
        "(hue и saturation 0..1)",
        documented=True,
    ),
    IntentSpec("intent_imperative_volumedown", "Тише", "Свет и звук"),
    IntentSpec("intent_imperative_volumeup", "Громче", "Свет и звук"),
    IntentSpec(
        "intent_imperative_volumelevel_extend",
        "Уровень громкости",
        "Свет и звук",
        'JSON {"volume_level": "VOLUME_1|VOLUME_2|VOLUME_3|VOLUME_4|VOLUME_5"}',
        documented=True,
    ),
    IntentSpec("intent_system_noaudio", "Без звука", "Свет и звук", documented=True),
    # Система
    IntentSpec("intent_system_sleep", "Спать", "Система"),
    IntentSpec("intent_system_charger", "На зарядку", "Система"),
    IntentSpec(
        "intent_global_stop_extend",
        "Остановить действие",
        "Система",
        'JSON {"entity_behavior_stoppable": "message|photo|timer"}',
    ),
    IntentSpec(
        "intent_global_delete_extend",
        "Удалить данные",
        "Система",
        'JSON {"entity_behavior_deletable": "message|photo|timer"}',
    ),
    # Время, фото, погода
    IntentSpec("intent_clock_time", "Который час", "Время и погода"),
    IntentSpec("intent_clock_checktimer", "Проверить таймер", "Время и погода"),
    IntentSpec(
        "intent_clock_settimer_extend",
        "Поставить таймер",
        "Время и погода",
        'JSON {"timer_duration": <секунды>}',
    ),
    IntentSpec(
        "intent_photo_take_extend",
        "Сделать фото",
        "Время и погода",
        'JSON {"entity_photo_selfie": ""|"photo_selfie"}',
    ),
    IntentSpec(
        "intent_weather_extend",
        "Погода",
        "Время и погода",
        "JSON condition, is_forecast, local_datetime, speakable_location_string, "
        "temperature, temperature_unit",
    ),
    # Знания и общение
    IntentSpec("intent_knowledge_promptquestion", "Задать вопрос", "Знания и общение"),
    IntentSpec(
        "intent_knowledge_response_extend",
        "Ответить на вопрос",
        "Знания и общение",
        'JSON {"answer": "...", "answer_type": "InformationCommand", "query_text": "..."}',
    ),
    IntentSpec("intent_knowledge_no_response", "Нет ответа", "Знания и общение"),
    IntentSpec("intent_names_ask", "Спросить имя", "Знания и общение"),
    IntentSpec(
        "intent_names_username_extend",
        "Задать имя пользователя",
        "Знания и общение",
        'JSON {"username": "..."}',
    ),
    IntentSpec(
        "intent_message_playmessage_extend",
        "Воспроизвести сообщение",
        "Знания и общение",
        'JSON {"given_name": "..."}',
    ),
    IntentSpec("intent_message_recordmessage_extend", "Записать сообщение", "Знания и общение"),
    # Amazon
    IntentSpec("intent_amazon_signin", "Войти в Amazon", "Amazon"),
    IntentSpec("intent_amazon_signout", "Выйти из Amazon", "Amazon"),
)

KNOWN_INTENTS: frozenset[str] = frozenset(spec.name for spec in INTENTS)

# Intents that Vector's AppIntent RPC recognizes in the "App Intent" column of
# the firmware user_intent_map.json. Cloud-only names are discarded by Vector.
APP_INTENT_MAP: dict[str, str] = {
    "intent_imperative_quiet": "intent_imperative_quiet",
    "intent_imperative_shutup": "intent_imperative_shutup",
    "intent_imperative_come": "intent_imperative_come",
    "intent_imperative_dance": "intent_imperative_dance",
    "intent_imperative_lookatme": "intent_imperative_lookatme",
    "intent_imperative_lookoverthere": "intent_imperative_lookoverthere",
    "intent_imperative_fetchcube": "intent_imperative_fetchcube",
    "intent_imperative_findcube": "intent_imperative_findcube",
    "intent_names_ask": "intent_names_ask",
    "intent_explore_start": "explore_start",
    "intent_knowledge_promptquestion": "knowledge_question",
    "intent_knowledge_response_extend": "knowledge_response",
    "intent_knowledge_no_response": "knowledge_unknown",
    "intent_names_username_extend": "intent_meet_victor",
    "intent_message_playmessage_extend": "intent_message_playmessage",
    "intent_message_recordmessage_extend": "intent_message_recordmessage",
    "intent_play_specific_extend": "intent_play_specific",
    "intent_clock_settimer_extend": "intent_clock_settimer",
    "intent_system_charger": "intent_system_charger",
    "intent_system_sleep": "intent_system_sleep",
}

PLAY_SPECIFIC_VALUES: dict[str, str] = {
    "intent_play_blackjack": "blackjack",
    "intent_play_fistbump": "fist_bump",
    "intent_play_pickupcube": "pick_up_cube",
    "intent_play_popawheelie": "pop_a_wheelie",
    "intent_play_rollcube": "roll_cube",
    "intent_play_keepaway": "keep_away",
}

MOVE_MAP: dict[str, tuple[float, float, float]] = {
    "intent_imperative_forward": (120.0, 120.0, 0.8),
    "intent_imperative_backup": (-120.0, -120.0, 0.8),
    "intent_imperative_turnleft": (-150.0, 150.0, 0.65),
    "intent_imperative_turnright": (150.0, -150.0, 0.65),
    "intent_imperative_turnaround": (150.0, -150.0, 1.3),
}

SPEECH_MAP: dict[str, str] = {
    "intent_greeting_hello": "Hello!",
    "intent_greeting_goodbye": "Goodbye!",
    "intent_greeting_goodmorning": "Good morning!",
    "intent_greeting_goodnight": "Good night!",
    "intent_character_age": "I was activated in 2018.",
    "intent_seasonal_happyholidays": "Happy holidays!",
    "intent_seasonal_happynewyear": "Happy New Year!",
    "intent_imperative_abuse": "That hurts my feelings.",
    "intent_imperative_affirmative": "Yes.",
    "intent_imperative_apologize": "I am sorry.",
    "intent_imperative_love": "I love you too!",
    "intent_imperative_negative": "No.",
    "intent_imperative_praise": "Good robot!",
    "intent_imperative_scold": "Bad robot!",
    "intent_status_feeling": "I feel great!",
}

EYE_COLOR_INTENTS = frozenset(
    {
        "intent_imperative_eyecolor",
        "intent_imperative_eyecolor_specific_extend",
    }
)
VOLUME_LEVEL_VALUES = frozenset(
    {"VOLUME_1", "VOLUME_2", "VOLUME_3", "VOLUME_4", "VOLUME_5"}
)


def _json_param(payload: dict[str, str]) -> str:
    return json.dumps(payload, ensure_ascii=False)


ACTIONS: tuple[ActionSpec, ...] = (
    # Движение (SDK gRPC)
    ActionSpec("come", "Подойти", "Движение", "intent_imperative_come"),
    ActionSpec("forward", "Вперёд", "Движение", "intent_imperative_forward"),
    ActionSpec("backup", "Назад", "Движение", "intent_imperative_backup"),
    ActionSpec("turnleft", "Налево", "Движение", "intent_imperative_turnleft"),
    ActionSpec("turnright", "Направо", "Движение", "intent_imperative_turnright"),
    ActionSpec("turnaround", "Развернуться", "Движение", "intent_imperative_turnaround"),
    ActionSpec("lookatme", "Посмотреть на меня", "Движение", "intent_imperative_lookatme"),
    ActionSpec("lookoverthere", "Посмотреть туда", "Движение", "intent_imperative_lookoverthere"),
    ActionSpec("dance", "Танцевать", "Движение", "intent_imperative_dance"),
    ActionSpec("explore", "Исследовать", "Движение", "intent_explore_start", quick=True),
    # Общение (SayText)
    ActionSpec("hello", "Привет", "Общение", "intent_greeting_hello"),
    ActionSpec("goodbye", "Пока", "Общение", "intent_greeting_goodbye"),
    ActionSpec("goodmorning", "Доброе утро", "Общение", "intent_greeting_goodmorning"),
    ActionSpec("goodnight", "Спокойной ночи", "Общение", "intent_greeting_goodnight"),
    ActionSpec("praise", "Хвалить", "Эмоции", "intent_imperative_praise"),
    ActionSpec("scold", "Журить", "Эмоции", "intent_imperative_scold"),
    ActionSpec("love", "Любовь", "Эмоции", "intent_imperative_love"),
    ActionSpec("apologize", "Извиниться", "Эмоции", "intent_imperative_apologize"),
    ActionSpec("quiet", "Тише", "Эмоции", "intent_imperative_quiet"),
    ActionSpec("shutup", "Замолчать", "Эмоции", "intent_imperative_shutup"),
    ActionSpec("feeling", "Как дела", "Эмоции", "intent_status_feeling"),
    # Куб и игры (AppIntent)
    ActionSpec("fetchcube", "Принести куб", "Куб и игры", "intent_imperative_fetchcube"),
    ActionSpec("findcube", "Найти куб", "Куб и игры", "intent_imperative_findcube"),
    ActionSpec("blackjack", "Блэкджек", "Куб и игры", "intent_play_blackjack"),
    ActionSpec("fistbump", "Дай пять", "Куб и игры", "intent_play_fistbump"),
    ActionSpec("pickupcube", "Поднять куб", "Куб и игры", "intent_play_pickupcube"),
    ActionSpec("popawheelie", "Встать на дыбы", "Куб и игры", "intent_play_popawheelie"),
    ActionSpec("rollcube", "Катить куб", "Куб и игры", "intent_play_rollcube"),
    ActionSpec("keepaway", "Догонялки", "Куб и игры", "intent_play_keepaway"),
    # Свет и звук (UpdateSettings)
    ActionSpec("volume_1", "Громкость 1", "Свет и звук", "intent_imperative_volumelevel_extend",
               _json_param({"volume_level": "VOLUME_1"}), documented=True),
    ActionSpec("volume_2", "Громкость 2", "Свет и звук", "intent_imperative_volumelevel_extend",
               _json_param({"volume_level": "VOLUME_2"}), documented=True),
    ActionSpec("volume_3", "Громкость 3", "Свет и звук", "intent_imperative_volumelevel_extend",
               _json_param({"volume_level": "VOLUME_3"}), documented=True),
    ActionSpec("volume_4", "Громкость 4", "Свет и звук", "intent_imperative_volumelevel_extend",
               _json_param({"volume_level": "VOLUME_4"}), documented=True),
    ActionSpec("volume_5", "Громкость 5", "Свет и звук", "intent_imperative_volumelevel_extend",
               _json_param({"volume_level": "VOLUME_5"}), documented=True),
    ActionSpec("noaudio", "Без звука", "Свет и звук", "intent_system_noaudio", documented=True),
    ActionSpec("eyecolor_blue", "Глаза: синий", "Свет и звук", "intent_imperative_eyecolor",
               _json_param({"eye_color": "COLOR_BLUE"}), documented=True),
    ActionSpec("eyecolor_green", "Глаза: зелёный", "Свет и звук", "intent_imperative_eyecolor",
               _json_param({"eye_color": "COLOR_GREEN"}), documented=True),
    ActionSpec("eyecolor_lime", "Глаза: лайм", "Свет и звук", "intent_imperative_eyecolor",
               _json_param({"eye_color": "COLOR_LIME"}), documented=True),
    ActionSpec("eyecolor_orange", "Глаза: оранжевый", "Свет и звук", "intent_imperative_eyecolor",
               _json_param({"eye_color": "COLOR_ORANGE"}), documented=True),
    ActionSpec("eyecolor_purple", "Глаза: фиолетовый", "Свет и звук", "intent_imperative_eyecolor",
               _json_param({"eye_color": "COLOR_PURPLE"}), documented=True),
    ActionSpec("eyecolor_teal", "Глаза: бирюзовый", "Свет и звук", "intent_imperative_eyecolor",
               _json_param({"eye_color": "COLOR_TEAL"}), documented=True),
    ActionSpec("eyecolor_yellow", "Глаза: жёлтый", "Свет и звук", "intent_imperative_eyecolor",
               _json_param({"eye_color": "COLOR_YELLOW"}), documented=True),
    # Система (AppIntent)
    ActionSpec("sleep", "Спать", "Система", "intent_system_sleep", quick=True),
    ActionSpec("charger", "На зарядку", "Система", "intent_system_charger", quick=True),
)


def _parse_json_param(param: str) -> dict[str, Any]:
    if not param.strip():
        raise IntentParamError("intent requires a JSON param")
    try:
        payload = json.loads(param)
    except json.JSONDecodeError as exc:
        raise IntentParamError(f"param must be valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise IntentParamError("param must be a JSON object")
    return payload


def _eye_color_plan(param: str) -> DispatchPlan:
    payload = _parse_json_param(param)
    color = payload.get("eye_color")
    if not isinstance(color, str) or not color.strip():
        raise IntentParamError("eye_color is required")
    color_clean = color.strip().upper()
    if color_clean not in {
        "COLOR_BLUE",
        "COLOR_GREEN",
        "COLOR_ORANGE",
        "COLOR_PURPLE",
        "COLOR_TEAL",
        "COLOR_YELLOW",
    }:
        raise IntentParamError(f"unknown eye_color '{color}'")
    return DispatchPlan(kind="settings", eye_color=color_clean)


def _volume_level_plan(param: str) -> DispatchPlan:
    payload = _parse_json_param(param)
    level = payload.get("volume_level")
    if not isinstance(level, str) or not level.strip():
        raise IntentParamError("volume_level is required")
    level_clean = level.strip().upper()
    if level_clean not in VOLUME_LEVEL_VALUES:
        raise IntentParamError(f"unknown volume_level '{level}'")
    return DispatchPlan(kind="settings", volume_level=level_clean)


def _play_specific_param(value: str) -> DispatchPlan:
    if value not in {
        "blackjack",
        "fist_bump",
        "roll_cube",
        "pop_a_wheelie",
        "pick_up_cube",
        "keep_away",
    }:
        raise IntentParamError(f"unknown entity_behavior '{value}'")
    return DispatchPlan(
        kind="app_intent",
        intent="intent_play_specific",
        param=_json_param({"entity_behavior": value}),
    )


def plan_intent(intent: str, param: str = "") -> DispatchPlan | None:
    if intent in MOVE_MAP:
        left, right, duration = MOVE_MAP[intent]
        return DispatchPlan(
            kind="move",
            left=left,
            right=right,
            duration=duration,
        )
    if intent in SPEECH_MAP:
        return DispatchPlan(kind="say", text=SPEECH_MAP[intent])
    if intent == "intent_system_noaudio":
        return DispatchPlan(kind="settings", volume_level="VOLUME_MUTE")
    if intent in EYE_COLOR_INTENTS:
        return _eye_color_plan(param)
    if intent == "intent_imperative_volumelevel_extend":
        return _volume_level_plan(param)
    if intent in PLAY_SPECIFIC_VALUES:
        return _play_specific_param(PLAY_SPECIFIC_VALUES[intent])
    if intent == "intent_play_specific_extend":
        payload = _parse_json_param(param)
        value = payload.get("entity_behavior")
        if not isinstance(value, str) or not value.strip():
            raise IntentParamError("entity_behavior is required")
        return _play_specific_param(value.strip())
    if intent == "intent_clock_settimer_extend":
        payload = _parse_json_param(param)
        duration = payload.get("timer_duration")
        if isinstance(duration, bool) or not isinstance(duration, int):
            raise IntentParamError("timer_duration must be an integer number of seconds")
        if duration < 1 or duration > 3600:
            raise IntentParamError("timer_duration must be within 1..3600 seconds")
        return DispatchPlan(
            kind="app_intent",
            intent="intent_clock_settimer",
            param="x" * duration,
        )
    if intent == "intent_names_username_extend":
        payload = _parse_json_param(param)
        username = payload.get("username")
        if not isinstance(username, str) or not username.strip():
            raise IntentParamError("username is required")
        return DispatchPlan(
            kind="app_intent",
            intent="intent_meet_victor",
            param=username.strip(),
        )
    app_intent = APP_INTENT_MAP.get(intent)
    if app_intent is not None:
        return DispatchPlan(kind="app_intent", intent=app_intent, param=param)
    return None


def plan_transport(intent: str) -> str:
    if intent in MOVE_MAP:
        return "move"
    if intent in SPEECH_MAP:
        return "say"
    if intent == "intent_system_noaudio" or intent in EYE_COLOR_INTENTS:
        return "settings"
    if intent == "intent_imperative_volumelevel_extend":
        return "settings"
    if (
        intent in APP_INTENT_MAP
        or intent in PLAY_SPECIFIC_VALUES
        or intent == "intent_play_specific_extend"
    ):
        return "app_intent"
    return "unavailable"


def is_supported(intent: str) -> bool:
    return plan_transport(intent) != "unavailable"


def catalog() -> dict[str, Any]:
    return {
        "intents": [spec.as_dict() for spec in INTENTS],
        "actions": [action.as_dict() for action in ACTIONS],
    }


def is_known_intent(intent: str) -> bool:
    return intent in KNOWN_INTENTS
