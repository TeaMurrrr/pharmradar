"""Совместимость с прежним Python API. Реализация находится в blocks/."""

from pharmradar.blocks.workbench.web import STATIC, Handler, serve

__all__ = ["Handler", "STATIC", "serve"]
