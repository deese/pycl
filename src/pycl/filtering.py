from __future__ import annotations

import re
from datetime import timedelta

import pyrg

from .defaults import DEFAULT_PARTICIPANT_WINDOW_SECS
from .identity import assign_color, make_identity, nick_to_identity
from .model import EventType, Identity, LogEvent, Suggestion

# IRC nick charset for regex alternation
_NICK_CHARS = r"[A-Za-z0-9\-\[\]\\`^_{|}]+"

# Nick-change pattern builders (no str.format — IRC charset contains {|})
def _nc_front_re(alt: str) -> re.Pattern[str]:
    return re.compile(
        r"-!-\s+(?P<oldnick>" + alt + r") is now known as (?P<newnick>" + _NICK_CHARS + ")",
        re.MULTILINE | re.IGNORECASE,
    )

def _nc_back_re(alt: str) -> re.Pattern[str]:
    return re.compile(
        r"-!-\s+(?P<oldnick>" + _NICK_CHARS + r") is now known as (?P<newnick>" + alt + ")",
        re.MULTILINE | re.IGNORECASE,
    )


def build_nick_alternation(nicks: list[str]) -> str:
    """Build a case-insensitive regex alternation for nick matching in tab-separated log lines."""
    escaped = [re.escape(n) for n in nicks]
    alt = "|".join(escaped)
    # Match nick in the nick column (field2, between tabs) or mentioned in message body
    return rf"(?i)(?:^[^\t]+\t(?:[@+%]?(?:{alt}))(?:\t|$)|(?:^[^\t]+\t-!-\t.*\b(?:{alt})\b))"


def filter_by_nicks(slice_bytes: bytes, nicks: list[str]) -> list[str]:
    """Run ripgrep over in-memory bytes and return matching lines."""
    if not nicks:
        return []
    escaped = [re.escape(n) for n in nicks]
    alt = "|".join(escaped)
    # Match the nick column (tab-separated) or a -!- event body mentioning the nick
    pattern = (
        rf"(?i)(?:^[^\t]+\t[@+%]?(?:{alt})\t"
        rf"|^[^\t]+\t-!-\t.*(?:{alt}))"
    )
    matches = pyrg.search(pattern, input_data=slice_bytes, ignore_case=False)
    return [m.text for m in matches if isinstance(m, pyrg.Match)]


def expand_nick_changes(slice_bytes: bytes, seed_nicks: list[str]) -> list[Identity]:
    """Fixed-point expansion of nick changes within the slice.

    Inherits the bidirectional point-fix logic from the old rg.py update_nick_changes.
    Returns a list of Identity objects grouping aliases with stable color assignment.
    """
    # Build union-find style groups keyed by lowercase nick
    # Each nick maps to its group representative
    groups: dict[str, str] = {n.lower(): n.lower() for n in seed_nicks}
    color_map: dict[str, int] = {n.lower(): i for i, n in enumerate(seed_nicks)}

    def find_root(n: str) -> str:
        while groups.get(n, n) != n:
            n = groups[n]
        return n

    def union(a: str, b: str) -> None:
        ra, rb = find_root(a), find_root(b)
        if ra == rb:
            return
        # Keep the one with a color assignment as root
        if ra in color_map:
            groups[rb] = ra
            if rb in color_map:
                pass  # ra keeps its color
        else:
            groups[ra] = rb

    text = slice_bytes.decode("utf-8", errors="replace")
    known = set(groups.keys())
    prev_len = -1

    while len(known) != prev_len:
        prev_len = len(known)
        alt = "|".join(re.escape(n) for n in known)
        # Forward: known nick → new nick
        for m in _nc_front_re(alt).finditer(text):
            old, new = m.group("oldnick").lower(), m.group("newnick").lower()
            if new not in groups:
                groups[new] = new
            union(old, new)
            known.add(new)
        # Backward: some nick → known nick
        for m in _nc_back_re(alt).finditer(text):
            old, new = m.group("oldnick").lower(), m.group("newnick").lower()
            if old not in groups:
                groups[old] = old
            union(old, new)
            known.add(old)

    # Materialise Identity objects: one per root
    root_to_aliases: dict[str, set[str]] = {}
    for nick in known:
        root = find_root(nick)
        root_to_aliases.setdefault(root, set()).add(nick)

    used_colors: set[int] = set(color_map.values())
    identities: list[Identity] = []
    for root, aliases in root_to_aliases.items():
        if root in color_map:
            cidx = color_map[root]
        else:
            cidx = assign_color(used_colors)
            used_colors.add(cidx)
        canonical = next((n for n in seed_nicks if n.lower() == root), root)
        is_traced = any(n.lower() in {s.lower() for s in seed_nicks} for n in aliases)
        identities.append(
            make_identity(canonical, aliases, cidx, is_traced=is_traced, source="explicit")
        )

    return identities


