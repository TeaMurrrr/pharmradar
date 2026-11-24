"""Подготовка подробностей только по запросу для выбранной записи."""

import hashlib
import json
import re
from urllib.parse import urlencode, urlsplit

from pharmradar.blocks.monitoring.adapters import (
    CRL_API,
    CRL_FILENAME,
    US_CRL,
    US_REGISTRATION,
    US_TRIALS,
)
from pharmradar.blocks.monitoring.collection import fetch
from pharmradar.database import DEMO, DEMO_INDEX

from .console import day_label


def trial_report(record, download):
    """Прочитать актуальный протокол NCT, сохраняя различие дат версий."""
    nct = record["study_id"]
    if not nct or not re.fullmatch(r"NCT\d{8}", nct):
        raise ValueError("Для этой записи не подтверждён номер NCT")
    fields = (
        "NCTId,BriefTitle,OverallStatus,LastUpdatePostDate,BriefSummary,"
        "EligibilityCriteria,Phase,Condition"
    )
    url = f"https://clinicaltrials.gov/api/v2/studies/{nct}?" + urlencode(
        {"fields": fields}
    )
    body, _ = download(url)
    protocol = json.loads(body)["protocolSection"]
    ident = protocol["identificationModule"]
    if ident["nctId"] != nct:
        raise ValueError("Номер возвращённого протокола отличается от запроса")
    status = protocol.get("statusModule", {})
    posted = status.get("lastUpdatePostDateStruct", {}).get("date")
    sections = [
        ("Исследование", ident.get("briefTitle")),
        ("Версия реестра", day_label(posted)),
        ("Статус", status.get("overallStatus")),
        (
            "Фаза",
            " / ".join(protocol.get("designModule", {}).get("phases", [])),
        ),
        (
            "Показания",
            ", ".join(
                protocol.get("conditionsModule", {}).get("conditions", [])
            ),
        ),
        (
            "Содержание",
            protocol.get("descriptionModule", {}).get("briefSummary"),
        ),
        (
            "Критерии участия",
            protocol.get("eligibilityModule", {}).get("eligibilityCriteria"),
        ),
    ]
    if posted and posted != record["published"]:
        sections.insert(
            0, ("Версия в индексе", day_label(record["published"]))
        )
    return "Актуальная запись ClinicalTrials.gov", sections, record["links"]


def fda_report(record, download):
    """Найти действие по заявке, типу, номеру и дате из локального ключа."""
    number, typ, seq, stamp = record["key"].split("/")
    if not re.fullmatch(r"(?:NDA|ANDA|BLA)\d+", number):
        raise ValueError("Номер заявки FDA не распознан")
    query = urlencode({"search": f'application_number:"{number}"', "limit": 1})
    body, _ = download("https://api.fda.gov/drug/drugsfda.json?" + query)
    for app in json.loads(body).get("results", []):
        if app.get("application_number") != number:
            continue
        for submission in app.get("submissions", []):
            if (
                submission.get("submission_type") != typ
                or submission.get("submission_number") != seq
                or submission.get("submission_status_date")
                != stamp.replace("-", "")
            ):
                continue
            sections = [
                ("Заявка", number),
                ("Заявитель", app.get("sponsor_name")),
                ("Подача", f"{typ} {seq} · {day_label(stamp)}"),
                ("Статус действия", submission.get("submission_status")),
                (
                    "Категория",
                    submission.get("submission_class_code_description"),
                ),
            ]
            links = list(record["links"])
            for doc in submission.get("application_docs", []):
                url = doc.get("url") or ""
                if urlsplit(url).scheme in ("http", "https"):
                    links.append(
                        {
                            "title": doc.get("type") or "Документ FDA",
                            "url": url,
                        }
                    )
            return "Действие в Drugs@FDA", sections, links
    raise ValueError("Действие с указанными реквизитами не найдено у FDA")


def crl_report(record, download):
    """Показать размеченный FDA текст ровно одного опубликованного письма."""
    name = record["key"]
    if not CRL_FILENAME.fullmatch(name):
        raise ValueError("Неверное имя письма FDA")
    params = urlencode({"search": f'file_name:"{name}"'})
    body, _ = download(CRL_API + "?" + params)
    for letter in json.loads(body).get("results", []):
        if letter["file_name"] == name:
            sections = [
                ("Заявитель", letter.get("company_name")),
                ("Дата подписания", day_label(record["event_date"])),
                ("Текст письма FDA", letter.get("text")),
            ]
            return "Публичное письмо FDA (CRL)", sections, record["links"]
    raise ValueError("FDA не вернула письмо с указанным именем")


def load_report(record, download=fetch):
    """Вернуть отчёт в память HTTP-запроса, без записи на диск или в SQLite.

    Для штатного ручного примера сверяем хеш приложенного файла. Для
    прочих ручных записей оператор может открыть проверенную исходную
    ссылку. Сетевые адаптеры строят URL только из реквизитов реестра.
    """
    adapter = record["adapter"]
    if adapter == US_TRIALS:
        origin, sections, links = trial_report(record, download)
    elif adapter == US_REGISTRATION:
        origin, sections, links = fda_report(record, download)
    elif adapter == US_CRL:
        origin, sections, links = crl_report(record, download)
    else:
        origin, sections, links = "Документ источника", [], record["links"]
        original = DEMO.read_bytes() if DEMO.is_file() else b""
        known_hashes = {hashlib.sha256(original).hexdigest()}
        if DEMO_INDEX.is_file():
            known_hashes.add(
                hashlib.sha256(DEMO_INDEX.read_bytes()).hexdigest()
            )
        if original and record["sha"] in known_hashes:
            for stream in json.loads(original)["streams"]:
                if (stream["country"], stream["kind"]) != (
                    record["country"],
                    record["kind"],
                ):
                    continue
                for row in stream["records"]:
                    if (row["source"], row["key"]) == (
                        record["source"],
                        record["key"],
                    ):
                        origin = "Ручной пример из исторического выпуска"
                        sections = [
                            ("Событие", row.get("summary")),
                            ("Действие из досье", row.get("action")),
                        ]
    return {
        "origin": origin,
        "sections": [{"title": t, "text": v} for t, v in sections if v],
        "links": links,
    }
