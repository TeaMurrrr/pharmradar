"""Публичные реестры разрешений на КИ и лекарственных средств Минздрава."""

import re
from collections import defaultdict
from contextlib import closing
from datetime import timedelta
from html import unescape
from http.cookiejar import CookieJar
from io import BytesIO
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, build_opener
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from .records import clean_name, day

BASE = "https://grls.minzdrav.gov.ru/"
RKI_URL = BASE + "CiPermitionReg.aspx"
GRLS_URL = BASE + "grls.aspx"
RU_TRIALS = "ru-rki-v1"
RU_REGISTRATION = "ru-grls-v1"
RKI = "Реестр РКИ Минздрава России"
GRLS = "ГРЛС Минздрава России"
GUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
DETAIL = (
    rf"CIPermissionMini\.aspx\?CIStatementGUID=({GUID})&CIPermGUID=({GUID})"
)
ARCHIVE = rf"GetGRLS\.ashx\?FileGUID={GUID}&UserReq=[0-9]+"
PAGE_SIZE = 50


def html(body):
    """Разобрать страницу реестра, сохранив русские заголовки."""
    try:
        from bs4 import BeautifulSoup
    except ImportError as error:
        raise ValueError("Для РКИ установите beautifulsoup4") from error
    return BeautifulSoup(body.decode("utf-8-sig"), "html.parser")


def rki_url(start, until, cursor):
    """Записать параметры поиска формы в проверяемом адресе страницы."""
    return (
        RKI_URL
        + "?"
        + urlencode(
            {
                "PermissionCreatingDateStart": day(start).strftime("%d.%m.%Y"),
                "PermissionCreatingDateEnd": (
                    day(until) - timedelta(days=1)
                ).strftime("%d.%m.%Y"),
                "DataSource": "2",
                "RecordOnPageCount": PAGE_SIZE,
                "pageNum": int(cursor.split("/")[0]) if cursor else 1,
            }
        )
    )


def fetch_rki(url):
    """Отправить форму поиска и открыть нужную страницу этой выборки."""
    params = parse_qs(urlsplit(url).query)
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    with opener.open(RKI_URL, timeout=25) as response:
        form = html(response.read()).select_one("form#aspnetForm")
    if not form or not form.select_one("#ctl00_plate_bSeek"):
        raise ValueError("РКИ не вернул форму поиска")
    fields = form_fields(form)
    for name in ("PermissionCreatingDateStart", "PermissionCreatingDateEnd"):
        fields["ctl00$plate$txt" + name] = params[name][0]
    fields.update(
        {
            "ctl00$plate$ddlDataSource": "2",
            "ctl00$plate$txtRecordOnPageCount": str(PAGE_SIZE),
            "ctl00$plate$bSeek": "Найти",
        }
    )
    with opener.open(RKI_URL, urlencode(fields).encode(), timeout=35) as res:
        if params["pageNum"] == ["1"]:
            return res.read(), res.status
        action = res.geturl()
        form = html(res.read()).select_one("form#aspnetForm")
    if not action.startswith(RKI_URL + "?") or form is None:
        raise ValueError("РКИ не подтвердил поисковую сессию")
    # Сервер формирует следующую страницу в ответ на ASP.NET postback.
    # Один GET по адресу с номером страницы возвращает пустую форму.
    fields = form_fields(form)
    fields.update(
        {
            "__EVENTTARGET": "PagerButton",
            "__EVENTARGUMENT": params["pageNum"][0],
        }
    )
    with opener.open(action, urlencode(fields).encode(), timeout=35) as res:
        return res.read(), res.status


def form_fields(form):
    """Собрать данные формы для штатного перехода ASP.NET."""
    fields = {
        node["name"]: node.get("value", "")
        for node in form.select(
            'input[type="hidden"][name], input[type="text"][name]'
        )
    }
    for select in form.select("select[name]"):
        options = select.select("option[selected]")
        if options:
            fields[select["name"]] = options[0].get("value", "")
    return fields


def decode_rki(body, cursor):
    """Проверить число и позиции строк до публикации страницы."""
    soup = html(body)
    label = soup.select_one("#ctl00_plate_lrecn")
    count = label.get_text(strip=True) if label else ""
    match = re.fullmatch(r"Найдено:\s*(\d+)\s*запис\.", count)
    empty = soup.select_one("#ctl00_plate_lerr")
    if (
        not cursor
        and not label
        and empty
        and empty.get_text(strip=True) == "Данные не найдены"
        and not soup.select_one("#ctl00_plate_gr tr[onclick]")
    ):
        return [], None
    if not match:
        raise ValueError("РКИ не подтвердил количество результатов")
    total = int(match[1])
    page = int(cursor.split("/")[0]) if cursor else 1
    if cursor and "/" in cursor and total != int(cursor.split("/")[1]):
        raise ValueError("Количество РКИ изменилось. Повторите с --restart")
    offset = (page - 1) * PAGE_SIZE
    table = soup.select_one("#ctl00_plate_gr")
    if (
        total == 0
        and page == 1
        and not soup.select("#ctl00_plate_gr tr[onclick]")
    ):
        return [], None
    if table is None or offset >= total:
        raise ValueError("РКИ не вернул запрошенную страницу")
    headers = [c.get_text(strip=True) for c in table.select("th")]
    rows = []
    for tr in table.select("tr[onclick]"):
        link = re.fullmatch(r"go\('(" + DETAIL + r")'\);", tr["onclick"])
        cells = [
            c.get_text(" ", strip=True)
            for c in tr.find_all("td", recursive=False)
        ]
        if not link or len(cells) != len(headers):
            raise ValueError("Изменилась структура строки РКИ")
        row = dict(zip(headers, cells))
        if int(row["№ п/п"]) != offset + len(rows) + 1:
            raise ValueError("РКИ вернул другую страницу")
        rows.append((row, link[1], link[3].lower()))
    if len(rows) != min(PAGE_SIZE, total - offset):
        raise ValueError("Страница РКИ неполна")
    return rows, f"{page + 1}/{total}" if offset + len(rows) < total else None


