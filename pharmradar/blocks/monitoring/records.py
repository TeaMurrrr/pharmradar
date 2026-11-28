"""Общий формат записи для сетевых загрузчиков и ручного импорта."""

import hashlib
import json
import re
import unicodedata
from datetime import date
from urllib.parse import urlsplit

COUNTRIES = {"US": "США", "JP": "Япония", "CN": "Китай", "RU": "Россия"}
KINDS = {
    "trial": "клиническое исследование КИ",
    "registration": "регистрация регистрация препарата",
}
MAX_CARD_NAME = 1024


def normalize(text):
    """Привести слова индекса и запроса к одному написанию."""
    # Исходная форма названия сохраняется в метаданных для карточки.
    return unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")


def day(value):
    """Разобрать календарную дату оператора или дату ISO из реестра.

    Проверку високосного года и числа дней в месяце выполняет date.
    Ключи срезов, запросы к API и индекс SQLite используют ISO.
    """
    if isinstance(value, str):
        text = value.strip()
        try:
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
                return date.fromisoformat(text)
            match = re.fullmatch(
                r"([0-9]{1,2})([./])([0-9]{1,2})\2([0-9]{4})", text
            )
            if match:
                return date(int(match[4]), int(match[3]), int(match[1]))
        except ValueError:
            pass
    raise ValueError("Введите существующую дату в формате ДД/ММ/ГГГГ")


def required(obj, key):
    """Прочитать непустое текстовое поле обязательной части контракта."""
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Не заполнено поле {key}")
    return value.strip()


def stream_keys(stream):
    """Проверить принадлежность к одному из потоков мониторинга."""
    country, kind = stream.get("country"), stream.get("kind")
    if country not in COUNTRIES or kind not in KINDS:
        raise ValueError("Неизвестная страна или тип записи")
    return country, kind


def record_data(raw):
    """Собрать воспроизводимую версию записи из полей адаптера.

    По этому словарю вычисляется отпечаток версии. Неизвестная дата
    остаётся пустой. Ссылки и исходные наименования доступны читателю
    независимо от того, получены они из API или импортированы вручную.
    """
    if not isinstance(raw, dict):
        raise ValueError("Запись должна быть объектом")
    # Белый список действует и при импорте старого подробного пакета.
    # Свободный текст отчёта не переносится ни в версии, ни в FTS.
    data = {
        k: required(raw, k)
        for k in ("key", "source", "molecule", "type_label")
    }
    if "event_ref" in raw:
        ref = raw["event_ref"]
        if not isinstance(ref, dict):
            raise ValueError(
                "event_ref должен указывать источник и ключ события"
            )
        data["event_ref"] = {
            k: clean_name(ref.get(k)) for k in ("source", "key")
        }
    for k in ("published", "event_date"):
        value = raw.get(k)
        data[k] = day(value).isoformat() if value is not None else None
    for k in ("subtitle", "study_id"):
        value = raw.get(k)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Поле {k} должно содержать текст")
        data[k] = (value or "").strip()
    data["study_id"] = data["study_id"].upper() or None
    aliases = raw.get("aliases", [])
    if not isinstance(aliases, list) or not all(
        isinstance(x, str) for x in aliases
    ):
        raise ValueError("aliases должен содержать список названий")
    data["aliases"] = aliases
    if "entities" in raw:
        entities = raw["entities"]
        if not isinstance(entities, list):
            raise ValueError("entities должен содержать список объектов")
        data["entities"] = []
        for item in entities:
            if not isinstance(item, dict):
                raise ValueError("В entities ожидается объект")
            kind, role = item.get("kind"), item.get("role")
            if (kind, role) not in (
                ("drug", "listed"),
                ("drug", "intervention"),
                ("disease", "condition"),
            ):
                raise ValueError("Неизвестный тип или роль объекта")
            name = clean_name(item.get("name"))
            names = item.get("aliases", [])
            if not isinstance(names, list):
                raise ValueError("У объекта нужен список алиасов")
            data["entities"].append(
                dict(
                    kind=kind,
                    role=role,
                    name=name,
                    aliases=[clean_name(alias) for alias in names],
                )
            )
    links = raw.get("links")
    if not isinstance(links, list) or not links:
        raise ValueError("У записи должен быть источник")
    data["links"] = []
    for link in links:
        if not isinstance(link, dict):
            raise ValueError("Неверный формат ссылки")
        url = required(link, "url")
        parts = urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            raise ValueError("Укажите HTTP(S) ссылку на источник")
        data["links"].append({"title": required(link, "title"), "url": url})
    return data


def clean_name(value):
    """Сохранить полное название, включая многокомпонентный состав."""
    if isinstance(value, str):
        name = " ".join(value.split())
        if 0 < len(name) <= MAX_CARD_NAME and any(c.isalnum() for c in name):
            return name
    raise ValueError(f"Ожидается название длиной до {MAX_CARD_NAME} символов")


def encode_metadata(data):
    """Стабильный ключ версии меняется только при изменении поисковых полей."""
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return encoded, hashlib.sha256(encoded.encode()).hexdigest()


def index_terms(data, country, kind):
    """В FTS доступны только идентификационные поля, показания и синонимы."""
    words = [
        data["molecule"],
        data["subtitle"],
        data["study_id"] or "",
        data["source"],
        data["key"],
        data["type_label"],
        COUNTRIES[country],
        KINDS[kind],
        *data["aliases"],
    ]
    for entity in data.get("entities", []):
        words.extend((entity["name"], *entity["aliases"]))
    return normalize(" ".join(words))
