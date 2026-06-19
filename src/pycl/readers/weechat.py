from __future__ import annotations

import re
from datetime import datetime

from ..model import EventType, LogEvent

# IRC nick charset: letters, digits, and - [ ] \ ` ^ _ { | }
_NICK_RE = r"[A-Za-z0-9\-\[\]\\`^_{|}]+"

# Event body patterns anchored to literal infixes
_RE_JOIN = re.compile(
    rf"^(?P<nick>{_NICK_RE}) \((?P<host>[^)]+)\) has joined (?P<channel>\S+)"
)
_RE_PART = re.compile(
    rf"^(?P<nick>{_NICK_RE}) \((?P<host>[^)]+)\) has left (?P<channel>\S+)"
)
_RE_QUIT = re.compile(
    rf"^(?P<nick>{_NICK_RE}) \((?P<host>[^)]+)\) has quit \((?P<reason>.+)\)$"
)
_RE_NICK = re.compile(
    rf"^(?P<oldnick>{_NICK_RE}) is now known as (?P<newnick>{_NICK_RE})"
)
_RE_KICK = re.compile(
    rf"^(?P<kicker>{_NICK_RE}) has kicked (?P<victim>{_NICK_RE}) \((?P<reason>.+)\)$"
)
_RE_MODE = re.compile(
    r"^Mode (?P<channel>\S+) \[(?P<modestring>[^\]]+)\] by (?P<setter>.+)$"
)
_RE_TOPIC_IS = re.compile(r'^Topic for (?P<channel>\S+) is "(?P<text>.*)"$')
_RE_TOPIC_SET = re.compile(r"^Topic set by (?P<nick>\S+) on (?P<date>.+)$")

_TS_WIDTH = 19  # "YYYY-MM-DD HH:MM:SS"
_TS_FMT = "%Y-%m-%d %H:%M:%S"

_MODE_PREFIX = frozenset("@+%")


class WeechatReader:
    name = "weechat"

    def detect(self, sample: str) -> bool:
        lines = sample.splitlines()
        for line in lines[:20]:
            if len(line) > _TS_WIDTH and line[_TS_WIDTH] == "\t":
                try:
                    datetime.strptime(line[:_TS_WIDTH], _TS_FMT)
                    return True
                except ValueError:
                    continue
        return False

    def timestamp_width(self) -> int:
        return _TS_WIDTH

    def parse_timestamp(self, line: str) -> datetime:
        return datetime.strptime(line[:_TS_WIDTH], _TS_FMT)

    def parse_line(self, line: str, line_number: int, byte_offset: int) -> LogEvent:
        raw = line.rstrip("\n")
        parts = raw.split("\t", 2)
        if len(parts) < 3:
            return LogEvent(
                type=EventType.UNKNOWN,
                ts=self._safe_ts(raw),
                raw=raw,
                line_number=line_number,
                byte_offset=byte_offset,
            )

        ts_str, field2, rest = parts
        try:
            ts = datetime.strptime(ts_str, _TS_FMT)
        except ValueError:
            ts = datetime.min

        f2 = field2.strip()

        if f2 == "-!-":
            return self._parse_event(ts, rest, raw, line_number, byte_offset)

        if f2 == "*":
            # Action format 1: <ts>\t *\t<nick> <text>
            space_pos = rest.find(" ")
            if space_pos != -1:
                nick = rest[:space_pos]
                text = rest[space_pos + 1:]
            else:
                nick, text = rest, ""
            return LogEvent(
                type=EventType.ACTION,
                ts=ts,
                raw=raw,
                line_number=line_number,
                byte_offset=byte_offset,
                nick=nick,
                text=text,
            )

        # Action format 2: <ts>\t<nick>\t* <text>
        if rest.startswith("* "):
            return LogEvent(
                type=EventType.ACTION,
                ts=ts,
                raw=raw,
                line_number=line_number,
                byte_offset=byte_offset,
                nick=f2,
                text=rest[2:],
            )

        # Regular message; nick may have mode prefix
        prefix: str | None = None
        nick = f2
        if nick and nick[0] in _MODE_PREFIX:
            prefix = nick[0]
            nick = nick[1:]

        return LogEvent(
            type=EventType.MESSAGE,
            ts=ts,
            raw=raw,
            line_number=line_number,
            byte_offset=byte_offset,
            nick=nick,
            text=rest,
            mode_prefix=prefix,
        )

    def _safe_ts(self, raw: str) -> datetime:
        try:
            return datetime.strptime(raw[:_TS_WIDTH], _TS_FMT)
        except ValueError:
            return datetime.min

    def _parse_event(
        self, ts: datetime, body: str, raw: str, line_number: int, byte_offset: int
    ) -> LogEvent:
        def base(**kw: object) -> LogEvent:
            return LogEvent(
                ts=ts,
                raw=raw,
                line_number=line_number,
                byte_offset=byte_offset,
                **kw,  # type: ignore[arg-type]
            )

        if m := _RE_JOIN.match(body):
            return base(type=EventType.JOIN, nick=m["nick"], host=m["host"], target=m["channel"])

        if m := _RE_PART.match(body):
            return base(type=EventType.PART, nick=m["nick"], host=m["host"], target=m["channel"])

        if m := _RE_QUIT.match(body):
            return base(type=EventType.QUIT, nick=m["nick"], host=m["host"], text=m["reason"])

        if m := _RE_NICK.match(body):
            return base(type=EventType.NICK, nick=m["oldnick"], target=m["newnick"])

        if m := _RE_KICK.match(body):
            return base(
                type=EventType.KICK, nick=m["kicker"], target=m["victim"], text=m["reason"]
            )

        if m := _RE_MODE.match(body):
            setter = m["setter"]
            meta: dict[str, str] = {}
            # Server setters contain dots and are not IRC nicks
            if "." in setter:
                meta["setter_is_server"] = "1"
            return base(
                type=EventType.MODE,
                nick=setter,
                target=m["channel"],
                text=m["modestring"],
                meta=meta,
            )

        if m := _RE_TOPIC_IS.match(body):
            return base(type=EventType.TOPIC, target=m["channel"], text=m["text"])

        if m := _RE_TOPIC_SET.match(body):
            return base(type=EventType.TOPIC, nick=m["nick"], text=f"set on {m['date']}")

        return base(type=EventType.UNKNOWN, text=body)
