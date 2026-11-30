"""Контракты ClinicalTrials.gov и Drugs@FDA, от запроса до исходной записи."""

import json
import re
from datetime import datetime, timedelta
from functools import partial
from urllib.parse import quote, urlencode

from . import mhlw_archive, publications, purplebook, russia
from .records import day

US_TRIALS = "ctgov-v2.1"
RU_CT_TRIALS = "ctgov-ru-v2"
JP_CT_TRIALS = "ctgov-jp-v2"
CN_CT_TRIALS = "ctgov-cn-v2"
CT_SOURCE = "ClinicalTrials.gov"
REGIONAL_TRIALS = {
    RU_CT_TRIALS: "Russia",
    JP_CT_TRIALS: "Japan",
    CN_CT_TRIALS: "China",
}
LEGACY_CT_ADAPTERS = {
    RU_CT_TRIALS: "ctgov-ru-v1",
    JP_CT_TRIALS: "ctgov-jp-v1",
    CN_CT_TRIALS: "ctgov-cn-v1",
}
CT_TRIAL_COUNTRIES = {US_TRIALS: "United States", **REGIONAL_TRIALS}
LOCAL_TRIAL_ID = re.compile(
    r"(?<!\w)(?:jRCT[ :]*([sabct]?\d{9,10})|"
    r"UMIN(?:[-_]?(?:CTR|ID))?[ :]*(C?\d{9}_?)|"
    r"(C\d{9})\s*\(by UMIN\)|"
    r"ChiCTR(?:[- ]([a-z]{3}))?[- ]?(\d{8,10})|"
    r"CTR((?:201[3-9]|20[2-9]\d)\d{4}))(?!\w)",
    re.I,
)
US_REGISTRATION = "drugsfda-v1"
US_CRL = "openfda-crl-v1"
CRL_SOURCE = "FDA Complete Response Letters"
CRL_FILENAME = re.compile(r"[A-Za-z0-9_,. -]+\.pdf", re.IGNORECASE)
CRL_API = "https://api.fda.gov/transparency/crl.json"
ADAPTERS = {
    **dict.fromkeys(CT_TRIAL_COUNTRIES, "trial"),
    US_REGISTRATION: "registration",
    US_CRL: "registration",
    purplebook.ADAPTER: "registration",
    russia.RU_TRIALS: "trial",
    russia.RU_REGISTRATION: "registration",
    **dict.fromkeys(publications.FEEDS, "registration"),
    mhlw_archive.ADAPTER: "registration",
}

PAGE_SIZE = 50
FDA_PAGE_SIZE = 500
TRIAL_PAGE_SIZE = 1000


def request_url(adapter, start, until, cursor, *, trial_size=TRIAL_PAGE_SIZE):
    """Построить запрос к реестру для полуоткрытого окна [start, until)."""
    if adapter == purplebook.ADAPTER:
        return purplebook.request_url(cursor)
    if adapter == mhlw_archive.ADAPTER:
        return mhlw_archive.request_url(cursor)
    if adapter in publications.FEEDS:
        return publications.request_url(adapter, cursor)
    # Оба реестра принимают включительную правую границу. Вычитание
    # суток позволяет стыковать соседние окна без повторения даты.
    if adapter == russia.RU_TRIALS:
        return russia.rki_url(start, until, cursor)
    if adapter == russia.RU_REGISTRATION:
        if cursor is None:
            return russia.GRLS_URL
        if not re.fullmatch(russia.ARCHIVE, cursor):
            raise ValueError("Неверный адрес архива ГРЛС")
        return russia.BASE + cursor
    end = (day(until) - timedelta(days=1)).isoformat()
    if adapter in CT_TRIAL_COUNTRIES:
        country = CT_TRIAL_COUNTRIES[adapter]
        fields = (
            "NCTId,LastUpdatePostDate,Phase,"
            "Condition,InterventionType,InterventionName,"
            "InterventionOtherName,LocationCountry"
        )
        params = {
            "filter.advanced": (
                f"AREA[LastUpdatePostDate]RANGE[{start}, {end}] AND "
                f'AREA[LocationCountry]"{country}"'
            ),
            "pageSize": trial_size,
            "format": "json",
            "fields": fields,
            "sort": "LastUpdatePostDate:asc",
        }
        if adapter in REGIONAL_TRIALS:
            params["fields"] += ",OrgStudyId,SecondaryId"
            params["filter.advanced"] += (
                " AND (AREA[InterventionType]DRUG"
                " OR AREA[InterventionType]BIOLOGICAL)"
            )
        if cursor:
            params["pageToken"] = cursor
        return "https://clinicaltrials.gov/api/v2/studies?" + urlencode(params)
    if adapter == US_CRL:
        # letter_date — строка MM/DD/YYYY, не пригодная для сравнения
        # диапазоном. Отбираем годы, затем проверяем день каждой записи.
        years = range(int(start[:4]), int(end[:4]) + 1)
        query = " OR ".join(f'letter_year:"{year}"' for year in years)
        return (
            CRL_API
            + "?"
            + urlencode(
                {
                    "search": query,
                    "limit": FDA_PAGE_SIZE,
                    "skip": cursor or 0,
                    "sort": "file_name:asc",
                }
            )
        )
    first = start.replace("-", "")
    last = end.replace("-", "")
    params = {
        "search": f"submissions.submission_status_date:[{first} TO {last}]",
        "sort": "application_number:asc",
        "limit": FDA_PAGE_SIZE,
        "skip": cursor or 0,
    }
    return "https://api.fda.gov/drug/drugsfda.json?" + urlencode(params)


