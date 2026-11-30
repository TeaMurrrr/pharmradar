"""Официальные таблицы PMDA и публикации MHLW и NMPA."""

import json
import re
import subprocess
from contextlib import closing
from datetime import date, datetime
from io import BytesIO
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from .records import MAX_CARD_NAME, day, normalize
from .russia import html

PMDA = "PMDA"
NMPA = "NMPA"
MHLW = "MHLW"
PMDA_LIST = "pmda-approvals-v1"
NMPA_NEWS = "nmpa-drugs-news-v1"
MHLW_NOTICES = "mhlw-approval-notices-v1"
PMDA_BASE = "https://www.pmda.go.jp"
PMDA_PATH = "/review-services/drug-reviews/review-information/p-drugs/"
PMDA_INDEX = PMDA_PATH + "0010.html"
NMPA_BASE = "https://english.nmpa.gov.cn"
NMPA_INDEX = "/drugs.html"
MHLW_BASE = "https://www.mhlw.go.jp"
MHLW_INDEX = "/hourei/new/tsuchi/newindex.html"
NMPA_PRUSOGLIPTIN = "/2025-06/11/c_1101533.htm"
LIST_PATH = re.compile(re.escape(PMDA_PATH) + r"[0-9]{4}\.html")
XLSX_PATH = re.compile(r"/files/[0-9]+\.xlsx", re.I)
NMPA_PATH = re.compile(r"/drugs(?:_[0-9]+)?\.html")
MHLW_PDF = re.compile(r"/hourei/doc/tsuchi/T[0-9]{6}I[0-9]{4}\.pdf")
MHLW_ROW = re.compile(
    r"^\s*\d+\s+([0-9]{5}[A-Z]{3}[0-9]{5,8})"
    r"\s{2,}(.+?)\s{2,}.*?\s+(承認|一変)\s",
    re.M,
)
NMPA_APPROVAL = re.compile(
    r"(.+?)\s+Approved\s+(?:for\s+Marketing\s+)?by\s+(?:China\s+)?NMPA[.!]?",
    re.I,
)
FEEDS = {
    PMDA_LIST: (PMDA_BASE, PMDA_INDEX, (LIST_PATH, XLSX_PATH)),
    NMPA_NEWS: (NMPA_BASE, NMPA_INDEX, (NMPA_PATH,)),
    MHLW_NOTICES: (
        MHLW_BASE,
        MHLW_INDEX,
        (re.compile(re.escape(MHLW_INDEX)), MHLW_PDF),
    ),
}
NOTES = {
    PMDA_LIST: (
        "Годовые таблицы PMDA по новым препаратам и изменениям одобрений."
    ),
    NMPA_NEWS: ("Англоязычные сообщения NMPA об одобрении из раздела Drugs."),
    MHLW_NOTICES: (
        "Новые уведомления MHLW. Номера и названия сверены с решениями PMDA."
    ),
}


def _paths(adapter, cursor):
    """Прочитать очередь страниц, ограничив её страницами реестра."""
    _, first, patterns = FEEDS[adapter]
    paths = json.loads(cursor) if cursor is not None else [first]
    if (
        not isinstance(paths, list)
        or not paths
        or not all(
            isinstance(path, str) and any(p.fullmatch(path) for p in patterns)
            for path in paths
        )
    ):
        raise ValueError("Неизвестная страница официальной публикации")
    return paths


def request_url(adapter, cursor):
    """Получить следующую ссылку в пределах официального источника."""
    base, _, _ = FEEDS[adapter]
    return base + _paths(adapter, cursor)[0]


def _links(page, base, pattern, *, directory=""):
    for anchor in page.select("a[href]"):
        url = urlsplit(urljoin(base + directory, anchor["href"]))
        if (
            url.scheme == "https"
            and url.netloc == urlsplit(base).netloc
            and pattern.fullmatch(url.path)
        ):
            yield url.path, anchor.get_text(" ", strip=True)


