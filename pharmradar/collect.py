"""Совместимость с прежним Python API. Реализация находится в blocks/."""

from pharmradar.blocks.monitoring.adapters import (
    ADAPTERS,
    PAGE_SIZE,
    US_REGISTRATION,
    US_TRIALS,
    decode_page,
    fda_records,
    request_url,
    trial_records,
)
from pharmradar.blocks.monitoring.collection import fetch, sync

__all__ = [
    "ADAPTERS",
    "PAGE_SIZE",
    "US_REGISTRATION",
    "US_TRIALS",
    "decode_page",
    "fda_records",
    "fetch",
    "request_url",
    "sync",
    "trial_records",
]
