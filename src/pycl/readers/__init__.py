from __future__ import annotations

from .base import BaseReader
from .weechat import WeechatReader

_REGISTRY: list[BaseReader] = [WeechatReader()]


def detect_reader(sample: str) -> BaseReader:
    for reader in _REGISTRY:
        if reader.detect(sample):
            return reader
    raise ValueError("No reader could detect the log format")


__all__ = ["BaseReader", "WeechatReader", "detect_reader"]
