"""Локальный поиск, догрузка периода и фоновое обновление каталога."""

import json
import re
import sqlite3
import sys
from contextlib import closing
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Lock, Thread
from urllib.parse import parse_qs, urlsplit

from pharmradar.blocks.cohorts.estimation import estimation_rows
from pharmradar.blocks.evidence.dossier_summary import summarize_cohorts
from pharmradar.blocks.identity.aliases import (
    card_suggestions,
    propose_aliases,
)
from pharmradar.blocks.identity.cards import (
    add_aliases,
    ensure_card,
    get_card,
    list_cards,
)
from pharmradar.blocks.identity.indications import drug_indications
from pharmradar.blocks.monitoring.catalog import (
    alias_query_subject,
    coverage,
    report_locator,
    search,
)
from pharmradar.blocks.monitoring.periods import load_period, refresh_catalog
from pharmradar.blocks.monitoring.repository import import_bundle
from pharmradar.blocks.monitoring.sources import source_overview
from pharmradar.database import ROOT, connect

from .candidate_selection import select_candidates
from .dossier import build_dossier, dossier_inputs, dossier_sources
from .excel_dossier import excel_dossier
from .reports import load_report, load_trial_context, summarize_report
from .word_dossier import word_dossier

STATIC = ROOT / "frontend" / "dist"
REFRESH_INTERVAL = 24 * 60 * 60


