from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Input, Label
from rich.text import Text

from ..model import Identity, LogEvent
from ..render import render_event

_HIGHLIGHT_STYLE = "on yellow black bold"
_CURRENT_MATCH_STYLE = "on bright_yellow black bold"


class TranscriptPanel(Widget):
    """
    Scrollable colorized transcript.

    Two independent modes (mutually exclusive):
      - Filter (f): show only lines containing the term.
      - Search (/): show all lines, highlight matches, navigate with ▲/▼.
    """

    class ModeChanged(Message):
        def __init__(self, mode: str) -> None:
            super().__init__()
            self.mode = mode  # "normal" | "filter" | "search"

    def __init__(
        self,
        events: list[LogEvent],
        identities: list[Identity],
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._events = events
        self._identities = list(identities)
        self._hidden: set[str] = set()

        self._rendered: list[tuple[LogEvent, Text]] = []
        self._labels: list[Label] = []

        self._mode: str = "normal"
        self._filter_term: str = ""
        self._search_term: str = ""
        self._matches: list[int] = []       # indices into _rendered
        self._match_cursor: int = 0

    # ── Compose ──────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="transcript-scroll")
        with Horizontal(id="filter-bar"):
            yield Label("Filter ", classes="bar-label")
            yield Input(id="filter-input", placeholder="type to filter lines…")
        with Horizontal(id="search-bar"):
            yield Label("Search ", classes="bar-label")
            yield Input(id="search-input", placeholder="type to search…")
            yield Label("", id="match-count", classes="match-count")
            yield Button("▲", id="prev-btn", classes="nav-btn")
            yield Button("▼", id="next-btn", classes="nav-btn")

    def on_mount(self) -> None:
        self._pre_render()
        self._build_labels()
        self.query_one("#filter-bar").display = False
        self.query_one("#search-bar").display = False

    # ── Internal rendering ────────────────────────────────────────────────

    def _pre_render(self) -> None:
        self._rendered = []
        for ev in self._events:
            t = render_event(ev, self._identities)
            if t is not None:
                self._rendered.append((ev, t))

    def _build_labels(self) -> None:
        scroll = self.query_one("#transcript-scroll", VerticalScroll)
        scroll.remove_children()
        self._labels = []
        new_labels = []
        for i, (ev, text) in enumerate(self._rendered):
            lbl = Label(text, id=f"tline-{i}", classes="transcript-line")
            self._labels.append(lbl)
            new_labels.append(lbl)
        if new_labels:
            scroll.mount(*new_labels)

    def _base_text(self, ev: LogEvent, text: Text) -> Text:
        """Return a copy of the base rendered text with hidden-nick dimming applied."""
        t = text.copy()
        if ev.nick and ev.nick.lower() in self._hidden:
            t.stylize("dim")
        return t

    def _highlight_term(self, text: Text, term: str, current: bool = False) -> Text:
        """Return a copy of text with all occurrences of term highlighted."""
        result = text.copy()
        plain_lower = result.plain.lower()
        term_lower = term.lower()
        style = _CURRENT_MATCH_STYLE if current else _HIGHLIGHT_STYLE
        pos = 0
        while True:
            idx = plain_lower.find(term_lower, pos)
            if idx == -1:
                break
            result.stylize(style, idx, idx + len(term))
            pos = idx + len(term)
        return result

    def _refresh_labels(self) -> None:
        """Reapply filter/search/hidden state to all labels without rebuilding."""
        filter_lower = self._filter_term.lower()
        search_lower = self._search_term.lower()
        self._matches = []

        for i, (ev, base) in enumerate(self._rendered):
            if i >= len(self._labels):
                break
            lbl = self._labels[i]
            display_text = self._base_text(ev, base)
            plain_lower = display_text.plain.lower()

            if filter_lower:
                # Filter mode: show/hide only
                lbl.display = filter_lower in plain_lower
                lbl.update(display_text)
                continue

            lbl.display = True

            if search_lower and search_lower in plain_lower:
                self._matches.append(i)
                # Current match gets a different highlight colour
                is_current = (len(self._matches) - 1) == self._match_cursor
                lbl.update(self._highlight_term(display_text, search_lower, current=is_current))
            else:
                lbl.update(display_text)

        self._update_match_counter()

    def _update_match_counter(self) -> None:
        try:
            mc = self.query_one("#match-count", Label)
        except Exception:
            return
        count = len(self._matches)
        if self._search_term and count > 0:
            mc.update(f"{self._match_cursor + 1}/{count}")
        elif self._search_term:
            mc.update("0/0")
        else:
            mc.update("")

    def _scroll_to_current_match(self, animate: bool = True) -> None:
        if not self._matches:
            return
        idx = self._matches[self._match_cursor]
        if idx < len(self._labels):
            self._labels[idx].scroll_visible(animate=animate)

    # ── Public API (called by app.py) ─────────────────────────────────────

    def update_identities(self, identities: list[Identity]) -> None:
        self._identities = list(identities)
        self._pre_render()
        self._build_labels()
        self._apply_current_mode()

    def set_hidden(self, hidden: set[str]) -> None:
        self._hidden = hidden
        self._refresh_labels()

    def open_filter(self) -> None:
        self._close_bars()
        self._mode = "normal"
        self._search_term = ""
        self._filter_term = ""
        self._refresh_labels()

        self._mode = "filter"
        self.query_one("#filter-bar").display = True
        inp = self.query_one("#filter-input", Input)
        inp.value = ""
        inp.focus()
        self.post_message(self.ModeChanged("filter"))

    def open_search(self) -> None:
        self._close_bars()
        self._mode = "normal"
        self._filter_term = ""
        self._search_term = ""
        self._matches = []
        self._match_cursor = 0
        self._refresh_labels()

        self._mode = "search"
        self.query_one("#search-bar").display = True
        inp = self.query_one("#search-input", Input)
        inp.value = ""
        inp.focus()
        self.post_message(self.ModeChanged("search"))

    def close_bars(self) -> None:
        """Close whichever bar is open and return to normal mode."""
        self._close_bars()
        self.post_message(self.ModeChanged("normal"))

    def next_match(self) -> None:
        if not self._matches:
            return
        prev = self._match_cursor
        self._match_cursor = (self._match_cursor + 1) % len(self._matches)
        self._rehighlight_match(prev)
        self._rehighlight_match(self._match_cursor)
        self._scroll_to_current_match()
        self._update_match_counter()

    def prev_match(self) -> None:
        if not self._matches:
            return
        prev = self._match_cursor
        self._match_cursor = (self._match_cursor - 1) % len(self._matches)
        self._rehighlight_match(prev)
        self._rehighlight_match(self._match_cursor)
        self._scroll_to_current_match()
        self._update_match_counter()

    def _rehighlight_match(self, cursor: int) -> None:
        """Toggle current/normal highlight for a single match without full refresh."""
        if cursor >= len(self._matches):
            return
        idx = self._matches[cursor]
        if idx >= len(self._rendered) or idx >= len(self._labels):
            return
        ev, base = self._rendered[idx]
        display_text = self._base_text(ev, base)
        is_current = (cursor == self._match_cursor)
        self._labels[idx].update(
            self._highlight_term(display_text, self._search_term, current=is_current)
        )

    # ── Internal helpers ──────────────────────────────────────────────────

    def _close_bars(self) -> None:
        for bar_id in ("#filter-bar", "#search-bar"):
            self.query_one(bar_id).display = False
        self._mode = "normal"
        self._filter_term = ""
        self._search_term = ""
        self._matches = []
        self._match_cursor = 0
        self._refresh_labels()

    def _apply_current_mode(self) -> None:
        """Re-run active mode after identities/hidden change."""
        if self._mode == "filter" and self._filter_term:
            self._refresh_labels()
        elif self._mode == "search" and self._search_term:
            old_cursor = self._match_cursor
            self._match_cursor = 0
            self._refresh_labels()
            if self._matches:
                self._match_cursor = min(old_cursor, len(self._matches) - 1)
                self._scroll_to_current_match(animate=False)
        else:
            self._refresh_labels()

    # ── Event handlers ────────────────────────────────────────────────────

    @on(Input.Changed, "#filter-input")
    def _on_filter_changed(self, event: Input.Changed) -> None:
        self._filter_term = event.value
        self._refresh_labels()

    @on(Input.Changed, "#search-input")
    def _on_search_changed(self, event: Input.Changed) -> None:
        self._search_term = event.value
        self._match_cursor = 0
        self._refresh_labels()
        self._scroll_to_current_match(animate=False)

    @on(Input.Submitted, "#search-input")
    def _on_search_submitted(self, _: Input.Submitted) -> None:
        # Move focus to the scroll widget so n/N/shift+N bindings fire instead
        # of being consumed as text by the Input.
        self.query_one("#transcript-scroll").focus()

    @on(Button.Pressed, "#next-btn")
    def _on_next(self, event: Button.Pressed) -> None:
        self.next_match()
        event.stop()

    @on(Button.Pressed, "#prev-btn")
    def _on_prev(self, event: Button.Pressed) -> None:
        self.prev_match()
        event.stop()

    def on_key(self, event) -> None:
        if event.key == "escape":
            active = (
                self._mode == "filter"
                and self.query_one("#filter-bar").display
            ) or (
                self._mode == "search"
                and self.query_one("#search-bar").display
            )
            if active:
                self.close_bars()
                self.query_one("#transcript-scroll").focus()
                event.stop()
