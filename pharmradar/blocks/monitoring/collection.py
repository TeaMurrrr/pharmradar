"""Сетевые повторы, контрольные точки и атомарная публикация среза."""

import json
import time
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from . import mhlw_archive, publications, purplebook, russia
from .adapters import (
    ADAPTERS,
    CT_TRIAL_COUNTRIES,
    PARSERS,
    REGIONAL_TRIALS,
    TRIAL_PAGE_SIZE,
    US_CRL,
    decode_page,
    request_url,
)
from .records import day, record_data
from .repository import new_run, now, observe, save_page
from .sources import ADAPTER_COUNTRIES


def fetch(url):
    """Загрузить страницу с ограниченными повторами временных ошибок."""
    accept = "application/json"
    if url == purplebook.INDEX or url.startswith(
        f"https://{purplebook.FILE_HOST}/drugsatfda_docs/PurpleBook/"
    ):
        # FDA отвечает 406, если запросить JSON у оглавления или XLSX.
        accept = "*/*"
    request = Request(
        url,
        headers={"Accept": accept, "User-Agent": "Pharmradar/0.1"},
    )
    for attempt in range(3):
        delay = 2**attempt
        try:
            if url.startswith(russia.RKI_URL + "?"):
                return russia.fetch_rki(url)
            with urlopen(request, timeout=25) as response:
                return response.read(), response.status
        except HTTPError as exc:
            # openFDA обозначает пустую выборку особым телом ответа 404.
            # Сохраняем оригинал такого ответа как свидетельство проверки.
            if exc.code == 404 and url.startswith("https://api.fda.gov/"):
                body = exc.read()
                if (
                    json.loads(body)
                    .get("error", {})
                    .get("message", "")
                    .lower()
                    == "no matches found!"
                ):
                    return body, 404
            if (exc.code != 429 and exc.code < 500) or attempt == 2:
                raise
            # Retry-After бывает числом секунд или датой HTTP.
            # Длинное ожидание переносим на следующий запуск оператора.
            retry = exc.headers.get("Retry-After")
            if retry:
                try:
                    delay = (
                        int(retry)
                        if retry.isdigit()
                        else parsedate_to_datetime(retry).timestamp()
                        - time.time()
                    )
                except (ValueError, TypeError, OverflowError):
                    pass
                if delay > 60:
                    raise RuntimeError(
                        f"Источник запросил повтор через {int(delay)} с"
                    ) from exc
        except (URLError, OSError, HTTPException):
            if attempt == 2:
                raise
        time.sleep(max(0, delay))