def decode_page(adapter, body, cursor, start, until):
    """Проверить карточку выдачи или годовой файл и продолжить проход."""
    path, *pending = _paths(adapter, cursor)
    if adapter == PMDA_LIST:
        if path == PMDA_INDEX:
            # В японском финансовом году апрель — первый месяц.
            first_year, last_year = int(start[:4]) - 1, int(until[:4])
            years = [
                link
                for link, label in _links(html(body), PMDA_BASE, LIST_PATH)
                if re.fullmatch(r"[0-9]{4}年度", label)
                and first_year <= int(label[:4]) <= last_year
            ]
            if not years:
                raise ValueError("В PMDA не найдены годовые таблицы")
            page, pending = None, list(dict.fromkeys(years))
        elif XLSX_PATH.fullmatch(path):
            page = (PMDA_BASE + path, body)
        else:
            links = dict(_links(html(body), PMDA_BASE, XLSX_PATH))
            if len(links) != 1:
                raise ValueError("В PMDA ожидалась одна годовая таблица XLSX")
            page, pending = None, [next(iter(links)), *pending]
    elif adapter == MHLW_NOTICES:
        if path == MHLW_INDEX:
            listing = html(body)
            if "新着の通知" not in listing.get_text():
                raise ValueError("MHLW не вернуло список уведомлений")
            reports = _links(
                listing, MHLW_BASE, MHLW_PDF, directory=MHLW_INDEX
            )
            pending = [
                link
                for link, title in reports
                if title.startswith("新医薬品として承認された医薬品について")
            ]
            page = None
        else:
            page = (MHLW_BASE + path, body)
    else:
        page = _news_rows(body, NMPA_BASE + path)
        if path == NMPA_INDEX:
            paths = dict(_links(html(body), NMPA_BASE, NMPA_PATH))
            indices = [
                int(match[1])
                for candidate in paths
                if (match := re.fullmatch(r"/drugs_([0-9]+)\.html", candidate))
            ]
            pending = [
                f"/drugs_{i}.html"
                for i in range(2, max(indices, default=1) + 1)
            ]
    return page, json.dumps(pending) if pending else None


def _news_rows(body, url):
    result = []
    for item in html(body).select(".list-text"):
        stamp = item.select_one(".list-date")
        anchor = item.select_one(".list-tit a[href]")
        if stamp is None or anchor is None:
            continue
        published = day(stamp.get_text(strip=True)).isoformat()
        title = anchor.get_text(" ", strip=True)
        article = urljoin(url, anchor["href"])
        result.append((published, title, article))
    # Редакция иногда переставляет публикации внутри выпуска.
    # Проверяем все страницы и отбираем каждую дату отдельно.
    if not result:
        raise ValueError("NMPA вернула неожиданный список публикаций")
    return result


def nmpa_records(page, start, until):
    """Взять препарат и дату сообщения из подтверждённого заголовка."""
    for published, title, url in page:
        match = NMPA_APPROVAL.fullmatch(title)
        if not match or not start <= published < until:
            continue
        name = match[1].strip()
        article = urlsplit(url)
        code = re.fullmatch(r"/[0-9/\-]+/c_([0-9]+)\.htm", article.path)
        if (
            article.scheme != "https"
            or article.netloc != urlsplit(NMPA_BASE).netloc
            or not code
        ):
            raise ValueError("Не распознан адрес публикации NMPA")
        record = dict(
            key=f"nmpa-notice/{code[1]}",
            source=NMPA,
            molecule=name,
            published=published,
            type_label="Сообщение об одобрении · NMPA",
            subtitle=f"NMPA · {code[1]}",
            entities=[dict(kind="drug", role="listed", name=name)],
            links=[dict(title="Сообщение NMPA", url=url)],
        )
        if article.path == NMPA_PRUSOGLIPTIN:
            record["event_ref"] = dict(
                source=NMPA, key="prusogliptin-20250611"
            )
        yield record


def _approval_day(value, epoch):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        from openpyxl.utils.datetime import from_excel

        converted = from_excel(value, epoch)
        if isinstance(converted, datetime):
            return converted.date().isoformat()
        raise ValueError("В таблице PMDA вместо даты указано время")
    stamp = normalize(str(value)).strip()
    match = re.fullmatch(
        r"(r|h|令和|平成)?\s*(\d{1,4})[.年/\-](\d{1,2})"
        r"[.月/\-](\d{1,2})日?",
        stamp,
    )
    if not match:
        raise ValueError(f"Не распознана дата одобрения PMDA: {value}")
    era, year, month, day_num = match.groups()
    offset = {None: 0, "r": 2018, "令和": 2018, "h": 1988, "平成": 1988}
    return date(offset[era] + int(year), int(month), int(day_num)).isoformat()


def _approval_rows(workbook):
    for sheet in workbook:
        found_header = False
        for row in sheet.values:
            if len(row) < 7:
                continue
            if row[1] == "承認日":
                found_header = True
            elif found_header and re.fullmatch(r"[0-9]+", str(row[2] or "")):
                yield row