class Handler(BaseHTTPRequestHandler):
    """Обслуживать файлы интерфейса, поиск, журнал и отчёты по запросу."""

    def send_body(self, body, mime, status=200, attachment=None):
        """Отправить готовые байты карточки, JSON или скачиваемого файла."""
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if attachment:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{attachment}"'
            )
        self.end_headers()
        self.wfile.write(body)

    def json(self, data, status=200):
        """Сериализовать русскоязычный ответ API в UTF-8."""
        self.send_body(
            json.dumps(data, ensure_ascii=False).encode(),
            "application/json; charset=utf-8",
            status,
        )

    def stream_dossier(self, card_id, params):
        """Передавать этапы и итог в одном потоке без хранения отчёта."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def emit(event):
            self.wfile.write(
                (json.dumps(event, ensure_ascii=False) + "\n").encode()
            )
            self.wfile.flush()

        def progress(message):
            emit({"type": "progress", "message": message})

        try:
            if params.keys() - {
                "since",
                "through",
                "disease_query",
                "indication_id",
            }:
                raise ValueError("Неизвестный параметр досье")
            progress("Поиск событий выбранного периода")
            with closing(connect(self.server.db_path, reader=True)) as db:
                db.execute("BEGIN")
                require_drug(db, card_id)
                inputs = dossier_inputs(
                    db,
                    card_id,
                    params.get("since", ""),
                    params.get("through", ""),
                    disease_query=params.get("disease_query", ""),
                    indication_id=params.get("indication_id"),
                    progress=progress,
                )
            result = build_dossier(
                inputs,
                load_report,
                trial_loader=load_trial_context,
                summarizer=lambda dossier: summarize_cohorts(
                    dossier, progress=progress
                ),
                selector=lambda scope, reports: select_candidates(
                    scope,
                    reports,
                    self.server.db_path,
                    load_report,
                    load_trial_context,
                    progress=progress,
                ),
                progress=progress,
            )
            emit({"type": "result", "data": result})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError, ValueError, KeyError, TypeError, HTTPException):
            emit(
                {
                    "type": "error",
                    "message": (
                        "Не удалось завершить сборку досье. Повторите запрос."
                    ),
                }
            )

    def do_POST(self):
        """Обработать действия локального интерфейса с записью или сетью."""
        operation = re.fullmatch(
            r"/api/cards/([0-9]{1,18})/(suggest|aliases|dossier)", self.path
        )
        summary = re.fullmatch(
            r"/api/records/([0-9]{1,18})/summary", self.path
        )
        if (
            self.path
            not in (
                "/api/period",
                "/api/import",
                "/api/cards",
                "/api/search/aliases",
                "/api/dossier/export",
                "/api/dossier/export.xlsx",
                "/api/cohort/estimate",
            )
            and not summary
            and not operation
        ):
            return self.json({"error": "Команда не найдена"}, 404)
        # Только локальная страница может инициировать запись, сбор
        # из реестров и обращения к модели.
        host = self.headers.get("Host", "")
        allowed = {
            f"{name}:{self.server.server_port}"
            for name in ("localhost", "127.0.0.1")
        }
        if (
            host not in allowed
            or self.headers.get("Origin") != "http://" + host
        ):
            return self.json({"error": "Нужна локальная страница"}, 403)
        if self.headers.get_content_type() != "application/json":
            return self.json({"error": "Ожидается JSON"}, 415)
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = (
                5_000_000
                if self.path
                in (
                    "/api/import",
                    "/api/dossier/export",
                    "/api/dossier/export.xlsx",
                )
                else 16_384
            )
            if not 0 < size <= limit:
                raise ValueError("Некорректный размер запроса")
            body = self.rfile.read(size)
            if self.path == "/api/import":
                return self.import_metadata(body)
            params = json.loads(body)
            if self.path == "/api/cohort/estimate":
                return self.json({"rows": estimation_rows(params)})
            if self.path == "/api/dossier/export.xlsx":
                return self.send_body(
                    excel_dossier(params),
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet",
                    attachment="pharmradar-dossier.xlsx",
                )
            if self.path == "/api/dossier/export":
                return self.send_body(
                    word_dossier(params),
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document",
                    attachment="pharmradar-dossier.docx",
                )
            if self.path == "/api/search/aliases":
                return self.search_aliases(params)
            if (
                operation
                and operation[2] == "dossier"
                and self.headers.get("Accept") == "application/x-ndjson"
            ):
                return self.stream_dossier(int(operation[1]), params)
            if operation and operation[2] == "dossier":
                if params.keys() - {
                    "since",
                    "through",
                    "disease_query",
                    "indication_id",
                }:
                    raise ValueError("Неизвестный параметр досье")
                with closing(connect(self.server.db_path, reader=True)) as db:
                    db.execute("BEGIN")
                    require_drug(db, int(operation[1]))
                    inputs = dossier_inputs(
                        db,
                        int(operation[1]),
                        params.get("since", ""),
                        params.get("through", ""),
                        disease_query=params.get("disease_query", ""),
                        indication_id=params.get("indication_id"),
                    )
                return self.json(
                    build_dossier(
                        inputs,
                        load_report,
                        trial_loader=load_trial_context,
                        summarizer=summarize_cohorts,
                        selector=lambda scope, reports: select_candidates(
                            scope,
                            reports,
                            self.server.db_path,
                            load_report,
                            load_trial_context,
                        ),
                    )
                )
            if summary:
                if params != {}:
                    raise ValueError("Ожидается запрос по одному событию")
                with closing(connect(self.server.db_path, reader=True)) as db:
                    record = report_locator(db, int(summary[1]))
                if not record:
                    return self.json({"error": "Запись не найдена"}, 404)
                try:
                    report = load_report(record)
                except (
                    OSError,
                    HTTPException,
                    ValueError,
                    KeyError,
                    TypeError,
                ):
                    return self.json(
                        {"error": "Материал источника недоступен"}, 502
                    )
                return self.json(summarize_report(record, report))
            if self.path == "/api/cards" or operation:
                return self.update_card(params, operation)
            if not isinstance(params, dict) or params.keys() - {
                "since",
                "through",
                "kind",
                "country",
            }:
                raise ValueError("Неверные параметры периода")
            if not self.server.period_lock.acquire(blocking=False):
                return self.json({"error": "Догрузка уже выполняется"}, 409)
            try:
                with closing(connect(self.server.db_path)) as db:
                    result = load_period(
                        db,
                        params.get("since"),
                        params.get("through"),
                        params.get("kind", ""),
                        country=params.get("country", ""),
                    )
            finally:
                self.server.period_lock.release()
            self.json(result)
        except (ValueError, TypeError) as error:
            self.json({"error": str(error)}, 400)
        except sqlite3.Error:
            self.json({"error": "Локальная база недоступна"}, 503)

    def search_aliases(self, params):
        """Получить варианты названия независимо от локальных совпадений."""
        if not isinstance(params, dict) or params.keys() != {"q"}:
            raise ValueError("Укажите название для поиска алиасов")
        subject = alias_query_subject(params["q"])
        if not subject:
            return self.json({"aliases": [], "queried": False})
        try:
            aliases = propose_aliases(
                {"kind": "поисковое название", "name": subject, "aliases": []}
            )
        except ValueError as error:
            return self.json({"error": str(error)}, 502)
        return self.json({"aliases": aliases, "queried": True})

    def update_card(self, params, operation):
        """Создать карточку, запросить варианты или сохранить выбранные."""
        if not isinstance(params, dict):
            raise ValueError("Ожидается объект")
        if not operation:
            if params.keys() != {"kind", "name"}:
                raise ValueError("Укажите тип и название карточки")
            with closing(connect(self.server.db_path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                card = get_card(
                    db, ensure_card(db, params["kind"], params["name"])
                )
            return self.json(card)
        card_id = int(operation[1])
        if operation[2] == "aliases":
            aliases = params.get("aliases")
            if not isinstance(aliases, list) or not 1 <= len(aliases) <= 24:
                raise ValueError("Укажите от 1 до 24 алиасов")
            with closing(connect(self.server.db_path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                add_aliases(db, card_id, aliases)
                card = get_card(db, card_id)
            return self.json(card)
        with closing(connect(self.server.db_path, reader=True)) as db:
            card = get_card(db, card_id)
        if card is None:
            return self.json({"error": "Карточка не найдена"}, 404)
        if params.keys() - {"mode"}:
            raise ValueError("Неизвестные параметры подбора алиасов")
        aliases = card_suggestions(card, params.get("mode", "local"))
        return self.json({"aliases": aliases})

    def import_metadata(self, body):
        """Атомарно опубликовать поисковые поля разрешённой выгрузки."""
        with closing(connect(self.server.db_path)) as db, db:
            count = import_bundle(db, body, "browser.json")
        return self.json({"records": count})

    def do_GET(self):
        """Открыть снимок локальной базы на время одного GET-запроса."""
        path = urlsplit(self.path)
        try:
            if path.path in ("/", "/index.html"):
                # Файл интерфейса в UTF-8 независимо от кодировки Windows.
                html = (STATIC / "index.html").read_text(encoding="utf-8")
                # При работе с SQLite не отправляем даже шаблон учебного
                # выпуска. Выдача строится только из результата локального API.
                before, tail = html.split("<!-- historical cards -->", 1)
                _, after = tail.split("<!-- end historical cards -->", 1)
                html = (before + after).replace(
                    '<html lang="ru">', '<html lang="ru" data-store="sqlite">'
                )
                return self.send_body(
                    html.encode(), "text/html; charset=utf-8"
                )
            if path.path in (
                "/search.js",
                "/period.js",
                "/cards.js",
                "/styles.css",
            ):
                mime = (
                    "text/javascript"
                    if path.path.endswith(".js")
                    else "text/css"
                )
                return self.send_body(
                    (STATIC / path.path[1:]).read_bytes(),
                    mime + "; charset=utf-8",
                )
            report = re.fullmatch(
                r"/api/records/([0-9]{1,18})/report", path.path
            )
            if report:
                # Освобождаем SQLite до сетевого запроса. База передаёт
                # только ключ; текст ответа живёт до конца HTTP-запроса.
                with closing(connect(self.server.db_path, reader=True)) as db:
                    locator = report_locator(db, int(report[1]))
                if locator is None:
                    return self.json({"error": "Запись не найдена"}, 404)
                try:
                    result = load_report(locator)
                except (
                    OSError,
                    HTTPException,
                    ValueError,
                    KeyError,
                    TypeError,
                ):
                    return self.json(
                        {
                            "error": "Отчёт источника сейчас недоступен. "
                            "Можно открыть первоисточник или повторить запрос."
                        },
                        502,
                    )
                return self.json(result)
            if path.path.startswith("/archive/"):
                return self.json(
                    {"error": "Оригинал доступен у источника"}, 410
                )
            # У потока HTTP своё соединение. Транзакция чтения удерживает
            # один снимок, пока SQL получает количество и страницу выдачи.
            with closing(connect(self.server.db_path, reader=True)) as db:
                db.execute("BEGIN")
                dossier = re.fullmatch(
                    r"/api/cards/([0-9]{1,18})/dossier-sources", path.path
                )
                if dossier:
                    params = parse_qs(path.query, max_num_fields=3)
                    return self.json(
                        dossier_sources(
                            db,
                            int(dossier[1]),
                            params.get("since", [""])[-1],
                            params.get("through", [""])[-1],
                            int(params.get("offset", ["0"])[-1]),
                        )
                    )
                if path.path == "/api/cards":
                    params = parse_qs(path.query, max_num_fields=4)
                    return self.json(
                        list_cards(
                            db,
                            params.get("kind", ["drug"])[-1],
                            params.get("q", [""])[-1],
                            offset=int(params.get("offset", ["0"])[-1]),
                        )
                    )
                indications = re.fullmatch(
                    r"/api/cards/([0-9]{1,18})/indications", path.path
                )
                if indications:
                    return self.json(drug_indications(db, int(indications[1])))
                card = re.fullmatch(r"/api/cards/([0-9]{1,18})", path.path)
                if card:
                    result = get_card(db, int(card[1]))
                    if result is None:
                        return self.json({"error": "Карточка не найдена"}, 404)
                    return self.json(result)
                if path.path == "/api/search":
                    values = parse_qs(path.query, max_num_fields=24)
                    aliases = values.pop("alias", [])
                    params = {k: v[-1] for k, v in values.items()}
                    if params.keys() - {
                        "q",
                        "country",
                        "kind",
                        "on",
                        "since",
                        "until",
                        "through",
                        "limit",
                        "offset",
                        "card",
                    }:
                        raise ValueError("Неизвестный параметр поиска")
                    for key in ("limit", "offset", "card"):
                        if key in params:
                            params[key] = int(params[key])
                    return self.json(search(db, **params, aliases=aliases))
                if path.path == "/api/sources":
                    return self.json(source_overview(db))
                if path.path == "/api/coverage":
                    return self.json(coverage(db))
            self.json({"error": "Запись не найдена"}, 404)
        except (ValueError, OverflowError) as e:
            self.json({"error": str(e)}, 400)
        except sqlite3.Error:
            self.json({"error": "Локальная база недоступна"}, 503)


def refresh_in_background(db_path, period_lock, stopped):
    """Обновить каталог при запуске и повторять сбор раз в сутки."""
    while not stopped.is_set():
        with period_lock:
            if stopped.is_set():
                return
            try:
                with closing(connect(db_path)) as db:
                    result = refresh_catalog(db)
                print(
                    f"Обновление каталога · срезов {len(result['runs'])} · "
                    f"записей {result['records']} · "
                    f"ошибок {len(result['errors'])}",
                    flush=True,
                )
            except sqlite3.Error as error:
                print(f"Обновление каталога · {error}", file=sys.stderr)
        stopped.wait(REFRESH_INTERVAL)


def serve(db_path, port, *, auto_refresh=True):
    """Открыть локальный каталог и при необходимости включить фоновый сбор."""
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.db_path = db_path
        server.period_lock = Lock()
        print(
            f"Фармрадар · http://127.0.0.1:{server.server_port}/ · {db_path}",
            flush=True,
        )
        stopped = Event()
        if auto_refresh:
            Thread(
                target=refresh_in_background,
                args=(db_path, server.period_lock, stopped),
                daemon=True,
            ).start()
        try:
            server.serve_forever()
        finally:
            stopped.set()


def require_drug(db, card_id):
    """Ограничить публичную сборку досье конкретным препаратом."""
    card = get_card(db, card_id)
    if not card or card.get("kind") != "drug":
        raise ValueError("Досье создаётся только по препарату")
