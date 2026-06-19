from __future__ import annotations

from pathlib import Path

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Header, Input, Label, ListItem, ListView, Static
from rich.text import Text

from ..config import get_chat_height, get_model, load_env
from ..defaults import (
    CHAT_HEIGHT_MAX,
    CHAT_HEIGHT_MIN,
    CHAT_HEIGHT_STEP,
    DEFAULT_LLM_MODEL,
)
from ..model import Identity, LogEvent, Suggestion
from ..sentiment import SentimentResult
from .chat import BottomPanel
from .sidebar import IdentityRow, SidebarPanel, SuggestionRow
from .transcript import TranscriptPanel


class PromptSelector(ModalScreen[tuple[str, str | None] | None]):
    """Runtime prompt picker. Dismisses with (name, text|None) or None on cancel."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, current_name: str) -> None:
        super().__init__()
        self._current_name = current_name
        self._entries: list[tuple[str, str | None]] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="ps-dialog"):
            yield Label("System prompt", id="ps-title")
            yield ListView(id="ps-list")
            yield Static("", id="ps-preview")
            yield Label("Enter select  ·  Esc cancel", id="ps-hint")

    def on_mount(self) -> None:
        self._entries = self._discover()
        lv = self.query_one("#ps-list", ListView)
        for name, _ in self._entries:
            marker = "  [dim]●[/dim]" if name == self._current_name else ""
            lv.append(ListItem(Label(f"{name}{marker}")))
        lv.focus()
        self._update_preview(0)

    def _discover(self) -> list[tuple[str, str | None]]:
        from ..config import get_prompt_file

        entries: list[tuple[str, str | None]] = [
            ("Built-in — forensic analysis", None),
        ]
        prompts_dir = Path.cwd() / "prompts"
        if prompts_dir.is_dir():
            for p in sorted(prompts_dir.glob("*.md")):
                try:
                    entries.append((p.stem.replace("_", " ").title(), p.read_text(encoding="utf-8")))
                except OSError:
                    pass
        pf = get_prompt_file()
        if pf and pf.exists():
            existing = {name for name, _ in entries}
            cname = f"Env: {pf.name}"
            if cname not in existing:
                try:
                    entries.append((cname, pf.read_text(encoding="utf-8")))
                except OSError:
                    pass
        return entries

    def _update_preview(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._entries):
            return
        from ..llm import resolve_system_prompt
        _, text = self._entries[idx]
        lines = resolve_system_prompt(text).splitlines()
        preview = "\n".join(lines[:8])
        self.query_one("#ps-preview", Static).update(Text(preview))

    @on(ListView.Highlighted)
    def _on_highlighted(self, event: ListView.Highlighted) -> None:
        idx = self.query_one("#ps-list", ListView).index
        if idx is not None:
            self._update_preview(idx)

    @on(ListView.Selected)
    def _on_selected(self, event: ListView.Selected) -> None:
        idx = self.query_one("#ps-list", ListView).index
        if idx is not None and idx < len(self._entries):
            self.dismiss(self._entries[idx])

    def action_cancel(self) -> None:
        self.dismiss(None)


class AddNickDialog(ModalScreen[str | None]):
    """Modal for adding a new nick to trace."""

    DEFAULT_CSS = """
    AddNickDialog {
        align: center middle;
    }
    #dialog-box {
        width: 50;
        height: 9;
        border: round $accent;
        padding: 1 2;
        background: $surface;
        layout: vertical;
    }
    #dialog-title { text-style: bold; height: 1; margin-bottom: 1; }
    #nick-input   { height: 3; }
    #dialog-buttons { height: 3; layout: horizontal; align: right middle; }
    #btn-cancel { margin-right: 1; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog-box"):
            yield Label("Add nick to trace", id="dialog-title")
            yield Input(id="nick-input", placeholder="nick name…")
            with Horizontal(id="dialog-buttons"):
                yield Button("Cancel", id="btn-cancel", variant="default")
                yield Button("Add", id="btn-ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#nick-input").focus()

    @on(Button.Pressed, "#btn-ok")
    def _confirm(self, event: Button.Pressed) -> None:
        nick = self.query_one("#nick-input", Input).value.strip()
        self.dismiss(nick if nick else None)

    @on(Button.Pressed, "#btn-cancel")
    def _cancel(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    @on(Input.Submitted, "#nick-input")
    def _submit(self, event: Input.Submitted) -> None:
        nick = event.value.strip()
        self.dismiss(nick if nick else None)

    def on_key(self, event) -> None:
        if event.key == "escape":
            self.dismiss(None)


class PyclApp(App):
    CSS_PATH = Path(__file__).parent / "styles.tcss"

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("f", "open_filter", "Filter"),
        Binding("/", "open_search", "Search"),
        Binding("n", "next_match", "Next"),
        Binding("shift+n", "prev_match", "Prev"),
        Binding("a", "add_nick", "Add nick"),
        Binding("p", "open_prompt_selector", "Prompt"),
        Binding("ctrl+l", "analyze_llm", "LLM analyze"),
        Binding("e", "export_html", "Export HTML"),
        Binding("plus", "grow_chat", "Chat +"),
        Binding("minus", "shrink_chat", "Chat -"),
    ]

    # Reactive height drives the bottom panel CSS height
    chat_height: reactive[int] = reactive(13)

    def __init__(
        self,
        events: list[LogEvent],
        identities: list[Identity],
        suggestions: list[Suggestion],
        sentiment: SentimentResult,
        model: str = DEFAULT_LLM_MODEL,
        system_prompt: str | None = None,
    ) -> None:
        super().__init__()
        self._events = list(events)
        self._identities = list(identities)
        self._suggestions = list(suggestions)
        self._sentiment = sentiment
        self._model = model
        self._system_prompt = system_prompt
        self._prompt_name: str = (
            "Built-in — forensic analysis" if system_prompt is None else "Custom"
        )
        self._hidden_nicks: set[str] = set()
        # Load height from .env / env var (already loaded by cli.py but safe to call again)
        self.chat_height = get_chat_height(13)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="workspace"):
            yield TranscriptPanel(
                self._events,
                self._identities,
                id="transcript-panel",
            )
            yield SidebarPanel(
                self._identities,
                self._suggestions,
                id="sidebar",
            )
        yield BottomPanel(
            self._events,
            self._identities,
            self._sentiment,
            self._model,
            system_prompt=self._system_prompt,
            id="bottom-panel",
        )
        yield Footer()

    def on_mount(self) -> None:
        self._apply_chat_height(self.chat_height)
        self._fetch_token_estimate()

    def watch_chat_height(self, new_height: int) -> None:
        self._apply_chat_height(new_height)

    @work(thread=True)
    def _fetch_token_estimate(self) -> None:
        from ..llm import estimate_input_tokens, fetch_model_pricing, resolve_system_prompt
        from ..render import render_event

        transcript = "\n".join(
            t.plain for ev in self._events
            if (t := render_event(ev, self._identities)) is not None
        )
        sp = resolve_system_prompt(self._system_prompt)
        tokens = estimate_input_tokens(sp, transcript)
        self.call_from_thread(
            self.notify,
            f"~{tokens:,} input tokens  ·  {self._model}",
            title="Token estimate",
            timeout=10,
        )

        pricing = fetch_model_pricing(self._model)
        if pricing:
            per_m = pricing["prompt"] * 1_000_000
            cost = tokens * pricing["prompt"]
            msg = (
                f"Input ${per_m:.4f}/M  →  ~${cost:.5f}"
                if per_m > 0
                else "Input: free"
            )
            self.call_from_thread(self.notify, msg, title="Cost estimate", timeout=12)

    def _apply_chat_height(self, height: int) -> None:
        try:
            bottom = self.query_one("#bottom-panel", BottomPanel)
            bottom.styles.height = height
        except Exception:
            pass  # Widget may not be mounted yet during init

    # ── Identity toggle ───────────────────────────────────────────────────

    def on_identity_row_toggled(self, event: IdentityRow.Toggled) -> None:
        nicks = event.identity.aliases
        if event.visible:
            self._hidden_nicks -= nicks
        else:
            self._hidden_nicks |= nicks
        self.query_one("#transcript-panel", TranscriptPanel).set_hidden(self._hidden_nicks)

    # ── Suggestion accept / discard ───────────────────────────────────────

    def on_suggestion_row_accepted(self, event: SuggestionRow.Accepted) -> None:
        self._accept_suggestion(event.suggestion)

    def on_suggestion_row_discarded(self, event: SuggestionRow.Discarded) -> None:
        self.query_one("#sidebar", SidebarPanel).remove_suggestion(event.suggestion.nick)

    def _accept_suggestion(self, sug: Suggestion) -> None:
        from ..identity import assign_color, make_identity

        used = {i.color_index for i in self._identities}
        cidx = assign_color(used)
        new_ident = make_identity(
            sug.nick, {sug.nick.lower()}, cidx, is_traced=False, source="suggested"
        )
        self._identities.append(new_ident)

        sidebar = self.query_one("#sidebar", SidebarPanel)
        sidebar.remove_suggestion(sug.nick)
        sidebar.add_identity(new_ident)

        transcript = self.query_one("#transcript-panel", TranscriptPanel)
        transcript.update_identities(self._identities)

        bottom = self.query_one("#bottom-panel", BottomPanel)
        bottom.update_identities(self._identities)

    # ── Bindings ──────────────────────────────────────────────────────────

    def action_open_filter(self) -> None:
        self.query_one("#transcript-panel", TranscriptPanel).open_filter()

    def action_open_search(self) -> None:
        self.query_one("#transcript-panel", TranscriptPanel).open_search()

    def action_next_match(self) -> None:
        self.query_one("#transcript-panel", TranscriptPanel).next_match()

    def action_prev_match(self) -> None:
        self.query_one("#transcript-panel", TranscriptPanel).prev_match()

    def action_add_nick(self) -> None:
        self.push_screen(AddNickDialog(), self._on_add_nick_result)

    def action_open_prompt_selector(self) -> None:
        bp = self.query_one("#bottom-panel", BottomPanel)
        if bp.busy:
            self.notify("Wait for the LLM to finish before switching prompts.", severity="warning", timeout=3)
            return
        self.push_screen(PromptSelector(self._prompt_name), self._on_prompt_selected)

    def _on_prompt_selected(self, result: tuple[str, str | None] | None) -> None:
        if result is None:
            return
        name, prompt_text = result
        self._prompt_name = name
        self._system_prompt = prompt_text
        self.query_one("#bottom-panel", BottomPanel).reset_session(prompt_text)
        self.notify(f"Prompt: {name}", title="Session reset", timeout=5)
        self._fetch_token_estimate()

    def _on_add_nick_result(self, nick: str | None) -> None:
        if not nick:
            return
        from ..model import Suggestion as Sug
        self._accept_suggestion(Sug(nick=nick, score=0))

    def action_analyze_llm(self) -> None:
        self.query_one("#bottom-panel", BottomPanel).run_oneshot_analysis()

    def action_export_html(self) -> None:
        from rich.console import Console
        from ..render import render_transcript

        export_console = Console(record=True, width=160)
        render_transcript(self._events, self._identities, export_console)
        html = export_console.export_html()
        out = Path("pycl_export.html")
        out.write_text(html, encoding="utf-8")
        self.notify(f"Exported to {out.resolve()}", severity="information")

    def action_grow_chat(self) -> None:
        self.chat_height = min(self.chat_height + CHAT_HEIGHT_STEP, CHAT_HEIGHT_MAX)
        self.notify(f"Chat panel: {self.chat_height} lines", timeout=1)

    def action_shrink_chat(self) -> None:
        self.chat_height = max(self.chat_height - CHAT_HEIGHT_STEP, CHAT_HEIGHT_MIN)
        self.notify(f"Chat panel: {self.chat_height} lines", timeout=1)