def registry_ids(ident):
    """Взять номера местных реестров из полей идентификации протокола."""
    return registry_numbers(
        ident.get("orgStudyIdInfo", {}).get("id", ""),
        *(item.get("id", "") for item in ident.get("secondaryIdInfos", [])),
    )


def registry_numbers(*identifiers):
    """Нормализовать написание номера и сохранить старый префикс UMIN C."""
    references = []
    for identifier in identifiers:
        for (
            jrct,
            umin,
            umin_by,
            chi_type,
            chi_num,
            ctr,
        ) in LOCAL_TRIAL_ID.findall(identifier or ""):
            if jrct:
                references.append("jRCT" + jrct.casefold())
            elif umin_by or umin.upper().startswith("C"):
                references.append((umin_by or umin).upper())
            elif umin:
                references.append("UMIN" + umin)
            elif chi_num:
                chi_prefix = (
                    f"ChiCTR-{chi_type.upper()}-" if chi_type else "ChiCTR"
                )
                references.append(chi_prefix + chi_num)
            elif ctr:
                references.append("CTR" + ctr)
    return list(dict.fromkeys(references))


def trial_records(
    page, start, until, *, country="United States", all_phases=False
):
    """Отобрать лекарственные протоколы с центром в нужной стране.

    Страна относится к месту проведения. Источник различает публикации
    версий одного протокола по дате последнего обновления.
    """
    for study in page["studies"]:
        protocol = study["protocolSection"]
        ident = protocol["identificationModule"]
        locations = protocol.get("contactsLocationsModule", {}).get(
            "locations", []
        )
        if not any(loc.get("country") == country for loc in locations):
            continue
        phases = protocol.get("designModule", {}).get("phases", [])
        # Совмещённая фаза проходит по любому раннему компоненту.
        # Отсутствующую или неприменимую фазу оставляем для разбора.
        if (
            not all_phases
            and phases
            and not set(phases).intersection(
                ("EARLY_PHASE1", "PHASE1", "PHASE2", "NA")
            )
        ):
            continue
        status = protocol["statusModule"]
        posted = status["lastUpdatePostDateStruct"]["date"]
        if not start <= posted < until:
            continue
        interventions = protocol.get("armsInterventionsModule", {}).get(
            "interventions", []
        )
        drugs = [
            i
            for i in interventions
            if i.get("type") in ("DRUG", "BIOLOGICAL") and i.get("name")
        ]
        if not drugs:
            continue
        # В протоколе перечислены все группы, включая сравнение.
        # Порядок названий из реестра сохраняется при устранении повторов.
        names = list(dict.fromkeys(i["name"] for i in drugs))
        conditions = protocol.get("conditionsModule", {}).get("conditions", [])
        nct = ident["nctId"]
        references = registry_ids(ident)
        phase = "/".join(phases) if phases else "не указана"
        yield dict(
            key=f"{nct}/{posted}",
            source=CT_SOURCE,
            molecule=" / ".join(names),
            study_id=nct,
            published=posted,
            event_date=None,
            subtitle=" · ".join((nct, *references)),
            type_label="КИ · " + phase,
            aliases=[
                *conditions,
                *references,
                *[a for i in drugs for a in i.get("otherNames", [])],
            ],
            entities=[
                *[
                    dict(
                        kind="drug",
                        name=i["name"],
                        role="intervention",
                        aliases=i.get("otherNames", []),
                    )
                    for i in drugs
                ],
                *[
                    dict(kind="disease", name=name, role="condition")
                    for name in conditions
                ],
            ],
            links=[
                dict(
                    title="Протокол " + nct,
                    url=f"https://clinicaltrials.gov/study/{nct}",
                )
            ],
        )


def fda_records(page, start, until):
    """Выделить отдельные регуляторные действия внутри заявки FDA.

    Перечень веществ относится ко всей заявке. Дату статуса берём из
    отдельной подачи, а поле даты публикации остаётся пустым.
    """
    for app in page.get("results", []):
        number = app["application_number"]
        products = app.get("products", [])
        names = sorted(
            {
                i["name"]
                for p in products
                for i in p.get("active_ingredients", [])
                if i.get("name")
            }
        )
        brands = sorted(
            {p["brand_name"] for p in products if p.get("brand_name")}
        )
        entities = []
        for product in products:
            ingredients = sorted(
                {
                    i["name"]
                    for i in product.get("active_ingredients", [])
                    if i.get("name")
                }
            )
            if ingredients:
                brand = product.get("brand_name")
                entities.append(
                    dict(
                        kind="drug",
                        role="listed",
                        name=" + ".join(ingredients),
                        aliases=[brand] if brand else [],
                    )
                )
        for s in app.get("submissions", []):
            stamp = s.get("submission_status_date", "")
            if not re.fullmatch(r"\d{8}", stamp):
                continue
            action_date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
            if not start <= action_date < until:
                continue
            typ, seq, status = (
                s["submission_type"],
                s["submission_number"],
                s["submission_status"],
            )
            url = "https://api.fda.gov/drug/drugsfda.json?" + urlencode(
                {"search": f'application_number:"{number}"'}
            )
            label = {
                "AP": "Одобрение FDA",
                "TA": "Предварительное одобрение FDA",
            }.get(status, "Действие FDA · " + status)
            yield dict(
                key="/".join((number, typ, seq, action_date)),
                source="Drugs@FDA",
                molecule=" / ".join(names) or "Вещество не указано",
                study_id=None,
                event_date=action_date,
                published=None,
                subtitle=number,
                type_label=label,
                aliases=brands,
                entities=entities,
                links=[dict(title="Запись Drugs@FDA · " + number, url=url)],
            )


