"""Паспорта источников событий и способы пополнения локального индекса."""

from . import mhlw_archive, purplebook
from .adapters import (
    CN_CT_TRIALS,
    CRL_SOURCE,
    CT_SOURCE,
    JP_CT_TRIALS,
    LEGACY_CT_ADAPTERS,
    RU_CT_TRIALS,
    US_CRL,
    US_REGISTRATION,
    US_TRIALS,
)
from .publications import (
    FEEDS,
    MHLW_BASE,
    MHLW_INDEX,
    MHLW_NOTICES,
    NMPA_BASE,
    NMPA_INDEX,
    NMPA_NEWS,
    PMDA_LIST,
)
from .russia import GRLS, GRLS_URL, RKI, RKI_URL, RU_REGISTRATION, RU_TRIALS

CT_URL = "https://clinicaltrials.gov/data-api/api"
CT_SOURCES = {
    "ctgov": ("US", "trial", CT_SOURCE, CT_URL, US_TRIALS),
    "ctgov-ru": ("RU", "trial", CT_SOURCE, CT_URL, RU_CT_TRIALS),
    "ctgov-jp": ("JP", "trial", CT_SOURCE, CT_URL, JP_CT_TRIALS),
    "ctgov-cn": ("CN", "trial", CT_SOURCE, CT_URL, CN_CT_TRIALS),
}
SOURCES = {
    "rki": ("RU", "trial", RKI, RKI_URL, RU_TRIALS),
    "grls": ("RU", "registration", GRLS, GRLS_URL, RU_REGISTRATION),
    **CT_SOURCES,
    "drugsfda": (
        "US",
        "registration",
        "Drugs@FDA",
        "https://open.fda.gov/apis/drug/drugsfda/",
        US_REGISTRATION,
    ),
    "crl": (
        "US",
        "registration",
        CRL_SOURCE,
        "https://open.fda.gov/crltable/",
        US_CRL,
    ),
    "purplebook": (
        "US",
        "registration",
        purplebook.SOURCE,
        purplebook.INDEX,
        purplebook.ADAPTER,
    ),
    "jrct": ("JP", "trial", "jRCT", "https://jrct.mhlw.go.jp/", None),
    "jprn": ("JP", "trial", "JPRN", "https://rctportal.mhlw.go.jp/en/", None),
    "pmda": (
        "JP",
        "registration",
        "PMDA",
        "https://www.pmda.go.jp/review-services/drug-reviews/"
        "review-information/p-drugs/0010.html",
        PMDA_LIST,
    ),
    "mhlw": (
        "JP",
        "registration",
        "MHLW",
        MHLW_BASE + MHLW_INDEX,
        MHLW_NOTICES,
    ),
    "cde-trial": (
        "CN",
        "trial",
        "CDE (исследования)",
        "https://www.chinadrugtrials.org.cn/",
        None,
    ),
    "chictr": ("CN", "trial", "ChiCTR", "https://www.chictr.org.cn/", None),
    "cde-registration": (
        "CN",
        "registration",
        "CDE (рассмотрение)",
        "https://www.cde.org.cn/",
        None,
    ),
    "nmpa": (
        "CN",
        "registration",
        "NMPA",
        NMPA_BASE + NMPA_INDEX,
        NMPA_NEWS,
    ),
}


ADAPTER_COUNTRIES = {a: c for c, _, _, _, a in SOURCES.values() if a}
ADAPTER_COUNTRIES[mhlw_archive.ADAPTER] = SOURCES["mhlw"][0]
ADAPTER_COUNTRIES.update(
    {old: ADAPTER_COUNTRIES[new] for new, old in LEGACY_CT_ADAPTERS.items()}
)
ALTERNATE_ADAPTERS = {
    **LEGACY_CT_ADAPTERS,
    MHLW_NOTICES: mhlw_archive.ADAPTER,
}


def source_overview(db):
    """Показать каждую базу отдельно, включая пока не загруженные."""
    items = []
    for code, (country, kind, name, url, adapter) in SOURCES.items():
        latest = db.execute(
            """SELECT scope,
                      CASE WHEN adapter='manual-v1' THEN 'partial'
                           ELSE status END AS status, note,finished
               FROM runs r WHERE country=? AND kind=? AND (
                    adapter IN (?, ?, ?) OR (
                    adapter='manual-v1' AND status IN ('complete','partial')
                    AND EXISTS (
                        SELECT 1 FROM observations o
                        JOIN versions v ON v.id=o.version_id
                        WHERE o.run_id=r.id AND v.source=?)))
               ORDER BY r.id DESC LIMIT 1""",
            (
                country,
                kind,
                adapter,
                "import:" + code,
                ALTERNATE_ADAPTERS.get(adapter),
                name,
            ),
        ).fetchone()
        indexed = db.execute(
            "SELECT count(*) FROM heads WHERE country=? AND kind=? "
            "AND source=?",
            (country, kind, name),
        ).fetchone()[0]
        items.append(
            dict(
                code=code,
                country=country,
                kind=kind,
                name=name,
                url=url,
                indexed=indexed,
                mode=(
                    "registry"
                    if code in ("rki", "grls")
                    else "publication"
                    if adapter in FEEDS or adapter == purplebook.ADAPTER
                    else "api"
                    if adapter
                    else "import"
                ),
                latest=dict(latest) if latest else None,
            )
        )
    return items
