from __future__ import annotations

from .defaults import DEFAULT_NICK_COLORS
from .model import Identity


def make_identity(
    canonical: str,
    aliases: set[str],
    color_index: int,
    is_traced: bool,
    source: str,
) -> Identity:
    return Identity(
        canonical=canonical,
        aliases={a.lower() for a in aliases},
        color_index=color_index,
        is_traced=is_traced,
        source=source,
    )


def assign_color(used_indices: set[int]) -> int:
    """Return the first palette index not already in use."""
    for idx in range(len(DEFAULT_NICK_COLORS)):
        if idx not in used_indices:
            return idx
    # Wrap around if palette is exhausted
    return len(used_indices) % len(DEFAULT_NICK_COLORS)


def nick_to_identity(identities: list[Identity], nick: str) -> Identity | None:
    """Find the Identity that owns this nick (case-insensitive)."""
    nick_lower = nick.lower()
    for ident in identities:
        if nick_lower in ident.aliases:
            return ident
    return None
