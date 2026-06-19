from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class EventType(Enum):
    MESSAGE = "message"
    ACTION = "action"
    JOIN = "join"
    PART = "part"
    QUIT = "quit"
    NICK = "nick"
    KICK = "kick"
    MODE = "mode"
    TOPIC = "topic"
    UNKNOWN = "unknown"


@dataclass
class LogEvent:
    type: EventType
    ts: datetime
    raw: str
    line_number: int
    byte_offset: int
    nick: str | None = None
    text: str | None = None
    target: str | None = None
    host: str | None = None
    mode_prefix: str | None = None
    meta: dict[str, str] = field(default_factory=dict)


@dataclass
class Identity:
    canonical: str
    aliases: set[str]
    color_index: int
    is_traced: bool
    source: str  # "explicit" | "nickchange" | "mention" | "reply" | "suggested"


@dataclass
class Suggestion:
    nick: str
    score: int  # number of interleaved messages
    sample_lines: list[int] = field(default_factory=list)
