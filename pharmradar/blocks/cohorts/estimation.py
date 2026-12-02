"""Проверяемая цепочка условных долей для сценарной численности РФ."""

import math


def estimate_cohort(scenario):
    """Рассчитать сценарий только при согласованных знаменателях и периоде.

    Входы готовит аналитик: каждая доля относится к результату предыдущего
    шага, а не к произвольной группе исследования. Статус reviewed означает
    сверку входа аналитиком, но итог остаётся расчётной оценкой.
    """
    if not isinstance(scenario, dict):
        raise ValueError("Сценарий должен быть объектом")
    base = scenario.get("base", {})
    steps = scenario.get("steps", [])
    if (
        not isinstance(base, dict)
        or not isinstance(steps, list)
        or len(steps) > 20
        or any(not isinstance(s, dict) for s in steps)
    ):
        raise ValueError("Неверные входы сценария")
    for item in [base, *steps]:
        for field in (
            "population",
            "parent",
            "source",
            "measure",
            "territory",
            "status",
            "unit",
            "coverage",
        ):
            value = item.get(field)
            if value is not None and (
                not isinstance(value, str) or len(value) > 4000
            ):
                raise ValueError("Неверное текстовое поле: " + field)
    problems = []
    trace = []
    current = base.get("population")
    value = base.get("count")
    year = base.get("year")
    measure = base.get("measure")
    if (
        type(value) is not int
        or not 0 <= value <= 10**10
        or not (current or "").strip()
        or type(year) is not int
        or not 1900 <= year <= 2100
        or measure not in ("annual_flow", "point_prevalence")
    ):
        problems.append("Исходная численность, группа, год или вид не заданы")
    if (
        base.get("territory") != "RU"
        or base.get("unit") != "patients"
        or base.get("coverage") != "national"
    ):
        problems.append("Нужна национальная численность пациентов РФ")
    if (
        base.get("status") != "reviewed"
        or not (base.get("source") or "").strip()
    ):
        problems.append("Исходная численность не сверена с источником")
    if not steps:
        problems.append("Не задана цепочка переходов к целевой группе")
    product = value if not problems else None
    seen = {" ".join((current or "").casefold().split())}
    for step in steps:
        fraction = step.get("fraction")
        valid = (
            type(fraction) in (int, float)
            and math.isfinite(fraction)
            and 0 <= fraction <= 1
        )
        label = step.get("population") or "Неизвестная группа"
        issues = []
        if not valid:
            issues.append("Доля неизвестна или вне диапазона 0–1")
        if not current or step.get("parent") != current:
            issues.append("Знаменатель не совпадает с предыдущей группой")
        if (
            step.get("year") != year
            or step.get("measure") != measure
            or step.get("territory") != "RU"
        ):
            issues.append("Несовместимы территория, год или вид численности")
        if (
            step.get("status") != "reviewed"
            or not (step.get("source") or "").strip()
        ):
            issues.append("Доля и её применимость не сверены")
        if not step.get("population") or step.get("population") == current:
            issues.append("Не задана отдельная целевая подгруппа")
        normalized = " ".join(
            (step.get("population") or "").casefold().split()
        )
        if not normalized or normalized in seen:
            issues.append("Группа пуста или повторяется в цепочке")
        seen.add(normalized)
        if issues:
            product = None
            problems.extend(f"{label}: {issue}" for issue in issues)
        elif product is not None:
            product *= fraction
        trace.append(
            {
                "population": label,
                "fraction": fraction,
                "count": product,
                "source": step.get("source"),
                "problems": issues,
            }
        )
        current = step.get("population")
    return {
        "status": "blocked" if problems else "estimated",
        "count": None if problems else product,
        "year": year,
        "measure": measure,
        "steps": trace,
        "problems": problems,
    }


def estimation_rows(scenario):
    """Представить сценарий в общей таблице HTML и Word."""
    if not scenario:
        return [
            [
                "Расчёт целевой когорты",
                "Не выполнен",
                "Нужны национальная исходная группа и сверенные "
                "условные доли переходов за один период",
            ]
        ]
    result = estimate_cohort(scenario)
    rows = [
        [
            "Расчётная численность (не наблюдаемая)",
            str(round(result["count"], 2))
            if result["count"] is not None
            else "Не рассчитана",
            "; ".join(result["problems"])
            or f"Сценарий, {result['year']}, {result['measure']}",
        ]
    ]
    base = scenario.get("base", {})
    rows.append(
        [
            "Исходная группа сценария",
            f"{base.get('population')} · {base.get('count')} пациентов; "
            f"{base.get('year')}; {base.get('measure')}",
            str(base.get("source") or "Источник не задан"),
        ]
    )
    for step in result["steps"]:
        rows.append(
            [
                step["population"],
                "Доля: " + str(step["fraction"]),
                str(step["source"] or "Источник не задан"),
            ]
        )
    return rows
