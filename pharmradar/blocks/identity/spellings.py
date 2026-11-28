"""Локальные эквивалентные написания названий и исследовательских кодов."""

import re

from pharmradar.blocks.monitoring.records import normalize

DASHES = str.maketrans({c: "-" for c in "‐‑‒–—−"})
CODE = re.compile(r"([a-zа-яё]{1,12})[ -]?(\d{1,10})", re.I)
QUERY_TRANSLATIONS = {"рак": "cancer", "cancer": "рак"}


def query_translation(term):
    """Вернуть перевод общего поискового термина для обоих языков."""
    # Общий термин расширяет поиск, а карточки диагнозов сохраняют
    # собственные названия и проверенные алиасы.
    return QUERY_TRANSLATIONS.get(term)


def spellings(name):
    """Вернуть написания кода без изменения букв, цифр и их порядка."""
    text = " ".join(name.split()).translate(DASHES)
    variants = [name, text]
    code = CODE.fullmatch(text)
    if code:
        variants.extend(sep.join(code.groups()) for sep in ("-", "", " "))
    return list(dict.fromkeys(variants))


def local_proposals(card):
    """Предложить варианты исходных названий, исключив сохранённые."""
    names = [card["name"], *card["aliases"]]
    known = {normalize(n) for n in names}
    result = []
    for name in names:
        for variant in spellings(name):
            key = normalize(variant)
            if key not in known:
                result.append(variant)
                known.add(key)
    return result
