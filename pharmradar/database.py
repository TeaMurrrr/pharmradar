"""Пути рабочего каталога и общие параметры соединения SQLite."""

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "local-data" / "pharmradar.sqlite3"
DEMO_INDEX = ROOT / "examples" / "index-june-2025.json"
DEMO = ROOT / "examples" / "monitoring-june-2025.json"


def connect(path, *, reader=False):
    """Открыть соединение с построчным доступом к именованным полям.

    Клиенты чтения используют mode=ro: опечатка в пути вызовет ошибку
    открытия. Внешние ключи включаются для каждого нового соединения.
    Закрытие соединения и границы транзакции задаёт вызывающий код.
    """
    uri = Path(path).resolve().as_uri() + ("?mode=ro" if reader else "")
    db = sqlite3.connect(uri, uri=True, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db
