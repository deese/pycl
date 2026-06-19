from __future__ import annotations

from datetime import datetime
from typing import Protocol

from ..model import LogEvent


class BaseReader(Protocol):
    name: str

    def detect(self, sample: str) -> bool: ...

    def parse_line(self, line: str, line_number: int, byte_offset: int) -> LogEvent: ...

    def timestamp_width(self) -> int: ...

    def parse_timestamp(self, line: str) -> datetime: ...
