"""Воспроизводимая проверка SQLite на 100 000 синтетических событиях."""

import argparse
import json
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from statistics import median
from time import perf_counter

from pharmradar.blocks.monitoring.catalog import report_locator, search
from pharmradar.blocks.monitoring.repository import import_bundle, initialize
from pharmradar.database import connect

EVENTS = 100_000
BATCH = 5_000
FIRST = date(2020, 1, 1)
LAST = date(2026, 11, 28)
DAYS = (LAST - FIRST).days + 1


def make_bundle(start):
    """Создать срез с подтверждениями каждого десятого события."""
    records = []
    for index in range(start, start + BATCH):
        nct = f"NCT{90_000_000 + index}"
        published = FIRST + timedelta(days=index % DAYS)
        drug = f"TestDrug{index % 997}"
        disease = f"TestDisease{index % 271}"
        record = dict(
            source="Синтетический источник A",
            key=nct,
            study_id=nct,
            published=published.isoformat(),
            molecule=drug,
            type_label="Нагрузочный пример",
            entities=[
                dict(name=drug, kind="drug", role="intervention"),
                dict(name=disease, kind="disease", role="condition"),
            ],
            aliases=[disease],
            links=[dict(title="Тест", url=f"https://example.invalid/{nct}")],
        )
        records.append(record)
        if index % 10 == 0:
            records.append(
                dict(
                    record,
                    source="Синтетический источник B",
                    key=f"copy/{nct}",
                    event_ref=dict(source=record["source"], key=nct),
                )
            )
    return json.dumps(
        dict(
            scope="Нагрузочные данные 2020–2026, полностью синтетические",
            streams=[
                dict(
                    country="US",
                    kind="trial",
                    coverage="partial",
                    note="Синтетика",
                    records=records,
                )
            ],
        ),
        ensure_ascii=False,
    ).encode()


def load(path):
    """Загрузить записи через контракт оператора и повторить последний срез."""
    initialize(path)
    start = perf_counter()
    with closing(connect(path)) as db:
        for offset in range(0, EVENTS, BATCH):
            body = make_bundle(offset)
            with db:
                import_bundle(db, body, f"synthetic-{offset}.json")
        print(f"Импорт: {perf_counter() - start:.2f} с")
        start = perf_counter()
        with db:
            import_bundle(db, body, f"synthetic-{offset}.json")
        print(f"Повтор последнего пакета: {perf_counter() - start:.2f} с")


def verify(path):
    """Сверить связи, уникальность, границы и время локального поиска."""
    with closing(connect(path, reader=True)) as db:
        db.execute("BEGIN")
        print(f"Размер SQLite: {path.stat().st_size / 2**20:.1f} МиБ")
        assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        assert (
            db.execute("SELECT count(*) FROM versions").fetchone()[0]
            == 110_000
        )
        rows = db.execute("""SELECT count(*) FROM heads h
            WHERE (SELECT count(*) FROM event_cards c
                   WHERE c.version_id=h.version_id)=2""")
        assert rows.fetchone()[0] == 110_000
        card = db.execute(
            "SELECT card_id FROM card_names WHERE spelling='TestDisease8'"
        ).fetchone()[0]
        cases = [
            ("Первая страница", {}, EVENTS),
            ("Последняя страница", {"offset": EVENTS - 50}, EVENTS),
            ("Номер NCT", {"q": "NCT90000000"}, 1),
            ("Текст препарата", {"q": "TestDrug19"}, 1_111),
            ("Текст заболевания", {"q": "TestDisease8"}, 4_059),
            ("Первая дата", {"on": FIRST.isoformat()}, 40),
            ("Последняя дата", {"on": LAST.isoformat()}, EVENTS // DAYS),
            (
                "Период",
                {"since": FIRST.isoformat(), "through": LAST.isoformat()},
                EVENTS,
            ),
            ("Карточка заболевания", {"card": card}, 369),
            ("Пустой результат", {"q": "unavailableword"}, 0),
        ]
        for label, filters, expected in cases:
            samples = []
            for _ in range(9):
                start = perf_counter()
                result = search(db, **filters)
                samples.append((perf_counter() - start) * 1000)
            assert result["total"] == expected, (label, result["total"])
            items = result["items"]
            assert len({item["study_id"] for item in items}) == len(items)
            print(f"{label}: {expected:,} · {median(samples):.1f} мс")

        result = search(db, q="NCT90000000")
        item = result["items"][0]
        assert {c["name"] for c in item["cards"]} == {
            "TestDrug0",
            "TestDisease0",
        }
        proofs = item["confirmations"]
        assert len(proofs) == 2
        assert all(report_locator(db, proof["id"]) for proof in proofs)


def main():
    """Создать новый нагрузочный файл или проверить существующий."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if not args.verify_only:
        if args.db.exists():
            parser.error("Для генерации укажите путь к новому файлу")
        load(args.db)
    verify(args.db)


if __name__ == "__main__":
    main()
