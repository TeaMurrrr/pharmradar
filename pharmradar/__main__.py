"""Команды локального каталога для запуска через python3 -m pharmradar."""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from http.client import HTTPException
from pathlib import Path

from .blocks.identity.aliases import card_suggestions
from .blocks.identity.cards import (
    KINDS,
    add_aliases,
    ensure_card,
    get_card,
    list_cards,
)
from .blocks.monitoring.adapters import US_CRL, US_REGISTRATION
from .blocks.monitoring.catalog import (
    compare,
    coverage,
    observation_count,
    search,
)
from .blocks.monitoring.collection import sync
from .blocks.monitoring.mhlw_archive import ADAPTER as MHLW_ARCHIVE
from .blocks.monitoring.periods import exclusive_end
from .blocks.monitoring.repository import import_bundle, initialize
from .blocks.monitoring.russia import RU_REGISTRATION, RU_TRIALS
from .blocks.monitoring.sources import CT_SOURCES, SOURCES
from .blocks.workbench.console import coverage_text, search_text
from .blocks.workbench.web import serve
from .database import DEFAULT_DB, connect

SYNC_SOURCES = {
    **{code: item[-1] for code, item in CT_SOURCES.items()},
    "fda": US_REGISTRATION,
    "crl": US_CRL,
    "purplebook": SOURCES["purplebook"][-1],
    "rki": RU_TRIALS,
    "grls": RU_REGISTRATION,
    "pmda": SOURCES["pmda"][-1],
    "mhlw": SOURCES["mhlw"][-1],
    "mhlw-archive": MHLW_ARCHIVE,
    "nmpa": SOURCES["nmpa"][-1],
}


def _parse_args():
    """Связать команды оператора с параметрами прикладных блоков."""
    parser = argparse.ArgumentParser(
        description="Локальный каталог Фармрадара"
    )
    parser.add_argument(
        "--db", type=Path, default=DEFAULT_DB, help="путь к SQLite"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "init",
        help="создать каталог и загрузить исторический пример в пустую базу",
    )
    server = sub.add_parser("serve", help="открыть локальный поиск")
    server.add_argument("--port", type=int, default=8765)
    server.add_argument(
        "--no-auto-refresh",
        action="store_true",
        help="запустить сервер без фонового обновления каталога",
    )
    imp = sub.add_parser(
        "import", help="импортировать проверенный локальный JSON"
    )
    imp.add_argument("file", type=Path)
    collect = sub.add_parser(
        "sync", help="обновить локальную базу из официальных реестров"
    )
    collect.add_argument(
        "--source",
        choices=[*SYNC_SOURCES, "all"],
        default="all",
    )
    collect.add_argument(
        "--restart",
        action="store_true",
        help="начать новый проход с первой страницы",
    )
    collect.add_argument("--from", dest="since", required=True)
    end = collect.add_mutually_exclusive_group(required=True)
    end.add_argument("--to", help="последний день включительно, ДД/ММ/ГГГГ")
    end.add_argument("--until", help="правая граница окна, исключительно")
    report = sub.add_parser("coverage", help="показать покрытие потоков")
    diff = sub.add_parser(
        "diff", help="сравнить два опубликованных среза одного потока"
    )
    diff.add_argument("older", type=int)
    diff.add_argument("newer", type=int)
    find = sub.add_parser("search", help="искать в SQLite без сети")
    find.add_argument("query", nargs="?", default="")
    for field in ("country", "kind", "on", "since", "until"):
        find.add_argument("--" + field, default="")
    find.add_argument(
        "--to",
        dest="through",
        default="",
        help="последний день включительно, ДД/ММ/ГГГГ",
    )
    find.add_argument("--limit", type=int, default=50)
    find.add_argument("--offset", type=int, default=0)
    find.add_argument("--card", type=int, help="ID карточки в справочнике")
    cards = sub.add_parser("cards", help="открыть локальный справочник")
    cards.add_argument("kind", choices=KINDS)
    cards.add_argument("query", nargs="?", default="")
    cards.add_argument("--offset", type=int, default=0)
    create = sub.add_parser("add-card", help="добавить название в справочник")
    create.add_argument("kind", choices=KINDS)
    create.add_argument("name")
    proposals = sub.add_parser(
        "suggest-aliases", help="получить варианты написания названия"
    )
    proposals.add_argument("card", type=int)
    proposals.add_argument(
        "--qwen",
        action="store_true",
        help="запросить синонимы одного заболевания у Qwen",
    )
    accept = sub.add_parser("add-aliases", help="сохранить проверенные алиасы")
    accept.add_argument("card", type=int)
    accept.add_argument("aliases", nargs="+")
    for command in (find, report):
        command.add_argument(
            "--format",
            choices=("json", "text"),
            help="в терминале по умолчанию текст, при перенаправлении JSON",
        )
    return parser.parse_args()


