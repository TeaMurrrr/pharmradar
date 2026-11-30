"""Идентификаторы отдельных событий и их документальных подтверждений."""

import json
import re

from pharmradar.blocks.monitoring.adapters import (
    CRL_SOURCE,
    CT_SOURCE,
    crl_event_key,
)
from pharmradar.blocks.monitoring.publications import PMDA
from pharmradar.blocks.monitoring.russia import GRLS, GUID, RKI

SCHEMA = """
CREATE TABLE IF NOT EXISTS event_keys (
    version_id INTEGER PRIMARY KEY REFERENCES versions(id),
    event_key TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS event_members ON event_keys(event_key);
"""
# Ручное сопоставление решения по показанию mCSPC с письмом по заявке.
# https://www.accessdata.fda.gov/drugsatfda_docs/appletter/2025/212099Orig1s008ltr.pdf
FDA_NOTICE = (
    "https://www.fda.gov/drugs/cancer-approvals/"
    "fda-approves-darolutamide-metastatic-castration-sensitive-prostate-cancer"
)
MSD_BELZUTIFAN = "https://www.msd.co.jp/news/product-news-20250624-2/"


def event_identity(country, kind, data):
    """Вернуть общий ключ только для документально опознаваемого действия."""
    source, key = data["source"], data["key"]
    ref = data.get("event_ref")
    if ref:
        source, key = ref["source"], ref["key"]
    elif (
        country == "RU"
        and kind == "registration"
        and re.fullmatch(
            r"grls/.+/(registration|cancellation)/\d{4}-\d{2}-\d{2}", key
        )
        and key.rsplit("/", 1)[1] == data["event_date"]
    ):
        source = GRLS
    elif (
        country == "RU"
        and kind == "trial"
        and (
            data["type_label"].split(" · ")[0] == "Разрешение на КИ"
            and re.fullmatch("rki/" + GUID, key)
        )
    ):
        source = RKI
    elif (
        kind == "trial"
        and data["type_label"].startswith("КИ · ")
        and re.fullmatch(r"NCT[0-9]{8}", data["study_id"] or "")
        and key == f"{data['study_id']}/{data['published']}"
        and data["published"]
    ):
        source = CT_SOURCE
    elif (
        country == "JP"
        and kind == "registration"
        and source == "MSD Japan"
        and key == "belzutifan-20250624"
        and data["published"] == "2025-06-24"
        and any(link["url"] == MSD_BELZUTIFAN for link in data["links"])
    ):
        # Одобрение Welireg с теми же показаниями есть в строке 81 PMDA.
        source, key = PMDA, "jp-approval/2025-06-24/81"
    elif country == "US" and kind == "registration":
        if source == CRL_SOURCE:
            key = crl_event_key(data)
        elif (
            re.fullmatch(
                r"(NDA|ANDA|BLA)\d+/[A-Z]+/\d+/\d{4}-\d{2}-\d{2}", key
            )
            and key.rsplit("/", 1)[1] == data["event_date"]
        ):
            source = "Drugs@FDA"
        elif (
            source == "FDA"
            and key == "darolutamide-20250603"
            and any(link["url"] == FDA_NOTICE for link in data["links"])
        ):
            source, key = "Drugs@FDA", "NDA212099/SUPPL/8/2025-06-03"
    if (
        kind == "trial"
        and source == CT_SOURCE
        and re.fullmatch(r"NCT[0-9]{8}/\d{4}-\d{2}-\d{2}", key)
    ):
        # Центр в каждой стране подтверждает один и тот же выпуск протокола.
        country = None
    return json.dumps([country, kind, source, key], ensure_ascii=False)


def index_event(db, version_id, country, kind, data):
    """Сохранить связь подтверждения с событием внутри транзакции среза."""
    db.execute(
        "INSERT OR REPLACE INTO event_keys VALUES(?,?)",
        (version_id, event_identity(country, kind, data)),
    )
