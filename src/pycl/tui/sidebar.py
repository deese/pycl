from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Label, ListItem, ListView
from rich.text import Text

from ..defaults import DEFAULT_NICK_COLORS
from ..model import Identity, Suggestion


def _color_val(idx: int) -> int:
    return DEFAULT_NICK_COLORS[idx % len(DEFAULT_NICK_COLORS)]


class IdentityRow(Widget):
    """One row in the identity list: colored dot, nick name, toggle."""

    class Toggled(Message):
        def __init__(self, identity: Identity, visible: bool) -> None:
            super().__init__()
            self.identity = identity
            self.visible = visible

    def __init__(self, identity: Identity, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.identity = identity
        self._visible = True

    def compose(self) -> ComposeResult:
        cv = _color_val(self.identity.color_index)
        dot = Text("●", style=f"color({cv})")
        yield Label(dot, classes="nick-color-dot")
        label = identity_label(self.identity)
        yield Label(label, classes="nick-label")
        yield Button("on", id="toggle", classes="nick-toggle")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self._visible = not self._visible
        btn = self.query_one("#toggle", Button)
        btn.label = "on" if self._visible else "off"
        btn.styles.color = "green" if self._visible else "red"
        self.post_message(IdentityRow.Toggled(self.identity, self._visible))
        event.stop()


def identity_label(identity: Identity) -> Text:
    cv = _color_val(identity.color_index)
    t = Text()
    t.append(identity.canonical, style=f"color({cv})")
    if len(identity.aliases) > 1:
        others = sorted(identity.aliases - {identity.canonical.lower()})
        t.append(f" +{len(others)}", style="dim")
    return t


class SuggestionRow(Widget):
    """One suggestion: nick, score, accept/discard buttons."""

    class Accepted(Message):
        def __init__(self, suggestion: Suggestion) -> None:
            super().__init__()
            self.suggestion = suggestion

    class Discarded(Message):
        def __init__(self, suggestion: Suggestion) -> None:
            super().__init__()
            self.suggestion = suggestion

    def __init__(self, suggestion: Suggestion, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.suggestion = suggestion

    def compose(self) -> ComposeResult:
        label = Text()
        label.append(self.suggestion.nick, style="bold")
        label.append(f" ({self.suggestion.score})", style="dim")
        yield Label(label, classes="sug-label")
        yield Button("✓", id="accept", classes="sug-btn sug-accept")
        yield Button("✗", id="discard", classes="sug-btn sug-discard")

    @on(Button.Pressed, "#accept")
    def _accept(self, event: Button.Pressed) -> None:
        self.post_message(SuggestionRow.Accepted(self.suggestion))
        event.stop()

    @on(Button.Pressed, "#discard")
    def _discard(self, event: Button.Pressed) -> None:
        self.post_message(SuggestionRow.Discarded(self.suggestion))
        event.stop()


class SidebarPanel(Widget):
    """Right sidebar: identity list + suggestion tray."""

    def __init__(
        self,
        identities: list[Identity],
        suggestions: list[Suggestion],
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._identities = list(identities)
        self._suggestions = list(suggestions)

    def compose(self) -> ComposeResult:
        with Widget(id="identity-section"):
            yield Label("Identities", id="identity-header")
            rows = [IdentityRow(i) for i in self._identities]
            yield ListView(*[ListItem(r) for r in rows], id="identity-list")
        with Widget(id="suggestion-section"):
            yield Label("Suggestions", id="suggestion-header")
            sug_rows = [SuggestionRow(s) for s in self._suggestions]
            yield ListView(*[ListItem(r) for r in sug_rows], id="suggestion-list")

    def add_identity(self, identity: Identity) -> None:
        """Add a newly accepted suggestion to the identity list."""
        self._identities.append(identity)
        lst = self.query_one("#identity-list", ListView)
        row = IdentityRow(identity)
        lst.mount(ListItem(row))

    def remove_suggestion(self, nick: str) -> None:
        """Remove a suggestion row by nick (after accept or discard)."""
        for item in self.query("#suggestion-list ListItem"):
            row = item.query_one(SuggestionRow)
            if row.suggestion.nick == nick:
                item.remove()
                break
