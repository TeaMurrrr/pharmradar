"""Локальные названия, проверенные алиасы и связи с версиями событий."""

import json
from pathlib import Path

from pharmradar.blocks.monitoring.records import (
    MAX_CARD_NAME,
    clean_name,
    normalize,
)
from pharmradar.database import DEMO_INDEX

from .spellings import query_equivalents, spellings

KINDS = ("drug", "disease")
SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")


def card_id_for(db, kind, name):
    """Найти карточку по точному нормализованному названию или алиасу."""
    row = db.execute(
        "SELECT card_id FROM card_names WHERE kind=? AND normalized=?",
        (kind, normalize(" ".join(name.split()))),
    ).fetchone()
    return row["card_id"] if row else None


def ensure_card(db, kind, name):
    """Вернуть карточку или создать её в транзакции вызывающего кода."""
    if kind not in KINDS:
        raise ValueError("Укажите тип карточки")
    name = clean_name(name)
    existing = card_id_for(db, kind, name)
    if existing is not None:
        return existing
    card_id = db.execute(
        "INSERT INTO cards(kind) VALUES(?)", (kind,)
    ).lastrowid
    db.execute(
        "INSERT INTO card_names VALUES(?,?,?,?,1)",
        (card_id, kind, name, normalize(name)),
    )
    return card_id


def get_card(db, card_id):
    """Вернуть имя и сохранённые алиасы карточки без сетевых запросов."""
    rows = db.execute(
        """SELECT kind,spelling FROM card_names WHERE card_id=?
           ORDER BY preferred DESC,normalized""",
        (card_id,),
    ).fetchall()
    if not rows:
        return None
    return {
        "id": card_id,
        "kind": rows[0]["kind"],
        "name": rows[0]["spelling"],
        "aliases": [row["spelling"] for row in rows[1:]],
    }


def list_cards(db, kind, query="", *, limit=50, offset=0):
    """Выдать страницу карточек по основному имени и алиасам."""
    if kind not in KINDS or not 1 <= limit <= 200 or offset < 0:
        raise ValueError("Некорректный тип или страница карточек")
    if len(query) > 240:
        raise ValueError("Запрос слишком длинный")
    term = normalize(" ".join(query.split()))
    rows = db.execute(
        """SELECT n.card_id FROM card_names n
           WHERE n.kind=? AND n.preferred=1 AND EXISTS (
               SELECT 1 FROM card_names a WHERE a.card_id=n.card_id
               AND (instr(a.normalized,?)>0 OR EXISTS (
                    SELECT 1 FROM json_each(?) e
                    WHERE instr(a.normalized,e.value)>0)
                    OR a.normalized IN
                    (SELECT value FROM json_each(?)))
           )
           ORDER BY n.normalized LIMIT ? OFFSET ?""",
        (
            kind,
            term,
            json.dumps(query_equivalents(query, kind=kind)),
            json.dumps([normalize(n) for n in spellings(query)]),
            limit,
            offset,
        ),
    ).fetchall()
    return [get_card(db, row["card_id"]) for row in rows]


def add_aliases(db, card_id, aliases, *, strict=True):
    """Сохранить подтверждённые имена без переноса чужих алиасов."""
    card = get_card(db, card_id)
    if card is None:
        raise ValueError("Карточка не найдена")
    kind = card["kind"]
    for alias in aliases:
        alias = clean_name(alias)
        owner = card_id_for(db, kind, alias)
        if owner is None:
            db.execute(
                "INSERT INTO card_names VALUES(?,?,?,?,0)",
                (card_id, kind, alias, normalize(alias)),
            )
        elif owner != card_id and strict:
            raise ValueError(f"Имя «{alias}» уже связано с другой карточкой")


def _legacy_entities(data):
    # Старые алиасы смешивают показания, бренды и поисковые фразы.
    # Для восстановления связи берём только явно записанные названия.
    label = data["molecule"]
    if label == "Вещество не указано":
        return []
    names = (
        label.split(" / ")
        if data["source"] in ("ClinicalTrials.gov", "Drugs@FDA")
        else [label]
    )
    return [
        {"kind": "drug", "name": name, "aliases": [], "role": "listed"}
        for name in names
        if len(name) <= MAX_CARD_NAME and any(c.isalnum() for c in name)
    ]


def link_version(db, version_id, data, *, accept_aliases=True):
    """Связать версию с именами, выделенными адаптером или оператором."""
    entities = data.get("entities")
    if entities is None:
        entities = _legacy_entities(data)
    for item in entities:
        name = item["name"]
        if item["kind"] == "drug" and normalize(name) == "placebo":
            continue
        card_id = ensure_card(db, item["kind"], name)
        # Варианты написания из сетевого реестра относятся к записи.
        # Глобальный алиас меняет привязку других записей и требует проверки.
        if accept_aliases and item["aliases"]:
            add_aliases(db, card_id, item["aliases"], strict=False)
        db.execute(
            "INSERT OR IGNORE INTO event_cards VALUES(?,?,?)",
            (version_id, card_id, item["role"]),
        )


def restore_links(db):
    """Восстановить доступные связи из уже опубликованных метаданных."""
    demo = {
        (record["source"], record["key"]): record
        for stream in json.loads(DEMO_INDEX.read_bytes())["streams"]
        for record in stream["records"]
    }
    for row in db.execute("SELECT id,metadata FROM versions ORDER BY id"):
        data = json.loads(row["metadata"])
        sample = demo.get((data["source"], data["key"]))
        if "entities" not in data and sample and "entities" in sample:
            # Обогащаем старый учебный выпуск без изменения отпечатков.
            data["entities"] = sample["entities"]
        link_version(db, row["id"], data)


def remove_unverified_aliases(db, versions):
    """Оставить в справочнике имена с ручным основанием для привязки."""
    observed, verified = set(), set()
    for row in versions:
        target = verified if row["manual"] else observed
        for item in json.loads(row["metadata"])["entities"]:
            target.update(
                (item["kind"], normalize(alias)) for alias in item["aliases"]
            )
    # В старой схеме попадание сетевого алиаса в справочник само по себе
    # не означало проверку оператором. Он остаётся доступен в поиске.
    db.executemany(
        "DELETE FROM card_names WHERE kind=? AND normalized=? AND preferred=0",
        observed - verified,
    )


def cards_by_event(db, ids):
    """Вернуть подтверждённые карточки и роли для страницы выдачи."""
    result = {i: [] for i in ids}
    if not ids:
        return result
    rows = db.execute(
        """SELECT e.version_id,e.card_id,e.role,n.spelling,n.kind
           FROM event_cards e JOIN card_names n ON n.card_id=e.card_id
           WHERE n.preferred=1 AND e.version_id IN (SELECT value
           FROM json_each(?)) ORDER BY n.kind,n.normalized,e.role""",
        (json.dumps(ids),),
    )
    for row in rows:
        result[row["version_id"]].append(
            {
                "id": row["card_id"],
                "kind": row["kind"],
                "name": row["spelling"],
                "role": row["role"],
            }
        )
    return result
