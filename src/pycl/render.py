from __future__ import annotations

from rich.console import Console
from rich.text import Text

from .defaults import DEFAULT_NICK_COLORS
from .identity import nick_to_identity
from .model import EventType, Identity, LogEvent

_PALETTE = DEFAULT_NICK_COLORS


def _color(idx: int) -> str:
    return f"color({_PALETTE[idx % len(_PALETTE)]})"


def _nick_span(nick: str, identities: list[Identity]) -> Text:
    ident = nick_to_identity(identities, nick)
    t = Text(nick)
    if ident is not None:
        t.stylize(_color(ident.color_index))
    return t


def render_event(event: LogEvent, identities: list[Identity]) -> Text | None:
    """Return a Rich Text object for a single log event, or None to skip."""
    ts = event.ts.strftime("%Y-%m-%d %H:%M:%S")

    if event.type == EventType.MESSAGE:
        prefix = event.mode_prefix or ""
        nick = event.nick or "?"
        nick_t = _nick_span(nick, identities)
        line = Text()
        line.append(f"{ts} ", style="color(8)")
        line.append(f"{prefix}<")
        line.append_text(nick_t)
        line.append(f"> {event.text or ''}")
        return line

    if event.type == EventType.ACTION:
        nick = event.nick or "?"
        nick_t = _nick_span(nick, identities)
        line = Text()
        line.append(f"{ts} ", style="color(8)")
        line.append("* ")
        line.append_text(nick_t)
        line.append(f" {event.text or ''}")
        return line

    if event.type == EventType.NICK:
        old = event.nick or "?"
        new = event.target or "?"
        old_ident = nick_to_identity(identities, old)
        new_ident = nick_to_identity(identities, new)
        # Only show nick changes that involve at least one tracked identity
        if old_ident is None and new_ident is None:
            return None
        line = Text()
        line.append(f"{ts} ", style="color(8)")
        line.append("-- ", style="color(8)")
        old_t = Text(old)
        if old_ident:
            old_t.stylize(_color(old_ident.color_index))
        new_t = Text(new)
        if new_ident:
            new_t.stylize(_color(new_ident.color_index))
        line.append_text(old_t)
        line.append(" is now known as ")
        line.append_text(new_t)
        return line

    if event.type in (EventType.JOIN, EventType.PART, EventType.QUIT):
        nick = event.nick or "?"
        ident = nick_to_identity(identities, nick)
        if ident is None:
            return None
        verb = {EventType.JOIN: "joined", EventType.PART: "left", EventType.QUIT: "quit"}[
            event.type
        ]
        nick_t = _nick_span(nick, identities)
        line = Text()
        line.append(f"{ts} ", style="color(8)")
        line.append("-- ", style="color(8)")
        line.append_text(nick_t)
        line.append(f" has {verb}")
        if event.text:
            line.append(f" ({event.text})")
        return line

    if event.type == EventType.KICK:
        kicker = event.nick or "?"
        victim = event.target or "?"
        kicker_ident = nick_to_identity(identities, kicker)
        victim_ident = nick_to_identity(identities, victim)
        if kicker_ident is None and victim_ident is None:
            return None
        line = Text()
        line.append(f"{ts} ", style="color(8)")
        line.append("-- KICK: ", style="bold color(1)")
        line.append_text(_nick_span(kicker, identities))
        line.append(" kicked ")
        line.append_text(_nick_span(victim, identities))
        if event.text:
            line.append(f" ({event.text})")
        return line

    if event.type == EventType.MODE:
        nick = event.nick or "?"
        line = Text()
        line.append(f"{ts} ", style="color(8)")
        line.append(f"-- Mode {event.target} [{event.text}] by ")
        line.append_text(_nick_span(nick, identities))
        return line

    return None


def render_transcript(
    events: list[LogEvent],
    identities: list[Identity],
    console: Console | None = None,
) -> None:
    """Print all events to the console (or a new one if not provided)."""
    if console is None:
        console = Console(color_system="256", force_terminal=True)
    for event in events:
        rendered = render_event(event, identities)
        if rendered is not None:
            console.print(rendered)
