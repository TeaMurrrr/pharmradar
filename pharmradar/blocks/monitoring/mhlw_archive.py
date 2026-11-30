"""Поиск датированных уведомлений в публичном архиве MHLW."""

import json
import re
from datetime import date
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from .publications import MHLW_BASE, mhlw_record
from .records import normalize
from .russia import html

ADAPTER = "mhlw-approval-archive-v1"
TITLE = "新医薬品として承認された医薬品について"
DOC_ID = re.compile(r"00t[a-z][0-9]{4}")
APPROVAL_NUMBER = re.compile(r"[0-9]{5}[A-Z]{3}[0-9]{5,8}")
DATE = re.compile(r"(令和|平成|昭和)(\d+|元)年(\d+)月(\d+)日")
NOTE = (
    "Публичный архив MHLW. Уведомления об одобрении новых препаратов, "
    "однозначно сопоставленные с таблицами PMDA."
)


def _search_url(number):
    return (
        MHLW_BASE
        + "/web/t_docsrch_keyword?"
        + urlencode(dict(keyword=TITLE, type=1, mode=0, page=number))
    )


def _doc_url(identifier):
    return (
        MHLW_BASE
        + "/web/t_doc?"
        + urlencode(dict(dataId=identifier, dataType=1, pageNo=1))
    )


def _items(cursor):
    queue = [0] if cursor is None else json.loads(cursor)
    if (
        not isinstance(queue, list)
        or not queue
        or not all(
            type(item) is int
            and 0 <= item <= 1000
            or isinstance(item, str)
            and DOC_ID.fullmatch(item)
            for item in queue
        )
    ):
        raise ValueError("Неверный адрес в архиве MHLW")
    return queue


def request_url(cursor):
    """Воспроизвести запрос публичной формы или открыть документ."""
    item = _items(cursor)[0]
    return _search_url(item) if isinstance(item, int) else _doc_url(item)


def _date(text):
    stamp = DATE.search("".join(normalize(text).split()))
    if stamp:
        era, year, month, day = stamp.groups()
        offset = {"令和": 2018, "平成": 1988, "昭和": 1925}[era]
        return date(
            offset + (1 if year == "元" else int(year)), int(month), int(day)
        ).isoformat()
    return None


def decode_page(body, cursor, start, until):
    """Поставить документы выбранного периода в очередь постранично."""
    item, *pending = _items(cursor)
    page = html(body)
    if isinstance(item, str):
        return (item, page), json.dumps(pending) if pending else None
    if not page.title or page.title.get_text(strip=True) != "結果一覧":
        raise ValueError("MHLW не вернул архивную выдачу")
    if not page.select(".kenmei_td"):
        raise ValueError("MHLW вернул пустую выдачу по известному заголовку")
    for cell in page.select(".kenmei_td"):
        anchor = cell.select_one("a[href]")
        stamp = cell.find_parent("tr").select_one(".date_td")
        if anchor is None or stamp is None:
            raise ValueError("В архивной выдаче MHLW нет полей документа")
        if not anchor.get_text(strip=True).lstrip("・").startswith(TITLE):
            continue
        published = _date(stamp.get_text(strip=True))
        if not published or not start <= published < until:
            continue
        href = urlsplit(urljoin(_search_url(item), anchor["href"]))
        if (href.scheme, href.netloc, href.path) != (
            "https",
            urlsplit(MHLW_BASE).netloc,
            "/web/t_doc_keyword",
        ):
            raise ValueError("Неизвестная страница документа MHLW")
        query = parse_qs(href.query)
        identifier = query.get("dataId", [""])[0]
        if not DOC_ID.fullmatch(identifier):
            raise ValueError("Неизвестный номер документа MHLW")
        pending.append(identifier)
    pending = list(dict.fromkeys(pending))
    if page.select_one('a[onclick="next()"]') is not None:
        pending.append(item + 1)
    return None, json.dumps(pending) if pending else None


def records(page, start, until):
    """Выделить номер, торговое название, дату и вид решения."""
    if page is None:
        return
    identifier, document = page
    title = document.title.get_text(strip=True) if document.title else ""
    stamp = _date(title)
    if TITLE not in title or not stamp:
        raise ValueError("MHLW вернул неизвестный документ из архива")
    if not start <= stamp < until:
        return
    seen = set()
    for row in document.select("table tr"):
        cells = row.find_all(("td", "th"), recursive=False)
        if len(cells) < 8:
            continue
        number = normalize(cells[1].get_text(strip=True)).upper()
        brand = cells[2].get_text(" ", strip=True)
        action = normalize(cells[7].get_text(strip=True))
        key = (number, action)
        if (
            not APPROVAL_NUMBER.fullmatch(number)
            or not brand
            or action not in ("承認", "一変")
            or key in seen
        ):
            continue
        seen.add(key)
        yield mhlw_record(
            identifier, number, brand, action, stamp, _doc_url(identifier)
        )
