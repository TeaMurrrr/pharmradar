"""Публикации протокола и датированные сверки клинических сообщений."""

import json
import re
from urllib.parse import urlencode

from .abstract_context import abstract_context
from .abstract_outcomes import abstract_outcomes

REFERENCE_TYPES = {
    "RESULT": "Результаты по классификации реестра",
    "DERIVED": "Автоматическая связь реестра с PubMed",
    "BACKGROUND": "Справочная литература",
}


ASCO_5011 = "https://www.asco.org/abstracts-presentations/234518"
JCO_5011 = "https://ascopubs.org/doi/10.1200/JCO.2024.42.16_suppl.5011"

REVIEWED_RESULTS = {
    "NCT05067140": [
        {
            "drug": "ARV-766",
            "available": "2024-05-30",
            "population": "Мутации AR LBD, оцениваемый ПСА",
            "title": "Историческая сверка · ARV-766 · 30/05/2024",
            "text": (
                "Тезисы ASCO 5011 и публикация в приложении JCO описывают "
                "один анализ на 15/12/2023. Из 103 получавших ARV-766 "
                "у 30 выявили мутации AR LBD. Среди 28 пациентов этой "
                "подгруппы с оцениваемым ПСА у 14 снижение составило "
                "не менее 50% (PSA50). Основание сверки — одна когорта, "
                "исход и дата анализа в тезисах 5011, раздел Results. "
                "Обе ссылки подтверждают один результат."
            ),
            "links": {
                ASCO_5011: "ASCO · тезисы 5011",
                JCO_5011: "JCO · те же тезисы в приложении журнала",
            },
        }
    ]
}


def publication_evidence(protocol):
    """Вернуть библиографию протокола и ссылки для проверки в PubMed."""
    nct = protocol["identificationModule"]["nctId"]
    refs = protocol.get("referencesModule", {}).get("references", [])
    sections = []
    links = {}
    for i, ref in enumerate(refs):
        pmid = str(ref.get("pmid", ""))
        citation = ref.get("citation")
        kind = ref.get("type")
        label = REFERENCE_TYPES.get(kind, kind or "Тип публикации не указан")
        lines = [f"protocolSection.referencesModule.references[{i}]"]
        if citation:
            lines.append(citation)
        if re.fullmatch(r"[1-9][0-9]*", pmid):
            lines.append(f"PMID {pmid}")
            links[f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"] = f"PMID {pmid}"
        sections.append((label, "\n".join(lines)))
    if not refs:
        sections.append(("Литература протокола", "В записи нет библиографии."))
    query = urlencode({"term": f'"{nct}"'})
    links[f"https://pubmed.ncbi.nlm.nih.gov/?{query}"] = (
        f"Найти публикации по {nct} в PubMed"
    )

    # Две страницы тезисов описывают один срез. Подтверждение относится
    # только к указанной группе и исходу, а не ко всем результатам NCT.
    for review in REVIEWED_RESULTS.get(nct, ()):
        sections.append((review["title"], review["text"]))
        links.update(review["links"])
    return sections, [
        {"title": title, "url": url} for url, title in links.items()
    ]


def reviewed_outcome_rows(nct, available_on):
    """Вернуть один проверенный анализ, доступный на дату оценки.

    Численность леченных и носителей мутации не заменяет знаменатель PSA50.
    Привязка к препарату задана сверкой, а не всеми вмешательствами NCT.
    """
    rows = []
    for review in REVIEWED_RESULTS.get(nct, ()):
        if review["available"] > available_on:
            continue
        rows.append(
            {
                "study_id": nct,
                "drug": review["drug"],
                "outcome": "PSA50",
                "group_title": review["drug"],
                "population": review["population"],
                "analysis_scope": "subgroup",
                "value": 50,
                "unit": "%",
                "numerator": 14,
                "denominators": [
                    {
                        "value": 28,
                        "units": "Participants",
                        "path": (
                            "ASCO 5011 / Results / "
                            "PSA-evaluable AR LBD subgroup"
                        ),
                    }
                ],
                "treated_count": 103,
                "biomarker_count": 30,
                "analysis_date": "2023-12-15",
                "results_published": review["available"],
                "version_date": review["available"],
                "path": "ASCO 5011 / Results / PSA50 / 2023-12-15",
                "source_url": ASCO_5011,
                "publication_urls": list(review["links"]),
                "verification": "manually_reviewed_publication",
                "summary_eligible": False,
                "limitations": [
                    review["text"],
                    "Ранний сигнал подгруппы; не прямое сравнение терапии.",
                    "Срок оценки и применимость к выбранной форме "
                    "требуют проверки.",
                ],
            }
        )
    return rows


def abstract_evidence(nct, articles, *, protocol=None):
    """Показать аннотации и точное упоминание NCT без оценки эффекта."""
    sections = []
    for article in articles:
        parts = article.get("abstract", [])
        text = "\n".join(
            f"{p['label']}: {p['text']} [{p['path']}]" for p in parts
        )
        matched = bool(
            re.search(
                r"(?<!\w)" + re.escape(nct) + r"(?!\w)",
                article.get("title", "") + "\n" + text,
                re.I,
            )
        )
        sections.append(
            (
                "Аннотация PubMed · " + article["pmid"],
                article.get("title", "")
                + "\n"
                + "Статус загрузки: "
                + article["status"]
                + "\n"
                + (
                    "Точный NCT упомянут в тексте."
                    if matched
                    else "Точное упоминание NCT в тексте не найдено."
                )
                + " Препарат, группа и исход требуют проверки.\n"
                + text
                + (
                    "\nПредварительная проверка контекста: "
                    + json.dumps(
                        abstract_context(article, protocol), ensure_ascii=False
                    )
                    if protocol
                    else ""
                )
                + "\nКандидаты исходов (требуют проверки): "
                + json.dumps(abstract_outcomes(article), ensure_ascii=False)
                + "\nЗапрос: "
                + article["request"]
                + "\nПолучено: "
                + article["retrieved_at"],
            )
        )
    return sections