def decode_page(adapter, body, status, cursor, *, start="", until=""):
    """Вернуть страницу и указатель продолжения в формате её источника."""
    # ClinicalTrials.gov выдаёт непрозрачный pageToken, openFDA ждёт
    # смещение на число уже прочитанных заявок. Сохраняем его как текст.
    if adapter == purplebook.ADAPTER:
        return purplebook.decode_page(body, cursor, start, until)
    if adapter == mhlw_archive.ADAPTER:
        return mhlw_archive.decode_page(body, cursor, start, until)
    if adapter in publications.FEEDS:
        return publications.decode_page(adapter, body, cursor, start, until)
    if adapter == russia.RU_TRIALS:
        return russia.decode_rki(body, cursor)
    if adapter == russia.RU_REGISTRATION:
        if cursor is None:
            return None, russia.archive_path(body)
        return body, None
    obj = json.loads(body)
    if not isinstance(obj, dict):
        raise ValueError("Источник вернул JSON неизвестного формата")
    if adapter in CT_TRIAL_COUNTRIES:
        if not isinstance(obj.get("studies"), list):
            raise ValueError("В ответе ClinicalTrials.gov нет списка studies")
        return obj, obj.get("nextPageToken")
    if status == 404 and obj.get("error", {}).get("code") == "NOT_FOUND":
        return {"results": []}, None
    rows = obj["results"]
    total = int(obj["meta"]["results"]["total"])
    position = int(cursor or 0) + len(rows)
    if not rows and position < total:
        raise ValueError("openFDA вернул пустую промежуточную страницу")
    return obj, str(position) if position < total else None


def crl_records(page, start, until):
    """Индексировать письма по файлу, дате и заявкам, без текста."""
    for letter in page.get("results", []):
        stamp = datetime.strptime(letter["letter_date"], "%m/%d/%Y")
        event_date = stamp.date().isoformat()
        if not start <= event_date < until:
            continue
        name = letter["file_name"]
        if not CRL_FILENAME.fullmatch(name):
            raise ValueError("FDA вернула неизвестный идентификатор письма")
        numbers = crl_applications(letter)
        company = letter.get("company_name") or ""
        yield dict(
            # В одном PDF FDA может собрать несколько писем. Сохраняем
            # реквизиты каждого письма и каждой связанной заявки.
            key="/".join((name, event_date, ", ".join(numbers))),
            source=CRL_SOURCE,
            molecule="Вещество не указано",
            subtitle=", ".join(numbers) or name,
            type_label="Письмо FDA (CRL)",
            event_date=event_date,
            aliases=[company, *numbers],
            links=[
                dict(
                    title="Письмо FDA (PDF)",
                    url="https://download.open.fda.gov/crl/" + quote(name),
                )
            ],
        )


def crl_applications(letter):
    """Привести номера заявок одного письма к стабильному порядку."""
    numbers = letter.get("application_number") or []
    if not isinstance(numbers, list):
        numbers = [numbers]
    return sorted({str(number) for number in numbers})


def crl_event_key(record):
    """Получить ключ письма, включая старые записи с ключом из имени PDF."""
    key = record["key"]
    if not CRL_FILENAME.fullmatch(key) or not record["event_date"]:
        return key
    # В старой схеме subtitle хранил представление списка заявок
    # или один номер. При отсутствии номера оставалось имя файла.
    label = record["subtitle"]
    numbers = re.findall(r"'([^']+)'", label)
    if not numbers and label and label != key:
        numbers = [label]
    return "/".join(
        (key, record["event_date"], ", ".join(sorted(set(numbers))))
    )


PARSERS = {
    **{
        adapter: partial(
            trial_records,
            country=country,
            all_phases=adapter in REGIONAL_TRIALS,
        )
        for adapter, country in CT_TRIAL_COUNTRIES.items()
    },
    US_REGISTRATION: fda_records,
    US_CRL: crl_records,
    purplebook.ADAPTER: purplebook.records,
    russia.RU_TRIALS: russia.rki_records,
    russia.RU_REGISTRATION: russia.grls_records,
    **publications.PARSERS,
    mhlw_archive.ADAPTER: mhlw_archive.records,
}
