"""Локальные эквивалентные написания названий и исследовательских кодов."""

import re

from pharmradar.blocks.monitoring.records import normalize

DASHES = str.maketrans({c: "-" for c in "‐‑‒–—−"})
CODE = re.compile(r"([a-zа-яё]{1,12})[ -]?(\d{1,10})", re.I)
SEARCH_TERMS = (
    ("disease", ("рак", "cancer")),
    (
        "disease",
        (
            "рак предстательной железы",
            "рак простаты",
            "рпж",
            "prostate cancer",
            "前立腺癌",
            "前立腺がん",
            "前列腺癌",
        ),
    ),
    # Разработчик подтверждает три названия одной молекулы.
    # https://www.arvinas.com/our-science/partnerships/
    (
        "drug",
        (
            "arv-766",
            "arv766",
            "arv 766",
            "jsb462",
            "jsb-462",
            "jsb 462",
            "luxdegalutamide",
        ),
    ),
)


def query_equivalents(query, *, kind=None):
    """Расширить известный запрос, сохраняя исходные связи карточек."""
    term = normalize(" ".join(query.split()).translate(DASHES))
    for category, terms in SEARCH_TERMS:
        if (kind is None or category == kind) and term in terms:
            return terms
    return ()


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
