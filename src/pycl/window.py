from __future__ import annotations

# dateparser note: "day 13 at 18" does NOT parse reliably on its own.
# We normalize such phrases by injecting ref_year/ref_month before calling dateparser,
# e.g. converting "day 13 at 18" → "2025-04-13 18:00:00" via explicit substitution
# when the phrase matches the pattern "day N at H[[:HH][:SS]]".
# Verified against the real log #madrid.04.2025.log — dateparser alone fails here.

import mmap
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

import dateparser
import pytimeparse

from .readers.base import BaseReader

_TS_WIDTH = 19
_DAY_AT_RE = re.compile(
    r"^day\s+(\d{1,2})\s+at\s+(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?$",
    re.IGNORECASE,
)


def parse_when(expr: str, *, ref_year: int, ref_month: int) -> datetime:
    expr = expr.strip()

    # Normalize "day N at H[:MM[:SS]]" → ISO string with injected year/month
    if m := _DAY_AT_RE.match(expr):
        day = int(m.group(1))
        hour = int(m.group(2))
        minute = int(m.group(3) or 0)
        second = int(m.group(4) or 0)
        return datetime(ref_year, ref_month, day, hour, minute, second)

    # For other natural-language expressions inject context via PREFER_DAY_OF_MONTH
    settings: dict = {
        "PREFER_DAY_OF_MONTH": "first",
        "RETURN_AS_TIMEZONE_AWARE": False,
        "PREFER_LOCALE_DATE_ORDER": False,
        "RELATIVE_BASE": datetime(ref_year, ref_month, 1),
    }
    result = dateparser.parse(expr, settings=settings)
    if result is None:
        raise ValueError(f"Cannot parse date expression: {expr!r}")
    return result


def parse_period(expr: str) -> timedelta:
    expr = expr.strip().lstrip("+")
    seconds = pytimeparse.parse(expr)
    if seconds is None:
        raise ValueError(f"Cannot parse period expression: {expr!r}")
    return timedelta(seconds=seconds)


def _seek_line_start(mm: mmap.mmap, offset: int) -> int:
    """Return byte offset of the start of the line that contains `offset`."""
    if offset == 0:
        return 0
    mm.seek(offset - 1)
    # Scan backward to previous newline
    pos = offset - 1
    while pos > 0:
        mm.seek(pos - 1)
        ch = mm.read(1)
        if ch == b"\n":
            return pos
        pos -= 1
    return 0


def _read_timestamp_at(mm: mmap.mmap, line_start: int, ts_width: int) -> str:
    mm.seek(line_start)
    return mm.read(ts_width).decode("utf-8", errors="replace")


def find_window(
    path: str | Path,
    t_from: datetime,
    t_to: datetime,
    reader: BaseReader,
) -> tuple[int, int]:
    """Binary-search the log file for [t_from, t_to] and return (start_offset, end_offset).

    Both offsets are byte positions. The slice [start_offset, end_offset) contains
    every line whose timestamp is >= t_from and <= t_to.
    """
    ts_width = reader.timestamp_width()
    ts_from = t_from.strftime("%Y-%m-%d %H:%M:%S")
    ts_to = t_to.strftime("%Y-%m-%d %H:%M:%S")

    with open(path, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            file_size = mm.size()
            if file_size == 0:
                return (0, 0)

            start_offset = _bisect_left(mm, ts_from, ts_width, file_size)
            end_offset = _bisect_right(mm, ts_to, ts_width, file_size)

    return (start_offset, end_offset)


def _bisect_left(mm: mmap.mmap, ts_target: str, ts_width: int, file_size: int) -> int:
    """Return offset of first line with timestamp >= ts_target."""
    lo, hi = 0, file_size
    result = file_size

    while lo < hi:
        mid = (lo + hi) // 2
        line_start = _next_line_start(mm, mid, file_size)
        if line_start >= file_size:
            hi = mid
            continue
        ts = _read_timestamp_at(mm, line_start, ts_width)
        if ts >= ts_target:
            result = line_start
            hi = mid
        else:
            lo = mid + 1

    return result


def _bisect_right(mm: mmap.mmap, ts_target: str, ts_width: int, file_size: int) -> int:
    """Return offset one byte past the last line with timestamp <= ts_target."""
    lo, hi = 0, file_size
    result = 0

    while lo < hi:
        mid = (lo + hi) // 2
        line_start = _next_line_start(mm, mid, file_size)
        if line_start >= file_size:
            hi = mid
            continue
        ts = _read_timestamp_at(mm, line_start, ts_width)
        if ts <= ts_target:
            result = line_start
            lo = mid + 1
        else:
            hi = mid

    if result == 0:
        return 0
    # Advance result to the end of that line (past the newline)
    mm.seek(result)
    line = mm.readline()
    return result + len(line)


def _next_line_start(mm: mmap.mmap, offset: int, file_size: int) -> int:
    """Given an arbitrary offset, return the start of the next complete line."""
    if offset == 0:
        return 0
    mm.seek(offset)
    mm.readline()  # skip partial line
    pos = mm.tell()
    return pos if pos < file_size else file_size


def read_slice(
    path: str | Path, start: int, end: int
) -> Iterator[tuple[int, int, str]]:
    """Yield (line_number, byte_offset, line_text) for the byte slice [start, end)."""
    with open(path, "rb") as f:
        f.seek(start)
        line_number = 0
        pos = start
        while pos < end:
            raw = f.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip("\n")
            yield (line_number, pos, line)
            pos += len(raw)
            line_number += 1


def infer_year_month(filename: str) -> tuple[int, int]:
    """Extract year and month from a filename like '#madrid.04.2025.log'."""
    m = re.search(r"\.(\d{2})\.(\d{4})\.", filename)
    if m:
        return int(m.group(2)), int(m.group(1))
    m = re.search(r"(\d{4})[.\-_](\d{2})", filename)
    if m:
        return int(m.group(1)), int(m.group(2))
    now = datetime.now()
    return now.year, now.month