def pmda_records(page, start, until):
    """Индексировать датированные строки одобрения и названия препаратов."""
    if page is None:
        return
    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError as error:
        raise ValueError("Для выгрузки PMDA установите openpyxl") from error
    url, data = page
    seen = set()
    valid_rows = 0
    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, ParseError) as error:
        raise ValueError("PMDA вернула повреждённую таблицу") from error
    with closing(workbook):
        for row in _approval_rows(workbook):
            if not row[1]:
                continue
            stamp = _approval_day(row[1], workbook.epoch)
            valid_rows += 1
            if not start <= stamp < until:
                continue
            ordinal, names, action, ingredient, indication = row[2:7]
            brands = []
            for line in str(names or "").splitlines():
                label = " ".join(line.split())
                if label and not label.startswith(("(", "（", "同")):
                    brands.append(label)
            brands = list(dict.fromkeys(brands))
            name = " ".join(str(ingredient or "").split())
            if name in (
                "",
                "－",
                "-",
                "医療用配合剤のため該当しない",
                "該当なし",
            ):
                name = brands[0] if brands else ""
            if not name or len(name) > MAX_CARD_NAME:
                raise ValueError("Не распознано название препарата в PMDA")
            action = "".join(str(action or "").split())
            actions = []
            if "承認" in action:
                actions.append("одобрение")
            if "一変" in action:
                actions.append("изменение регистрации")
            if not actions:
                raise ValueError("Не распознан вид одобрения PMDA")
            key = f"jp-approval/{stamp}/{ordinal}"
            if key in seen:
                raise ValueError("Номер строки решения PMDA повторяется")
            seen.add(key)
            entities = [dict(kind="drug", role="listed", name=name)]
            if re.search(
                r"前立腺(?:癌|がん)[^。\n]{0,60}を効能[・･]効果とする",
                str(indication or ""),
            ):
                entities.append(
                    dict(kind="disease", role="condition", name="前立腺癌")
                )
            yield dict(
                key=key,
                source=PMDA,
                event_date=stamp,
                molecule=name,
                type_label=" и ".join(actions).capitalize() + " · PMDA",
                subtitle=brands[0] if brands else f"№ {ordinal}",
                aliases=brands,
                entities=entities,
                links=[dict(title="Таблица одобрений PMDA", url=url)],
            )
    if not valid_rows:
        raise ValueError("В книге PMDA нет распознанных строк")


def mhlw_records(page, start, until):
    """Прочитать реквизиты таблицы уведомления для сверки с PMDA."""
    if page is None:
        return
    url, body = page
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", "-", "-"],
            input=body,
            capture_output=True,
            check=True,
            timeout=15,
        )
    except FileNotFoundError as error:
        raise ValueError(
            "Для уведомлений MHLW установите pdftotext"
        ) from error
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise ValueError("Не удалось прочитать уведомление MHLW") from error
    document = normalize(result.stdout.decode())
    compact = "".join(document.split())
    stamp = re.search(r"令和(\d+)年(\d+)月(\d+)日", compact)
    if (
        not stamp
        or "新医薬品として承認された医薬品について" not in compact
        or "承認番号" not in compact
    ):
        raise ValueError("Изменился формат уведомления MHLW")
    year, month, day_num = map(int, stamp.groups())
    published = date(2018 + year, month, day_num).isoformat()
    if not start <= published < until:
        return
    identifier = url.rsplit("/", 1)[1].removesuffix(".pdf")
    rows = MHLW_ROW.findall(document.upper())
    if not rows:
        raise ValueError("В уведомлении MHLW нет распознанных строк")
    for number, brand, action in rows:
        yield mhlw_record(identifier, number, brand, action, published, url)


def mhlw_record(identifier, number, brand, action, published, url):
    """Представить утверждённое изменение для сверки с таблицей PMDA."""
    return dict(
        key=f"mhlw/{identifier}/{number}/{action}",
        source=MHLW,
        molecule=brand.strip(),
        published=published,
        subtitle=number,
        type_label=(
            "Уведомление об одобрении · MHLW"
            if action == "承認"
            else "Уведомление об изменении регистрации · MHLW"
        ),
        links=[dict(title="Уведомление MHLW", url=url)],
    )


def match_mhlw(db, record):
    """Связать уведомление по дате, торговому названию и виду решения."""
    name = "".join(normalize(record["molecule"]).split())
    action = {
        "承認": "одобрение",
        "一変": "изменение регистрации",
    }[record["key"].rsplit("/", 1)[1]]
    matches = []
    for row in db.execute(
        """SELECT v.metadata FROM versions v JOIN heads h ON h.version_id=v.id
           WHERE v.source=? AND v.display_date=?""",
        (PMDA, record["published"]),
    ):
        data = json.loads(row["metadata"])
        brands = {
            "".join(normalize(alias).split()) for alias in data["aliases"]
        }
        if name in brands and action in normalize(data["type_label"]):
            matches.append(data)
    # Одна дата может включать несколько независимых изменений одного
    # препарата. При неоднозначности основание остаётся в источнике.
    if len(matches) == 1:
        decision = matches[0]
        name = decision["molecule"]
        return dict(
            record,
            molecule=name,
            aliases=[record["molecule"]],
            entities=[dict(kind="drug", role="listed", name=name)],
            event_ref=dict(source=PMDA, key=decision["key"]),
        )
    return None


PARSERS = {
    PMDA_LIST: pmda_records,
    NMPA_NEWS: nmpa_records,
    MHLW_NOTICES: mhlw_records,
}
