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

    def as_dict(self) -> dict[str, str]:
        payload = {
            "name": self.name,
            "label": self.label,
            "group": self.group,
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

    def as_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "label": self.label,
            "group": self.group,
            "intent": self.intent,
            "param": self.param,
        }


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
        '"COLOR_BLUE|COLOR_GREEN|COLOR_ORANGE|COLOR_PURPLE|COLOR_TEAL|COLOR_YELLOW"}',
    ),
    IntentSpec(
        "intent_imperative_eyecolor_specific_extend",
        "Конкретный цвет глаз",
        "Свет и звук",
        'JSON {"eye_color": "COLOR_..."}',
    ),
    IntentSpec("intent_imperative_volumedown", "Тише", "Свет и звук"),
    IntentSpec("intent_imperative_volumeup", "Громче", "Свет и звук"),
    IntentSpec(
        "intent_imperative_volumelevel_extend",
        "Уровень громкости",
        "Свет и звук",
        'JSON {"volume_level": "VOLUME_1|VOLUME_2|VOLUME_3|VOLUME_4|VOLUME_5"}',
    ),
    IntentSpec("intent_system_noaudio", "Без звука", "Свет и звук"),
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


def _json_param(payload: dict[str, str]) -> str:
    return json.dumps(payload, ensure_ascii=False)


ACTIONS: tuple[ActionSpec, ...] = (
    ActionSpec("come", "Подойти", "Движение", "intent_imperative_come"),
    ActionSpec("forward", "Вперёд", "Движение", "intent_imperative_forward"),
    ActionSpec("backup", "Назад", "Движение", "intent_imperative_backup"),
    ActionSpec("turnleft", "Налево", "Движение", "intent_imperative_turnleft"),
    ActionSpec("turnright", "Направо", "Движение", "intent_imperative_turnright"),
    ActionSpec("turnaround", "Развернуться", "Движение", "intent_imperative_turnaround"),
    ActionSpec("lookatme", "Посмотреть на меня", "Движение", "intent_imperative_lookatme"),
    ActionSpec("lookoverthere", "Посмотреть туда", "Движение", "intent_imperative_lookoverthere"),
    ActionSpec("dance", "Танцевать", "Движение", "intent_imperative_dance"),
    ActionSpec("explore", "Исследовать", "Движение", "intent_explore_start"),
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
    ActionSpec("fetchcube", "Принести куб", "Куб и игры", "intent_imperative_fetchcube"),
    ActionSpec("findcube", "Найти куб", "Куб и игры", "intent_imperative_findcube"),
    ActionSpec("pickupcube", "Поднять куб", "Куб и игры", "intent_play_pickupcube"),
    ActionSpec("rollcube", "Катить куб", "Куб и игры", "intent_play_rollcube"),
    ActionSpec("popawheelie", "Встать на дыбы", "Куб и игры", "intent_play_popawheelie"),
    ActionSpec("fistbump", "Дай пять", "Куб и игры", "intent_play_fistbump"),
    ActionSpec("keepaway", "Догонялки", "Куб и игры", "intent_play_keepaway"),
    ActionSpec("anytrick", "Показать трюк", "Куб и игры", "intent_play_anytrick"),
    ActionSpec("anygame", "Сыграть в игру", "Куб и игры", "intent_play_anygame"),
    ActionSpec("blackjack", "Блэкджек", "Куб и игры", "intent_play_blackjack"),
    ActionSpec(
        "volume_up",
        "Громче",
        "Свет и звук",
        "intent_imperative_volumeup",
    ),
    ActionSpec(
        "volume_down",
        "Тише",
        "Свет и звук",
        "intent_imperative_volumedown",
    ),
    *(
        ActionSpec(
            f"volume_{level}",
            f"Громкость {level}",
            "Свет и звук",
            "intent_imperative_volumelevel_extend",
            _json_param({"volume_level": f"VOLUME_{level}"}),
        )
        for level in range(1, 6)
    ),
    *(
        ActionSpec(
            f"eyecolor_{name}",
            f"Глаза: {label}",
            "Свет и звук",
            "intent_imperative_eyecolor",
            _json_param({"eye_color": f"COLOR_{name.upper()}"}),
        )
        for name, label in (
            ("blue", "синий"),
            ("green", "зелёный"),
            ("orange", "оранжевый"),
            ("purple", "фиолетовый"),
            ("teal", "бирюзовый"),
            ("yellow", "жёлтый"),
        )
    ),
    ActionSpec("sleep", "Спать", "Система", "intent_system_sleep"),
    ActionSpec("charger", "На зарядку", "Система", "intent_system_charger"),
    ActionSpec("noaudio", "Без звука", "Система", "intent_system_noaudio"),
    ActionSpec("time", "Который час", "Система", "intent_clock_time"),
)


def catalog() -> dict[str, Any]:
    return {
        "intents": [spec.as_dict() for spec in INTENTS],
        "actions": [action.as_dict() for action in ACTIONS],
    }


def is_known_intent(intent: str) -> bool:
    return intent in KNOWN_INTENTS
