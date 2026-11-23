"""Read-only HTTP interface for the local workstation."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import sqlite3
from urllib.parse import parse_qs, urlsplit

from .store import ROOT, connect, coverage, search

STATIC = ROOT / "frontend" / "dist"

class Handler(BaseHTTPRequestHandler):
    def send_body(self, body, mime, status=200, attachment=None):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        if attachment:
            self.send_header("Content-Disposition",f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(body)

    def json(self, data, status=200):
        self.send_body(json.dumps(data,ensure_ascii=False).encode(),"application/json; charset=utf-8",status)

    def do_GET(self):
        path = urlsplit(self.path)
        try:
            if path.path in ("/","/index.html"):
                html = (STATIC / "index.html").read_text()
                # The stand-alone historical preview is kept intact on disk.
                before, tail = html.split("<!-- historical cards -->",1)
                _, after = tail.split("<!-- end historical cards -->",1)
                html = (before+after).replace('<html lang="ru">','<html lang="ru" data-store="sqlite">')
                html = html.replace("Исторический выпуск · Июнь 2025","Локальный каталог SQLite")
                html = html.replace("Показано 4 из 4","Поиск в локальном каталоге…")
                return self.send_body(html.encode(),"text/html; charset=utf-8")
            if path.path in ("/search.js","/styles.css"):
                mime = "text/javascript" if path.path.endswith(".js") else "text/css"
                return self.send_body((STATIC / path.path[1:]).read_bytes(),mime+"; charset=utf-8")
            with closing(connect(self.server.db_path,reader=True)) as db:
                db.execute("BEGIN")
                if path.path=="/api/search":
                    params = {k:v[-1] for k,v in parse_qs(path.query,max_num_fields=12).items()}
                    if params.keys() - {"q","country","kind","on","since","until","limit","offset"}:
                        raise ValueError("Неизвестный параметр поиска")
                    for key in ("limit","offset"):
                        if key in params:
                            params[key] = int(params[key])
                    return self.json(search(db,**params))
                if path.path=="/api/coverage":
                    return self.json(coverage(db))
                raw = re.fullmatch(r"/archive/([0-9a-f]{64})",path.path)
                if raw:
                    digest = raw[1]
                    row = db.execute("SELECT body FROM blobs WHERE sha=?",(digest,)).fetchone()
                    if row:
                        return self.send_body(row[0],"application/octet-stream",attachment=digest+".json")
            self.json({"error":"Запись не найдена"},404)
        except (ValueError,OverflowError) as e:
            self.json({"error":str(e)},400)
        except sqlite3.Error:
            self.json({"error":"Локальная база недоступна"},503)

def serve(db_path, port):
    with ThreadingHTTPServer(("127.0.0.1",port), Handler) as server:
        server.db_path = db_path
        print(f"Фармрадар · http://127.0.0.1:{server.server_port}/ · {db_path}",flush=True)
        server.serve_forever()