def card_names(*names):
    """Взять пригодные названия без усечения длинной записи источника."""
    result = []
    for name in names:
        try:
            spelling = clean_name(name)
        except ValueError:
            continue
        if spelling not in result:
            result.append(spelling)
    return result


def rki_records(rows, start, until):
    """Индексировать выдачу разрешения и отдельный номер протокола."""
    for row, path, guid in rows:
        stamp = day(row["Дата создания РКИ"]).isoformat()
        if not start <= stamp < until:
            raise ValueError("РКИ вернул разрешение за пределами периода")
        name = row["Наименование ЛП"]
        names = card_names(name)
        if not names:
            names = card_names(name.partition("(")[0])
        number = row["Номер РКИ"]
        protocol = row["№ протокола"]
        yield dict(
            source=RKI,
            key="rki/" + guid,
            event_date=stamp,
            molecule=name or "Вещество не указано",
            type_label="Разрешение на КИ"
            + (" · " + row["Фаза КИ"] if row["Фаза КИ"] else ""),
            subtitle="РКИ №" + number,
            study_id=protocol or None,
            entities=[dict(kind="drug", role="intervention", name=names[0])]
            if names
            else [],
            links=[dict(title="Разрешение РКИ №" + number, url=BASE + path)],
        )


def archive_path(body):
    """Извлечь ссылку на опубликованный архив из кнопки ГРЛС."""
    match = re.search(
        r"go\('(" + ARCHIVE + r")'\)", unescape(body.decode("utf-8-sig"))
    )
    if not match:
        raise ValueError("ГРЛС не вернул ссылку на выгрузку")
    return match[1]


def grls_rows(body, start, until):
    """Отобрать датированные действия по РУ во всех листах статусов."""
    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError as error:
        raise ValueError("Для выгрузки ГРЛС установите openpyxl") from error
    try:
        with ZipFile(BytesIO(body)) as archive:
            books = [n for n in archive.namelist() if n.endswith(".xlsx")]
            if not books or not any(
                n.endswith("-Действующий.xlsx") for n in books
            ):
                raise ValueError("ГРЛС не вернул комплект таблиц")
            for name in books:
                with closing(
                    load_workbook(
                        BytesIO(archive.read(name)),
                        read_only=True,
                        data_only=True,
                    )
                ) as book:
                    yield from workbook_events(book.active, start, until)
    except (BadZipFile, ParseError, InvalidFileException, IndexError) as error:
        raise ValueError("Повреждена выгрузка ГРЛС") from error


def workbook_events(sheet, start, until):
    """Проверить заголовки и извлечь выдачу или аннулирование по своей дате."""
    rows = iter(sheet.values)
    for row in rows:
        if len(row) >= 10 and row[2] == "Номер регистрационного удостоверения":
            break
    else:
        raise ValueError("Не найдена таблица РУ в ГРЛС")
    if (
        row[3] != "Дата регистрации"
        or not str(row[5]).startswith("Дата аннулирования")
        or not str(row[8]).startswith("Торговое наименование")
        or not str(row[9]).startswith("Международное непатентованное")
    ):
        raise ValueError("Изменились заголовки выгрузки ГРЛС")
    for row in rows:
        number = str(row[2] or "").strip()
        if not any((row[3], row[5])) or number.upper().startswith("ФС-"):
            continue
        if not number:
            raise ValueError("В ГРЛС отсутствует номер удостоверения")
        for action, date_value in (
            ("registration", row[3]),
            ("cancellation", row[5]),
        ):
            if not date_value or date_value == "~":
                continue
            stamp = day(date_value).isoformat()
            if start <= stamp < until:
                yield number, action, stamp, row


def grls_records(page, start, until):
    """Свернуть повторяющиеся строки одного решения в одну запись."""
    if page is None:
        return
    events = defaultdict(set)
    for number, action, stamp, row in grls_rows(page, start, until):
        brand, inn = (str(v or "").strip() for v in (row[8], row[9]))
        names = tuple(n for n in (inn, brand) if n and n != "~")
        events[number, action, stamp].add(names)
    for (number, action, stamp), products in sorted(events.items()):
        entities = []
        for names in sorted(products):
            usable = card_names(*names)
            if usable:
                entities.append(
                    dict(
                        kind="drug",
                        name=usable[0],
                        role="listed",
                        aliases=usable[1:],
                    )
                )
        yield dict(
            source=GRLS,
            key=f"grls/{number}/{action}/{stamp}",
            event_date=stamp,
            subtitle=number,
            molecule=" / ".join(sorted({n[0] for n in products if n}))
            or "Вещество не указано",
            entities=entities,
            type_label=(
                "Регистрация препарата"
                if action == "registration"
                else "Аннулирование РУ"
            ),
            links=[dict(title="ГРЛС · " + number, url=GRLS_URL)],
        )
