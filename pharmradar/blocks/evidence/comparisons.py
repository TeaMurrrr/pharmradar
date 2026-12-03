"""Сопоставление опубликованных групп внутри одного измерения реестра."""

import re

from .observations import selected_observations


def comparison_key(row):
    """Ограничить соседство одной категорией анализа и версией протокола."""
    path = row.get("path", "")
    match = re.fullmatch(
        r"(resultsSection\.outcomeMeasuresModule\.outcomeMeasures\[\d+\]"
        r"\.classes\[\d+\]\.categories\[\d+\])\.measurements\[\d+\]",
        path,
    )
    if not match or not row.get("study_id") or not row.get("group_id"):
        return None
    # Одинаковые названия исходов не гарантируют одинаковый анализ.
    # Проверяем координату категории и опубликованный контекст целиком.
    return (
        row["study_id"],
        row.get("version_date"),
        match[1],
        row.get("outcome"),
        row.get("time_frame"),
        row.get("population"),
        row.get("class"),
        row.get("category"),
        row.get("unit"),
        row.get("parameter_type"),
        row.get("dispersion_type"),
    )


def within_study_comparisons(rows, card):
    """Показать соседние группы без вычисления эффекта и вывода о пользе.

    Собственные знаменатели групп сохраняются. Неизвестная связь группы
    с контролем не мешает прочитать таблицу, но не превращается в контроль.
    """
    buckets = {}
    ambiguous = set()
    for row in rows:
        key = comparison_key(row)
        if key is None:
            continue
        groups = buckets.setdefault(key, {})
        previous = groups.get(row["group_id"])
        if previous is not None and previous != row:
            ambiguous.add(key)
        groups[row["group_id"]] = row
    result = []
    seen = set()
    for selected in selected_observations(rows, card):
        key = comparison_key(selected)
        if key is None or key in seen or key in ambiguous:
            continue
        groups = buckets.get(key, {})
        if len(groups) < 2:
            continue
        seen.add(key)
        result.append(
            {
                "target": selected,
                "others": [
                    r
                    for gid, r in groups.items()
                    if gid != selected["group_id"]
                ],
            }
        )
    return result
