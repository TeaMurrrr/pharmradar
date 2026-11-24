"""Совместимость с прежним Python API. Реализация находится в blocks/."""

from pharmradar.blocks.monitoring.catalog import (
    DATE_TOKEN,
    compare,
    coverage,
    search,
)
from pharmradar.blocks.monitoring.records import (
    COUNTRIES,
    KINDS,
    day,
    normalize,
    record_data,
    required,
    stream_keys,
)
from pharmradar.blocks.monitoring.repository import (
    SCHEMA,
    import_bundle,
    initialize,
    new_run,
    now,
    observe,
    save_page,
)
from pharmradar.database import DEFAULT_DB, DEMO, ROOT, connect

__all__ = [
    "COUNTRIES",
    "DATE_TOKEN",
    "DEFAULT_DB",
    "DEMO",
    "KINDS",
    "ROOT",
    "SCHEMA",
    "compare",
    "connect",
    "coverage",
    "day",
    "import_bundle",
    "initialize",
    "new_run",
    "normalize",
    "now",
    "observe",
    "record_data",
    "required",
    "save_page",
    "search",
    "stream_keys",
]
