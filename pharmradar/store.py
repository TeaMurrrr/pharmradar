"""Local source archive, publication journal and indexed catalogue."""
from contextlib import closing
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "local-data" / "pharmradar.sqlite3"
COUNTRIES = {"US": "США", "JP": "Япония", "CN": "Китай"}
KINDS = {"trial": "клиническое исследование КИ", "registration": "регистрация регистрация препарата"}
DEMO = ROOT / "examples" / "monitoring-june-2025.json"
DATE_TOKEN = re.compile(r"(?<!\w)(\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4})(?!\w)")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
 id INTEGER PRIMARY KEY, country TEXT NOT NULL, kind TEXT NOT NULL, adapter TEXT NOT NULL,
 scope TEXT NOT NULL, started TEXT NOT NULL, finished TEXT, status TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT '', cursor TEXT, last_page INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS blobs (sha TEXT PRIMARY KEY, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS pages (
 run_id INTEGER NOT NULL REFERENCES runs, seq INTEGER NOT NULL, sha TEXT NOT NULL REFERENCES blobs,
 request TEXT NOT NULL, retrieved TEXT NOT NULL, http_status INTEGER, PRIMARY KEY(run_id, seq)
);
CREATE TABLE IF NOT EXISTS versions (
 id INTEGER PRIMARY KEY, country TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
 source_key TEXT NOT NULL, fingerprint TEXT NOT NULL, molecule TEXT NOT NULL, study_id TEXT,
 display_date TEXT, payload TEXT NOT NULL,
 UNIQUE(country, kind, source, source_key, fingerprint)
);
CREATE INDEX IF NOT EXISTS by_study ON versions(study_id);
CREATE INDEX IF NOT EXISTS by_date ON versions(display_date DESC, id DESC);
CREATE INDEX IF NOT EXISTS by_kind ON versions(kind, country, display_date);
CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(text, tokenize='unicode61', prefix='2 3 4');
CREATE TABLE IF NOT EXISTS observations (
 run_id INTEGER NOT NULL, seq INTEGER NOT NULL, version_id INTEGER NOT NULL REFERENCES versions,
 PRIMARY KEY(run_id, seq, version_id), FOREIGN KEY(run_id,seq) REFERENCES pages
);
CREATE TABLE IF NOT EXISTS heads (
 country TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL, source_key TEXT NOT NULL,
 version_id INTEGER NOT NULL UNIQUE REFERENCES versions, run_id INTEGER NOT NULL, seq INTEGER NOT NULL,
 PRIMARY KEY(country,kind,source,source_key), FOREIGN KEY(run_id,seq) REFERENCES pages
);
"""

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def connect(path, *, reader=False):
    uri = Path(path).resolve().as_uri() + ("?mode=ro" if reader else "")
    db = sqlite3.connect(uri, uri=True, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

def initialize(path, *, demo=False):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        if demo:
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM runs LIMIT 1").fetchone():
                    import_bundle(db, DEMO.read_bytes(), DEMO.name)

def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")

def day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Ожидается дата ГГГГ-ММ-ДД")
    return date.fromisoformat(value)

def required(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Не заполнено поле {key}")
    return value.strip()

def stream_keys(stream):
    country, kind = stream.get("country"), stream.get("kind")
    if country not in COUNTRIES or kind not in KINDS:
        raise ValueError("Неизвестная страна или тип записи")
    return country, kind

def record_data(raw):
    if not isinstance(raw, dict):
        raise ValueError("Запись должна быть объектом")
    data = {k: required(raw, k) for k in ("key","source","molecule","type_label","summary")}
    for k in ("published","event_date"):
        value = raw.get(k)
        data[k] = day(value).isoformat() if value is not None else None
    for k in ("subtitle","action","study_id","date_note"):
        value = raw.get(k)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Поле {k} должно содержать текст")
        data[k] = (value or "").strip()
    data["study_id"] = data["study_id"].upper() or None
    aliases = raw.get("aliases", [])
    if not isinstance(aliases, list) or not all(isinstance(x, str) for x in aliases):
        raise ValueError("aliases должен содержать список названий")
    data["aliases"] = aliases
    links = raw.get("links")
    if not isinstance(links, list) or not links:
        raise ValueError("У записи должен быть источник")
    data["links"] = []
    for link in links:
        if not isinstance(link, dict):
            raise ValueError("Неверный формат ссылки")
        url = required(link, "url")
        parts = urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            raise ValueError("Укажите HTTP(S) ссылку на источник")
        data["links"].append({"title": required(link,"title"), "url": url})
    return data

def new_run(db, country, kind, adapter, scope):
    return db.execute("""INSERT INTO runs(country,kind,adapter,scope,started,status)
                       VALUES(?,?,?,?,?,'running')""", (country,kind,adapter,scope,now())).lastrowid

def save_page(db, run_id, seq, body, request, http_status, cursor):
    digest = hashlib.sha256(body).hexdigest()
    db.execute("INSERT OR IGNORE INTO blobs VALUES(?,?)",(digest,body))
    db.execute("INSERT INTO pages VALUES(?,?,?,?,?,?)",(run_id,seq,digest,request,now(),http_status))
    db.execute("UPDATE runs SET last_page=?,cursor=? WHERE id=?",(seq,cursor,run_id))

def observe(db, run, seq, raw):
    data = record_data(raw)
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    fingerprint = hashlib.sha256(payload.encode()).hexdigest()
    identity = (run["country"], run["kind"], data["source"], data["key"])
    args = (*identity, fingerprint)
    version = db.execute("""SELECT id FROM versions WHERE country=? AND kind=? AND source=?
                          AND source_key=? AND fingerprint=?""", args).fetchone()
    if version:
        version_id = version["id"]
    else:
        version_id = db.execute("""INSERT INTO versions(country,kind,source,source_key,fingerprint,
            molecule,study_id,display_date,payload) VALUES(?,?,?,?,?,?,?,?,?)""",
            (*args,data["molecule"],data["study_id"],data["published"] or data["event_date"],payload)).lastrowid
        words = [data["molecule"],data["subtitle"],data["study_id"] or "",data["source"],data["key"],
                 data["type_label"],data["summary"],data["action"],COUNTRIES[run["country"]],
                 KINDS[run["kind"]],*data["aliases"]]
        db.execute("INSERT INTO terms(rowid,text) VALUES(?,?)",(version_id,normalize(" ".join(words))))
    db.execute("INSERT OR IGNORE INTO observations VALUES(?,?,?)",(run["id"],seq,version_id))
    db.execute("""INSERT INTO heads VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(country,kind,source,source_key) DO UPDATE SET
        version_id=excluded.version_id, run_id=excluded.run_id, seq=excluded.seq
        WHERE (excluded.run_id,excluded.seq) >= (heads.run_id,heads.seq)""", (*identity,version_id,run["id"],seq))

def import_bundle(db, body, name):
    """Caller owns the transaction, so a bad final record rolls back the whole file."""
    bundle = json.loads(body)
    if not isinstance(bundle, dict) or not isinstance(bundle.get("streams"),list) or not bundle["streams"]:
        raise ValueError("В файле нужен непустой массив streams")
    scope = required(bundle,"scope")
    count = 0
    for stream in bundle["streams"]:
        if not isinstance(stream, dict):
            raise ValueError("Поток должен быть объектом")
        country, kind = stream_keys(stream)
        records, coverage = stream.get("records"), stream.get("coverage")
        if not isinstance(records,list) or coverage not in ("complete","partial","unavailable"):
            raise ValueError("Нужны records и признак покрытия complete, partial или unavailable")
        if coverage == "unavailable" and records:
            raise ValueError("Недоступный поток не может содержать записи")
        note = required(stream,"note")
        rid = new_run(db,country,kind,"manual-v1",scope)
        save_page(db,rid,1,body,name,None,None)
        run = db.execute("SELECT * FROM runs WHERE id=?",(rid,)).fetchone()
        for record in records:
            observe(db,run,1,record)
        db.execute("UPDATE runs SET status=?,note=?,finished=? WHERE id=?",(coverage,note,now(),rid))
        count += len(records)
    return count

def coverage(db):
    rows = db.execute("""SELECT r.*,
       (SELECT count(DISTINCT o.version_id) FROM observations o WHERE o.run_id=r.id) AS records,
       (SELECT max(finished) FROM runs p WHERE p.country=r.country AND p.kind=r.kind
        AND p.status IN ('complete','partial')) AS last_available
       FROM runs r JOIN (SELECT max(id) id FROM runs GROUP BY country,kind) USING(id)""")
    latest = {(r["country"],r["kind"]):dict(r) for r in rows}
    return [latest.get((c,k),dict(country=c,kind=k,status="unobserved",scope="",note="Поток ещё не загружался"))
            for c in COUNTRIES for k in KINDS]

def search(db, *, q="", country="", kind="", on="", since="", until="", limit=50, offset=0):
    if (country and country not in COUNTRIES) or (kind and kind not in KINDS):
        raise ValueError("Неизвестный фильтр")
    if not (1 <= limit <= 200 and 0 <= offset) or len(q)>500:
        raise ValueError("Некорректный размер страницы, смещение или длина запроса")
    if since and until and day(since)>=day(until):
        raise ValueError("Конец периода должен быть позже начала")
    clauses, args = [], []
    q = q.strip()
    # An ISO or Russian calendar date can be used alone or alongside a molecule.
    for match in DATE_TOKEN.finditer(q):
        token = match[0]
        value = "-".join(reversed(token.split("."))) if "." in token else token
        clauses.append("v.display_date = ?")
        args.append(day(value).isoformat())
    q = DATE_TOKEN.sub(" ", q).strip()
    for field, operator, value in (("country","=",country),("kind","=",kind),("display_date","=",on),
                                 ("display_date",">=",since),("display_date","<",until)):
        if value:
            clauses.append(f"v.{field} {operator} ?")
            args.append(day(value).isoformat() if field=="display_date" else value)
    if q.casefold() in KINDS:
        clauses.append("v.kind=?")
        args.append(q.casefold())
    elif re.fullmatch(r"NCT\d{8}", q, re.I):
        clauses.append("v.study_id=?")
        args.append(q.upper())
    elif q:
        tokens = re.findall(r"[^\W_]+", normalize(q))
        if tokens:
            clauses.append("v.id IN (SELECT rowid FROM terms WHERE terms MATCH ?)")
            args.append(" AND ".join(f'"{word}"*' for word in tokens))
        else:
            clauses.append("0")
    base = " FROM versions v JOIN heads h ON h.version_id=v.id"
    where = (" WHERE "+" AND ".join(clauses)) if clauses else ""
    # Caller uses one read transaction for count, rows and provenance.
    total = db.execute("SELECT count(*)"+base+where,args).fetchone()[0]
    rows = db.execute("""SELECT v.*,h.run_id,p.sha,p.retrieved,r.scope,r.note,r.status,
        p.request FROM versions v JOIN heads h ON h.version_id=v.id JOIN runs r ON r.id=h.run_id
        JOIN pages p ON p.run_id=h.run_id AND p.seq=h.seq"""+where+
        " ORDER BY v.display_date DESC,v.id DESC LIMIT ? OFFSET ?",(*args,limit,offset))
    items = []
    for row in rows:
        data = json.loads(row["payload"])
        items.append(dict(data, id=row["id"], country=row["country"],kind=row["kind"],
                          date=row["display_date"],run=row["run_id"],sha=row["sha"],retrieved=row["retrieved"],
                          scope=row["scope"],coverage=row["status"]))
    return {"items":items,"total":total,"offset":offset,"limit":limit}

def compare(db, older, newer):
    runs = [db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone() for rid in (older, newer)]
    if not all(runs) or newer <= older:
        raise ValueError("Укажите два существующих среза в порядке загрузки")
    if any(r["status"] not in ("complete", "partial") for r in runs):
        raise ValueError("Сравнивать можно только опубликованные срезы")
    if any(runs[0][k] != runs[1][k] for k in ("country", "kind", "adapter", "scope")):
        raise ValueError("Для сравнения нужны одинаковые поток, способ сбора и область поиска")
    def contents(rid):
        rows = db.execute("""SELECT v.source,v.source_key,v.id,v.fingerprint,v.molecule
            FROM observations o JOIN versions v ON o.version_id=v.id WHERE o.run_id=? ORDER BY o.seq,v.id""", (rid,))
        return {(r["source"], r["source_key"]): dict(r) for r in rows}
    before, after = (contents(rid) for rid in (older, newer))
    added = [v for k,v in after.items() if k not in before]
    changed = [{"before":before[k],"after":v} for k,v in after.items()
               if k in before and before[k]["fingerprint"] != v["fingerprint"]]
    missing = [v for k,v in before.items() if k not in after]
    return {"from_run":older,"to_run":newer,"added":added,"changed":changed,"not_seen_again":missing}