def sync(db, adapter, start, until, downloader=fetch, *, restart=False):
    """Сохранить страницы, затем опубликовать весь проверенный срез.

    Во время сетевого запроса соединение не держит блокировку записи.
    Короткие транзакции фиксируют курсор, заключительная транзакция
    одновременно меняет поисковый индекс и статус среза.
    """
    start, until = day(start).isoformat(), day(until).isoformat()
    if start >= until:
        raise ValueError("Конец периода должен быть позже начала")
    kind = ADAPTERS[adapter]
    scope = f"{start}/{until}"
    # Для возобновления нужны та же версия адаптера и те же границы.
    # Завершённому проходу соответствует собственный неизменяемый срез.
    with db:
        db.execute("BEGIN IMMEDIATE")
        run = db.execute(
            """SELECT * FROM runs WHERE adapter=? AND scope=?
               ORDER BY id DESC LIMIT 1""",
            (adapter, scope),
        ).fetchone()
        if (
            not restart
            and run
            and run["status"] in ("unavailable", "interrupted", "running")
        ):
            rid = run["id"]
            db.execute(
                "UPDATE runs SET status='running',finished=NULL,note='' "
                "WHERE id=?",
                (rid,),
            )
        else:
            rid = new_run(db, ADAPTER_COUNTRIES[adapter], kind, adapter, scope)
        run = db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    seq, cursor = run["last_page"], run["cursor"]
    parse = PARSERS[adapter]
    try:
        trial_size = TRIAL_PAGE_SIZE
        if adapter in CT_TRIAL_COUNTRIES and seq and cursor is not None:
            # pageToken действителен для параметров исходной страницы.
            # Продолжаем старые срезы с прежним размером страницы.
            previous = db.execute(
                "SELECT request FROM pages WHERE run_id=? AND seq=?",
                (rid, seq),
            ).fetchone()["request"]
            trial_size = int(parse_qs(urlsplit(previous).query)["pageSize"][0])
        while seq == 0 or cursor is not None:
            url = request_url(
                adapter, start, until, cursor, trial_size=trial_size
            )
            body, code = downloader(url)
            page, next_cursor = decode_page(
                adapter, body, code, cursor, start=start, until=until
            )
            # Если изменилась структура ответа, следующий запуск
            # должен снова получить проблемную страницу с тем же курсором.
            records = [record_data(r) for r in parse(page, start, until)]
            if next_cursor == cursor and next_cursor is not None:
                raise ValueError("Источник повторил маркер страницы")
            with db:
                db.execute("BEGIN IMMEDIATE")
                # Пока выполнялся HTTP-запрос, другой процесс мог
                # продвинуть курсор. Повторно сверяем его под блокировкой.
                current = db.execute(
                    "SELECT * FROM runs WHERE id=?", (rid,)
                ).fetchone()
                if (
                    current["status"] != "running"
                    or current["last_page"] != seq
                ):
                    raise RuntimeError(
                        "Этот сбор уже продолжил другой процесс"
                    )
                if db.execute(
                    "SELECT 1 FROM pages WHERE run_id=? AND request=?",
                    (rid, url),
                ).fetchone():
                    raise ValueError("Источник зациклил пагинацию")
                save_page(db, rid, seq + 1, body, url, code, next_cursor)
                db.executemany(
                    "INSERT INTO staged VALUES(?,?,?,?)",
                    (
                        (
                            rid,
                            seq + 1,
                            i,
                            json.dumps(record, ensure_ascii=False),
                        )
                        for i, record in enumerate(records)
                    ),
                )
            seq, cursor = seq + 1, next_cursor
        with db:
            db.execute("BEGIN IMMEDIATE")
            run = db.execute(
                "SELECT * FROM runs WHERE id=?", (rid,)
            ).fetchone()
            if run["status"] in ("complete", "partial"):
                return rid
            for entry in db.execute(
                "SELECT seq,metadata FROM staged WHERE run_id=? "
                "ORDER BY seq,position",
                (rid,),
            ):
                record = json.loads(entry["metadata"])
                if adapter in (
                    publications.MHLW_NOTICES,
                    mhlw_archive.ADAPTER,
                ):
                    record = publications.match_mhlw(db, record)
                if adapter == purplebook.ADAPTER:
                    record = purplebook.match_drugsfda(db, record)
                if record is not None:
                    observe(db, run, entry["seq"], record)
            db.execute("DELETE FROM staged WHERE run_id=?", (rid,))
            note = (
                "Обновления протоколов с центром в выбранной стране, "
                "лекарственными/биологическими вмешательствами "
                "и ранней, неуказанной или неприменимой фазой."
                if adapter in CT_TRIAL_COUNTRIES
                else "Действия в Drugs@FDA по дате статуса заявки. "
                "Purple Book отдельно."
            )
            if adapter == russia.RU_TRIALS:
                note = "Разрешения Минздрава по дате создания РКИ, все фазы."
            if adapter in REGIONAL_TRIALS:
                note = (
                    "Протоколы ClinicalTrials.gov всех фаз с центром в стране "
                    "и лекарственным или биологическим вмешательством. Номера "
                    "других реестров берутся из полей протокола при наличии."
                )
            if adapter == russia.RU_REGISTRATION:
                note = (
                    "Регистрация и аннулирование РУ по датам в выгрузке ГРЛС."
                )
            if adapter == US_CRL:
                note = "Публичные письма FDA по дате подписания."
            status = "complete"
            if adapter in publications.NOTES:
                # Проверена публикационная выборка. Полный национальный
                # реестр содержит и решения, которых в этих списках нет.
                note = publications.NOTES[adapter]
                status = "partial"
            if adapter == purplebook.ADAPTER:
                note, status = purplebook.NOTE, "partial"
            if adapter == mhlw_archive.ADAPTER:
                note, status = mhlw_archive.NOTE, "partial"
            db.execute(
                "UPDATE runs SET status=?,note=?,finished=? WHERE id=?",
                (status, note, now(), rid),
            )
        return rid
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        HTTPException,
        RuntimeError,
    ) as err:
        # Отмечаем ошибку только на своей контрольной точке. Если другой
        # процесс продвинулся, его состояние остаётся актуальным.
        with db:
            db.execute(
                """UPDATE runs SET status=?,finished=?,note=?
                   WHERE id=? AND status='running' AND last_page=?""",
                (
                    "interrupted" if seq else "unavailable",
                    now(),
                    str(err),
                    rid,
                    seq,
                ),
            )
        raise