def main():
    """Выполнить операцию блока и вернуть код завершения для оболочки."""
    args = _parse_args()
    try:
        if args.command in (
            "init",
            "serve",
            "import",
            "sync",
            "cards",
            "add-card",
            "suggest-aliases",
            "add-aliases",
        ):
            initialize(args.db, demo=args.command in ("init", "serve"))
        if args.command == "init":
            print(args.db)
            return 0
        if args.command == "serve":
            serve(args.db, args.port, auto_refresh=not args.no_auto_refresh)
            return 0
        if args.command in (
            "cards",
            "add-card",
            "suggest-aliases",
            "add-aliases",
        ):
            result = _card_command(args)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        with closing(
            connect(
                args.db, reader=args.command in ("search", "coverage", "diff")
            )
        ) as db:
            if args.command == "import":
                with db:
                    n = import_bundle(
                        db, args.file.read_bytes(), args.file.name
                    )
                print(f"Обработано записей: {n}")
            elif args.command == "sync":
                # Потоки публикуются независимо. Даже при ошибке одного
                # источника оператор получает результат второго.
                until = args.until
                if args.to:
                    until = exclusive_end(args.to)
                failed = False
                for source in (
                    SYNC_SOURCES.values()
                    if args.source == "all"
                    else [SYNC_SOURCES[args.source]]
                ):
                    try:
                        rid = sync(
                            db,
                            source,
                            args.since,
                            until,
                            restart=args.restart,
                        )
                        n = observation_count(db, rid)
                        print(
                            f"{source} · срез {rid} · записей {n}", flush=True
                        )
                    except (
                        OSError,
                        HTTPException,
                        RuntimeError,
                        ValueError,
                        KeyError,
                        TypeError,
                    ) as err:
                        print(f"{source} · {err}", file=sys.stderr, flush=True)
                        failed = True
                return int(failed)
            else:
                # Согласованный снимок нужен и при обращении через CLI:
                # параллельный sync может опубликовать данные между SELECT.
                db.execute("BEGIN")
                if args.command == "coverage":
                    result = coverage(db)
                elif args.command == "diff":
                    result = compare(db, args.older, args.newer)
                else:
                    filters = {
                        k: getattr(args, k)
                        for k in (
                            "country",
                            "kind",
                            "on",
                            "since",
                            "until",
                            "through",
                            "limit",
                            "offset",
                            "card",
                        )
                    }
                    result = search(db, q=args.query, **filters)
                output = getattr(args, "format", None)
                if args.command != "diff" and (
                    output == "text" or (not output and sys.stdout.isatty())
                ):
                    render = (
                        coverage_text
                        if args.command == "coverage"
                        else search_text
                    )
                    print(render(result))
                else:
                    print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OverflowError, OSError, sqlite3.Error) as err:
        print(f"Ошибка: {err}", file=sys.stderr)
        return 1
    return 0


def _card_command(args):
    """Провести локальное чтение, запись или отдельный запрос к Qwen."""
    write = args.command in ("add-card", "add-aliases")
    with closing(connect(args.db, reader=not write)) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if args.command == "cards":
            return list_cards(db, args.kind, args.query, offset=args.offset)
        if args.command == "add-card":
            return get_card(db, ensure_card(db, args.kind, args.name))
        if args.command == "add-aliases":
            add_aliases(db, args.card, args.aliases)
            return get_card(db, args.card)
        card = get_card(db, args.card)
        if card is None:
            raise ValueError("Карточка не найдена")
    aliases = card_suggestions(card, "qwen" if args.qwen else "local")
    return {"card": card, "aliases": aliases}


if __name__ == "__main__":
    raise SystemExit(main())
