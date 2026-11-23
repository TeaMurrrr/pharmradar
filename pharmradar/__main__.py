"""python3 -m pharmradar --help"""
import argparse
from contextlib import closing
from http.client import HTTPException
import json
from pathlib import Path
import sqlite3
import sys

from .collect import US_TRIALS, US_REGISTRATION, sync
from .store import DEFAULT_DB, compare, connect, coverage, import_bundle, initialize, search
from .web import serve

def main():
    parser = argparse.ArgumentParser(description="Локальный каталог Фармрадара")
    parser.add_argument("--db",type=Path,default=DEFAULT_DB,help="путь к SQLite")
    sub = parser.add_subparsers(dest="command",required=True)
    sub.add_parser("init",help="создать каталог и загрузить исторический пример в пустую базу")
    server = sub.add_parser("serve",help="открыть локальный поиск")
    server.add_argument("--port",type=int,default=8765)
    imp = sub.add_parser("import",help="импортировать проверенный локальный JSON")
    imp.add_argument("file",type=Path)
    collect = sub.add_parser("sync",help="обновить локальную базу из официальных API США")
    collect.add_argument("--source",choices=["ctgov","fda","all"],default="all")
    collect.add_argument("--restart",action="store_true",help="начать новый проход с первой страницы")
    collect.add_argument("--from",dest="since",required=True)
    collect.add_argument("--until",required=True,help="конец периода, исключительно")
    sub.add_parser("coverage",help="показать покрытие шести потоков")
    diff = sub.add_parser("diff",help="сравнить два опубликованных среза одного потока")
    diff.add_argument("older",type=int)
    diff.add_argument("newer",type=int)
    find = sub.add_parser("search",help="искать в SQLite без сети")
    find.add_argument("query",nargs="?",default="")
    for field in ("country","kind","on","since","until"):
        find.add_argument("--"+field,default="")
    find.add_argument("--limit",type=int,default=50)
    find.add_argument("--offset",type=int,default=0)
    args = parser.parse_args()
    try:
        if args.command in ("init","serve","import","sync"):
            initialize(args.db,demo=args.command in ("init","serve"))
        if args.command=="init":
            print(args.db)
            return 0
        if args.command=="serve":
            serve(args.db,args.port)
            return 0
        with closing(connect(args.db,reader=args.command in ("search","coverage","diff"))) as db:
            if args.command=="import":
                with db:
                    n = import_bundle(db,args.file.read_bytes(),args.file.name)
                print(f"Обработано записей: {n}")
            elif args.command=="sync":
                sources = {"ctgov":US_TRIALS,"fda":US_REGISTRATION}
                failed = False
                for source in (sources.values() if args.source=="all" else [sources[args.source]]):
                    try:
                        rid = sync(db,source,args.since,args.until,restart=args.restart)
                        n = db.execute("SELECT count(DISTINCT version_id) FROM observations WHERE run_id=?",(rid,)).fetchone()[0]
                        print(f"{source} · срез {rid} · записей {n}",flush=True)
                    except (OSError,HTTPException,RuntimeError,ValueError,KeyError,TypeError) as err:
                        print(f"{source} · {err}",file=sys.stderr,flush=True)
                        failed = True
                return int(failed)
            else:
                db.execute("BEGIN")
                if args.command=="coverage":
                    result = coverage(db)
                elif args.command=="diff":
                    result = compare(db,args.older,args.newer)
                else:
                    filters = {k:getattr(args,k) for k in ("country","kind","on","since","until","limit","offset")}
                    result = search(db,q=args.query,**filters)
                print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,OSError,sqlite3.Error) as err:
        print(f"Ошибка: {err}",file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":
    raise SystemExit(main())