def expand_participants(
    events: list[LogEvent],
    identities: list[Identity],
    participant_window: int = DEFAULT_PARTICIPANT_WINDOW_SECS,
) -> tuple[list[Identity], list[Suggestion]]:
    """Auto-add nicks that mention/reply to traced identities; suggest indirect participants."""
    traced_nicks: set[str] = set()
    for ident in identities:
        traced_nicks |= ident.aliases

    used_colors: set[int] = {i.color_index for i in identities}
    new_identities = list(identities)
    suggestion_counts: dict[str, list[int]] = {}

    # Reply detection: nick starts message with "othernick: " or "othernick, "
    _reply_re = re.compile(
        r"^(?P<target>" + _NICK_CHARS + r")[,:]\s",
        re.IGNORECASE,
    )

    def is_traced(nick: str) -> bool:
        return nick.lower() in traced_nicks

    def add_participant(nick: str, source: str) -> None:
        nick_l = nick.lower()
        if nick_l in traced_nicks:
            return
        traced_nicks.add(nick_l)
        cidx = assign_color(used_colors)
        used_colors.add(cidx)
        new_identities.append(
            make_identity(nick, {nick_l}, cidx, is_traced=False, source=source)
        )

    message_events = [e for e in events if e.type in (EventType.MESSAGE, EventType.ACTION)]

    for ev in message_events:
        if ev.nick is None or ev.text is None:
            continue
        nick_l = ev.nick.lower()

        if is_traced(ev.nick):
            # Check if message mentions another nick
            for token in re.findall(_NICK_CHARS, ev.text):
                if token.lower() in traced_nicks and token.lower() != nick_l:
                    continue  # already known
                # Auto-add if the mention target replies to this nick (handled below)

            # Reply detection: does this message start with "target: "?
            if m := _reply_re.match(ev.text):
                target = m.group("target")
                if not is_traced(target):
                    # Check if target has spoken in the slice
                    if any(
                        e.nick and e.nick.lower() == target.lower()
                        for e in message_events
                    ):
                        add_participant(target, "reply")
        else:
            # Nick is not traced: check if they mention/reply to a traced nick
            if m := _reply_re.match(ev.text):
                target = m.group("target")
                if is_traced(target):
                    add_participant(ev.nick, "reply")
                    continue

            # Check body for mentions of traced nicks
            for token in re.findall(_NICK_CHARS, ev.text):
                if is_traced(token):
                    add_participant(ev.nick, "mention")
                    break

    # Suggestion: nicks not yet traced that speak within `participant_window` seconds
    # of a traced message
    from datetime import timedelta as _td

    window = _td(seconds=participant_window)
    traced_ts = [ev.ts for ev in message_events if is_traced(ev.nick or "")]

    for ev in message_events:
        if ev.nick is None or is_traced(ev.nick):
            continue
        nick_l = ev.nick.lower()
        # Check if this message falls within window of any traced message
        for tts in traced_ts:
            if abs((ev.ts - tts).total_seconds()) <= participant_window:
                suggestion_counts.setdefault(nick_l, []).append(ev.line_number)
                break

    suggestions = [
        Suggestion(nick=nick, score=len(lines), sample_lines=lines[:5])
        for nick, lines in sorted(
            suggestion_counts.items(), key=lambda kv: -len(kv[1])
        )
    ]

    return new_identities, suggestions
