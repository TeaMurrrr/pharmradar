"""Паспорта источников событий и способы пополнения локального индекса."""

from .adapters import (
    CN_CT_TRIALS,
    CRL_SOURCE,
    CT_SOURCE,
    JP_CT_TRIALS,
    RU_CT_TRIALS,
    US_CRL,
    US_REGISTRATION,
    US_TRIALS,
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
        "Purple Book",
        "https://purplebooksearch.fda.gov/downloads",
        None,
    ),
    "jrct": ("JP", "trial", "jRCT", "https://jrct.mhlw.go.jp/", None),
    "jprn": ("JP", "trial", "JPRN", "https://rctportal.mhlw.go.jp/en/", None),
    "pmda": (
        "JP",
        "registration",
        "PMDA",
        "https://www.pmda.go.jp/english/review-services/reviews/"
        "approved-information/drugs/0002.html",
        None,
    ),
    "mhlw": ("JP", "registration", "MHLW", "https://www.mhlw.go.jp/", None),
    "cde-trial": (
        "CN",
        "trial",
        "CDE (исследования)",
        "https://zwfw.nmpa.gov.cn/web/taskview/"
        "11100000MB0341032Y100207202900001",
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
        "https://datasearch.nmpa.gov.cn/datasearch/search-help.html",
        None,
    ),
}


ADAPTER_COUNTRIES = {a: c for c, _, _, _, a in SOURCES.values() if a}


def source_overview(db):
    """Показать каждую базу отдельно, включая пока не загруженные."""
    items = []
    for code, (country, kind, name, url, adapter) in SOURCES.items():
        latest = db.execute(
            """SELECT scope,
                      CASE WHEN adapter='manual-v1' THEN 'partial'
                           ELSE status END AS status, note,finished
               FROM runs r WHERE country=? AND kind=? AND (
                    adapter IN (?, ?) OR (
                    adapter='manual-v1' AND status IN ('complete','partial')
                    AND EXISTS (
                        SELECT 1 FROM observations o
                        JOIN versions v ON v.id=o.version_id
                        WHERE o.run_id=r.id AND v.source=?)))
               ORDER BY r.id DESC LIMIT 1""",
            (country, kind, adapter, "import:" + code, name),
        ).fetchone()
        items.append(
            dict(
                code=code,
                country=country,
                kind=kind,
                name=name,
                url=url,
                mode=("registry" if code in ("rki", "grls") else "api")
                if adapter
                else "import",
                latest=dict(latest) if latest else None,
            )
        )
    return items
