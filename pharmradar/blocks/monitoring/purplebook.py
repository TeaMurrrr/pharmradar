"""Датированные одобрения биопрепаратов из официальных таблиц FDA."""

import json
import re
from contextlib import closing
from datetime import datetime, timedelta
from io import BytesIO
from urllib.parse import urlsplit
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from .records import day
from .russia import html

SOURCE = "Purple Book"
ADAPTER = "purplebook-xlsx-v1"
INDEX = "https://purplebooksearch.fda.gov/downloads"
FILE_HOST = "www.accessdata.fda.gov"
FILE_PATH = re.compile(
    r"/drugsatfda_docs/PurpleBook/(?P<year>\d{4})/[\w.%-]+\.xlsx", re.I
)
MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
RELEASE = re.compile(rf"({'|'.join(MONTHS)}) (\d{{4}})\b")
NOTE = (
    "Таблицы FDA Purple Book. Датированные первичные и дополнительные "
    "одобрения. Заявки и изменения без даты одобрения в срез не входят."
)
REQUIRED_COLUMNS = {
    "BLA Number",
    "Proper Name",
    "Proprietary Name",
    "Approval Date",
    "Submission Type",
    "Supplement Number",
}


def _file_year(url):
    parts = urlsplit(url)
    match = FILE_PATH.fullmatch(parts.path)
    if parts.scheme == "https" and parts.netloc == FILE_HOST and match:
        return match["year"]
    return None


def request_url(cursor):
    """Получить адрес оглавления или официального файла из курсора."""
    return INDEX if cursor is None else _queue(cursor)[0][1]


def _queue(cursor):
    files = json.loads(cursor)
    if (
        not isinstance(files, list)
        or not files
        or not all(
            isinstance(item, list)
            and len(item) == 2
            and isinstance(item[0], str)
            and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", item[0])
            and isinstance(item[1], str)
            and _file_year(item[1]) == item[0][:4]
            for item in files
        )
    ):
        raise ValueError("Неизвестный файл Purple Book")
    return files


def decode_page(body, cursor, start, until):
    """Выбрать архивные месяцы окна и последний полный снимок FDA."""
    if cursor is not None:
        (month, url), *pending = _queue(cursor)
        # Архивный файл проверяет месяц выпуска и предыдущий месяц:
        # действия появляются в выпуске с задержкой.
        if pending:
            first = day(month + "-01")
            previous = first - timedelta(days=1)
            after = (first + timedelta(days=32)).replace(day=1)
            start = max(start, previous.replace(day=1).isoformat())
            until = min(until, after.isoformat())
        page = (url, body, start, until)
    else:
        files = {}
        for anchor in html(body).select("a[href]"):
            href = anchor["href"]
            year = _file_year(href)
            if not year:
                continue
            stamp = RELEASE.match(anchor.parent.get_text(" ", strip=True))
            if stamp and stamp[2] == year:
                month = MONTHS.index(stamp[1]) + 1
                files[f"{year}-{month:02d}"] = href
        if not files:
            raise ValueError("В оглавлении Purple Book нет выгрузок XLSX")
        latest = max(files)
        # Последний снимок включает решения, внесённые задним числом.
        # Архив сохраняет решения, исчезнувшие из последнего выпуска.
        pending = [
            (month, files[month])
            for month in sorted(files)
            if start[:7] <= month <= until[:7] or month == latest
        ]
        page = None
    return page, json.dumps(pending) if pending else None


def _approval_date(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    stamp = str(value or "").strip()
    for fmt in ("%m/%d/%Y", "%B %d, %Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return datetime.strptime(stamp, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def records(page, _start, _until):
    """Собрать одобрения по BLA, виду подачи, номеру и дате действия."""
    if page is None:
        return
    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError as error:
        raise ValueError("Для Purple Book установите openpyxl") from error
    url, body, start, until = page
    try:
        book = load_workbook(BytesIO(body), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, ParseError) as error:
        raise ValueError("Purple Book вернула повреждённую таблицу") from error
    headings_found = False
    actions = {}
    with closing(book):
        for sheet in book:
            names = None
            for row in sheet.values:
                if "BLA Number" in row and "Approval Date" in row:
                    names = dict(zip(row, range(len(row))))
                    if REQUIRED_COLUMNS <= names.keys():
                        headings_found = True
                    else:
                        names = None
                elif names is not None:
                    _collect(row, names, actions, start, until)
    if not headings_found:
        raise ValueError("В таблице Purple Book не найдены поля одобрения")
    for (number, submission, sequence, stamp), drugs in actions.items():
        yield dict(
            key=f"purplebook/{number}/{submission}/{sequence}/{stamp}",
            source=SOURCE,
            molecule=" / ".join(sorted(drugs)),
            event_date=stamp,
            subtitle=number,
            type_label=(
                "Первичное одобрение · Purple Book"
                if submission == "ORIG"
                else "Дополнительное одобрение · Purple Book"
            ),
            aliases=sorted(set().union(*drugs.values())),
            entities=[
                dict(
                    kind="drug",
                    role="listed",
                    name=name,
                    aliases=sorted(brands),
                )
                for name, brands in sorted(drugs.items())
            ],
            links=[dict(title="Ежемесячная выгрузка FDA", url=url)],
        )


def _collect(row, columns, actions, start, until):
    # Ранние таблицы Excel опускают пустые ячейки в конце строки.
    def cell(name):
        index = columns[name]
        return row[index] if index < len(row) else None

    number = str(cell("BLA Number") or "").strip()
    if not re.fullmatch(r"[0-9]{1,6}", number):
        return
    stamp = _approval_date(cell("Approval Date"))
    if not stamp or not start <= stamp < until:
        return
    submission = str(cell("Submission Type") or "").strip().casefold()
    sequence = str(cell("Supplement Number") or "").strip()
    if submission == "original" and sequence in ("", "0", "000"):
        category, sequence = "ORIG", "initial"
    elif submission == "supplement" and sequence.isdecimal() and int(sequence):
        category, sequence = "SUPPL", str(int(sequence))
    else:
        return
    name = " ".join(str(cell("Proper Name") or "").split())
    if not name or not any(c.isalnum() for c in name):
        return
    brand = " ".join(str(cell("Proprietary Name") or "").split())
    brands = actions.setdefault(
        ("BLA" + number.zfill(6), category, sequence, stamp), {}
    ).setdefault(name, set())
    if any(c.isalnum() for c in brand) and brand.casefold() not in (
        "n/a",
        "none",
        "not applicable",
    ):
        brands.add(brand)


def match_drugsfda(db, record):
    """Указать тот же ключ при однозначном совпадении действия FDA."""
    _, number, submission, sequence, stamp = record["key"].split("/")
    # Purple Book не указывает порядковый номер первичной подачи FDA.
    filing = "*" if submission == "ORIG" else sequence
    matches = db.execute(
        """SELECT h.source_key FROM heads h
           JOIN versions v ON v.id=h.version_id
           WHERE h.country='US' AND h.kind='registration'
             AND h.source='Drugs@FDA' AND h.source_key GLOB ?
             AND json_extract(v.metadata, '$.type_label')='Одобрение FDA'
           LIMIT 2""",
        (f"{number}/{submission}/{filing}/{stamp}",),
    ).fetchall()
    if len(matches) == 1:
        record["event_ref"] = dict(source="Drugs@FDA", key=matches[0][0])
    return record


def settled_before(checked_day):
    """Оставить два последних месяца открытыми до следующего выпуска."""
    return (day(checked_day) - timedelta(days=62)).isoformat()
