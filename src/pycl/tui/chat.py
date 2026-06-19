from __future__ import annotations

from textual import on, work
from textual.app import ComposeResult
from textual.message import Message
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Button, Input, Label, LoadingIndicator, RichLog
from textual.containers import Horizontal
from rich.text import Text

from ..defaults import DEFAULT_LLM_MODEL
from ..model import Identity, LogEvent
from ..render import render_event
from ..sentiment import SentimentResult


def _transcript_plain(events: list[LogEvent], identities: list[Identity]) -> str:
    lines = []
    for ev in events:
        t = render_event(ev, identities)
        if t is not None:
            lines.append(t.plain)
    return "\n".join(lines)


class BottomPanel(Widget):
    """Sentiment summary (left) + LLM chat with streaming (right)."""

    busy: reactive[bool] = reactive(False, layout=True)

    def __init__(
        self,
        events: list[LogEvent],
        identities: list[Identity],
        sentiment: SentimentResult,
        model: str = DEFAULT_LLM_MODEL,
        system_prompt: str | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self._events = events
        self._identities = list(identities)
        self._sentiment = sentiment
        self._model = model
        self._system_prompt = system_prompt
        self._chat_session = None
        self._transcript_text: str = ""

    # ── Layout ────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        with Widget(id="sentiment-section"):
            yield Label("Sentiment", id="sentiment-title")
            s = self._sentiment
            label_style = {
                "positive": "green",
                "neutral": "yellow",
                "negative": "red",
                "hostile": "bold red",
            }.get(s.label, "white")
            yield Label(
                Text.assemble(("Label: ", "dim"), (s.label, label_style)),
                classes="sentiment-row",
            )
            yield Label(
                Text.assemble(("Score: ", "dim"), (f"{s.score:+.3f}", "white")),
                classes="sentiment-row",
            )
            yield Label(
                Text.assemble(("Backend: ", "dim"), (s.backend, "dim")),
                classes="sentiment-row",
            )
            if s.user_ratings:
                negative = [
                    r for r in sorted(s.user_ratings.values(), key=lambda r: r.score)
                    if r.label in ("negative", "hostile")
                ]
                display = negative if negative else sorted(
                    s.user_ratings.values(), key=lambda r: r.score
                )[:4]
                for r in display:
                    color = "bold red" if r.label == "hostile" else "red"
                    yield Label(
                        Text.assemble(
                            (f"  {r.nick}: ", "dim"),
                            (f"{r.score:+.3f} ({r.label})", color),
                        ),
                        classes="sentiment-row",
                    )
            elif s.per_nick:
                for nick, sc in sorted(s.per_nick.items(), key=lambda kv: kv[1])[:4]:
                    yield Label(
                        Text.assemble(
                            (f"  {nick}: ", "dim"),
                            (f"{sc:+.3f}", "green" if sc >= 0 else "red"),
                        ),
                        classes="sentiment-row",
                    )

        with Widget(id="chat-section"):
            yield RichLog(id="chat-log", highlight=False, markup=False, wrap=True)
            with Horizontal(id="thinking-row"):
                yield LoadingIndicator(id="spinner")
                yield Label("Thinking…", id="thinking-label")
            with Horizontal(id="chat-input-row"):
                yield Input(id="chat-input", placeholder="Ask the LLM… (Enter to send)")
                yield Button("Analyze", id="analyze-btn", variant="primary")

    def on_mount(self) -> None:
        self._transcript_text = _transcript_plain(self._events, self._identities)
        self.query_one("#thinking-row").display = False
        from ..config import get_sentiment_width
        self.query_one("#sentiment-section").styles.width = get_sentiment_width()

    # ── Reactive watcher: lock / unlock UI ───────────────────────────────

    def watch_busy(self, is_busy: bool) -> None:
        self.query_one("#analyze-btn", Button).disabled = is_busy
        self.query_one("#chat-input", Input).disabled = is_busy
        self.query_one("#thinking-row").display = is_busy

    def _set_busy(self, value: bool) -> None:
        """Called from worker thread via app.call_from_thread."""
        self.busy = value

    # ── Public API ────────────────────────────────────────────────────────

    def reset_session(self, system_prompt: str | None) -> None:
        """Discard the current chat session and clear the log (called on prompt change)."""
        self._system_prompt = system_prompt
        self._chat_session = None
        self.query_one("#chat-log", RichLog).clear()

    def update_identities(self, identities: list[Identity]) -> None:
        self._identities = list(identities)
        self._transcript_text = _transcript_plain(self._events, self._identities)

    def run_oneshot_analysis(self) -> None:
        """Trigger a forensic one-shot analysis (Ctrl+L binding or Analyze button)."""
        if self.busy:
            self.app.notify("LLM already processing, please wait…", severity="warning", timeout=3)
            return
        self.busy = True
        log = self.query_one("#chat-log", RichLog)
        log.write(Text("── Forensic analysis ──", style="bold yellow"))
        self._stream_llm_oneshot(self._transcript_text)

    # ── Event handlers ────────────────────────────────────────────────────

    @on(Input.Submitted, "#chat-input")
    def _on_chat_submit(self, event: Input.Submitted) -> None:
        if self.busy:
            self.app.notify("LLM already processing, please wait…", severity="warning", timeout=3)
            return
        msg = event.value.strip()
        if not msg:
            return
        self.busy = True
        self.query_one("#chat-input", Input).value = ""
        log = self.query_one("#chat-log", RichLog)
        log.write(Text.assemble(("You: ", "bold cyan"), (msg, "white")))
        self._stream_llm_chat(msg)

    @on(Button.Pressed, "#analyze-btn")
    def _on_analyze(self, event: Button.Pressed) -> None:
        self.run_oneshot_analysis()

    # ── Workers (background threads) ─────────────────────────────────────

    def _flush_stream(self, gen, log: RichLog) -> None:
        """Drain a streaming generator into the RichLog one complete line at a time.

        RichLog.write() appends a newline after every call, so flushing mid-line
        would visually split tokens that belong together (e.g. 'AC' / 'CIÓN').
        We buffer until we see a newline, then write each complete line separately.
        """
        buf = ""
        for chunk in gen:
            buf += chunk
            if "\n" in buf:
                lines = buf.split("\n")
                for line in lines[:-1]:
                    self.app.call_from_thread(log.write, Text(line))
                buf = lines[-1]  # keep the incomplete tail
        if buf:
            self.app.call_from_thread(log.write, Text(buf))

    @work(thread=True, exclusive=False)
    def _stream_llm_oneshot(self, transcript: str) -> None:
        log = self.query_one("#chat-log", RichLog)
        try:
            from ..llm import analyze_oneshot
            self._flush_stream(analyze_oneshot(transcript, model=self._model, system_prompt=self._system_prompt), log)
        except EnvironmentError as e:
            self.app.call_from_thread(log.write, Text(f"[config error] {e}", style="red"))
        except Exception as e:
            self.app.call_from_thread(log.write, Text(f"[error] {e}", style="red"))
        finally:
            self.app.call_from_thread(self._set_busy, False)

    @work(thread=True, exclusive=False)
    def _stream_llm_chat(self, user_msg: str) -> None:
        log = self.query_one("#chat-log", RichLog)
        try:
            from ..llm import ChatSession
            if self._chat_session is None:
                self._chat_session = ChatSession(self._transcript_text, model=self._model, system_prompt=self._system_prompt)
            self.app.call_from_thread(log.write, Text("LLM: ", style="bold green"))
            self._flush_stream(self._chat_session.send(user_msg), log)
        except EnvironmentError as e:
            self.app.call_from_thread(log.write, Text(f"[config error] {e}", style="red"))
        except Exception as e:
            self.app.call_from_thread(log.write, Text(f"[error] {e}", style="red"))
        finally:
            self.app.call_from_thread(self._set_busy, False)
