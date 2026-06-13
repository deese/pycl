# pycl v2 — Architecture and contracts

Technical reference document for the implementation. Contains exact contracts (log format, data model, module interfaces, cache, CLI, `pyrg` change, LLM prompt). The stage-by-stage roadmap is in `STAGES.md`; the high-level overview is in `PLAN.md`.

> **Note for implementers:** everything described here is anchored in real samples from `pycl/#madrid.04.2025.log`. Do not reinvent the parsing: the format is tab-separated and must be parsed by tabs, not with greedy regexes over the full line.

---

## 0. Project layout

```
D:\devel\pycl\
├── src/pycl/          TARGET: all new v2 code lives here (src-layout)
├── pycl/              REFERENCE-ONLY: old prototype. DO NOT modify. Also contains
│                      the test log #madrid.04.2025.log
├── docs/              ARCHITECTURE.md (this file), STAGES.md
├── PLAN.md
└── pyproject.toml     configured in src-layout (packages = src/pycl)
```

- The new package is `pycl` and lives in `src/pycl/`. `pyproject.toml` must use src-layout so that `import pycl` resolves to the new code.
- The `pycl/` directory (prototype) is kept **as reference only** for porting concrete logic: `pycl/rg.py` (`update_nick_changes`, `ColorLine`), `pycl/defaults.py` (color palette). **Do not edit anything under `pycl/`.**
- Paths to `pycl/rg.py`, `pycl/defaults.py`, etc. in this document always refer to the reference prototype, not files in the new package.
- The test log is at `pycl/#madrid.04.2025.log`.

---

## 1. Log format (weechat tab-separated)

### 1.1. Line structure

Every line has exactly the shape:

```
<timestamp>\t<field2>\t<rest>
```

- `<timestamp>`: **19 fixed characters** `YYYY-MM-DD HH:MM:SS`, followed by a single `\t` (0x09). Verified with `od -c`.
- The file is **sorted chronologically ascending** (prerequisite for Stage 1 binary search).
- Encoding: UTF-8.

### 1.2. Discrimination by `<field2>`

| `field2`             | Line type     | `rest` contains                        |
|----------------------|---------------|----------------------------------------|
| `-!-`                | Event         | event body (see §1.4)                  |
| `*` or ` *` (trim=`*`)| Action (/me) | `<nick> <action text>`                 |
| `[@+%]?<nick>`       | Message       | message text                           |

**Messages:** the nick may have a mode prefix `@`, `+`, or `%` (real example: `+Titus`). The prefix must be **separated from the nick** and both kept (`mode_prefix` + `nick`).

**Actions (/me) — two observed formats, both must be supported:**
1. `<ts>\t *\t<nick> <action>` — `field2` trimmed is `*`, `rest = "<nick> <action>"`.
   Real example: `2025-04-01 11:50:55\t *\tKida se sube al topic y deja caer...`
2. `<ts>\t<nick>\t* <action>` — `field2` is the nick, `rest` starts with `* `.
   Real example: `2025-04-16 07:45:51\tZiberthA\t* Kkk`

### 1.3. IRC nick charset

IRC nicks allow letters, digits, and the characters ``-[]\`^_{|}``. Real examples in the log: `Raton{SinLuces97`, `Lobo}Torpe`, `akane{ZDK}`, `Rinoceronte{Humilde`, `Baronesa_CD_activ`.

**Rule:** do NOT use `\w+` or greedy `[^\s]+`. To extract nicks inside event bodies, **anchor on literal infixes** (`" ("`, `" is now known as "`, `" has kicked "`, `" has joined "`, etc.). When a character class is needed for an IRC nick, use (includes letters, digits, and ``- [ ] \ backtick ^ _ { | }``):

```
[A-Za-z0-9\-\[\]\\`^_{|}]+
```

### 1.4. Event body grammar (`field2 == "-!-"`)

Real examples for each type:

```
JOIN   HazdeTanaRainRelato (9DHAVDX4F@USS.SI6.dGpSIh.virtual) has joined #madrid
PART   HazdeTanaRainRelato (9DHAVDX4F@USS.SI6.dGpSIh.virtual) has left #madrid
QUIT   Tio28xtio (QRhWK88Xe@4It.IOI.MhrbdS.virtual) has quit (Ping timeout: 120 seconds)
NICK   Lobo}Torpe is now known as casda49
KICK   Shinnosuke has kicked CULAZAGAY36 (Canal no adecuado para sus intenciones.)
MODE   Mode #madrid [-b Villavicios39sexoya!*@*] by ullapool.chathispano.com
MODE   Mode #madrid [+b *CULAZA*!*@*] by Shinnosuke
TOPIC  Topic for #madrid is " ... text ... "
TOPIC  Topic set by shula on Thu, 06 Mar 2025 10:42:18
```

Parsing rules by type:

- **JOIN / PART:** `<nick> (<user@host>) has (joined|left) <channel>`.
  `nick`=who, `host`=`user@host`, `target`=channel.
- **QUIT:** `<nick> (<user@host>) has quit (<reason>)`. `text`=reason.
  The reason may contain parentheses and URLs → take from the first `(` after `has quit ` to the end, trimming the final `)`.
- **NICK:** `<oldnick> is now known as <newnick>`. `nick`=oldnick, `target`=newnick.
- **KICK:** `<kicker> has kicked <victim> (<reason>)`. `nick`=kicker, `target`=victim, `text`=reason. The reason may contain parentheses/URLs (e.g. `... [1523495]` with brackets and `https://...`) → same criterion as QUIT: from the first `(` after ` (` to the last `)`.
- **MODE:** `Mode <channel> [<modestring>] by <setter>`. `target`=channel, `text`=modestring (e.g. `+b *CULAZA*!*@*`), `nick`=setter. **`setter` can be a server** (`ullapool.chathispano.com`) **or a nick** (`Shinnosuke`) — store as-is; set `meta["setter_is_server"]` if it contains `.` and is not a traced nick.
- **TOPIC:** two sub-forms: `Topic for <channel> is "<text>"` and `Topic set by <nick> on <date>`. If neither matches → `UNKNOWN`.
- Any `-!-` that doesn't match → `EventType.UNKNOWN` keeping `raw` (do not discard: may be relevant in a dispute).

---

## 2. Data model

`model.py`:

```python
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class EventType(Enum):
    MESSAGE = "message"
    ACTION = "action"      # /me
    JOIN = "join"
    PART = "part"          # "has left"
    QUIT = "quit"
    NICK = "nick"          # "is now known as"
    KICK = "kick"
    MODE = "mode"
    TOPIC = "topic"
    UNKNOWN = "unknown"    # unrecognized -!-; keep raw


@dataclass
class LogEvent:
    type: EventType
    ts: datetime
    raw: str                       # original line without \n
    line_number: int               # index within the window (TUI navigation)
    byte_offset: int               # absolute offset in the file (window extension)
    nick: str | None = None        # actor (see semantics by type in §1.4)
    text: str | None = None        # message body / reason / modestring / topic
    target: str | None = None      # newnick | victim | channel
    host: str | None = None        # user@host (join/part/quit)
    mode_prefix: str | None = None # @ / + / % in message nick
    meta: dict[str, str] = field(default_factory=dict)  # type-specific extras
```

**Identity** (`identity.py`):

```python
@dataclass
class Identity:
    canonical: str          # canonical nick (first traced or most frequent)
    aliases: set[str]       # all known nicks for this identity (lowercase)
    color_index: int        # stable index in the 256-color palette
    is_traced: bool         # explicitly traced vs dynamically added
    source: str             # "explicit" | "nickchange" | "mention" | "reply" | "suggested"
```

The palette is inherited from the old version (`defaults.DEFAULT_NICK_COLORS = [1,2,3,4,5,6,8,9,10,11,14,17,22,54,63,43,84,94]`).

---

## 3. Module interfaces

### `readers/base.py`

```python
class BaseReader(Protocol):
    name: str
    def detect(self, sample: str) -> bool: ...           # does this reader understand the file?
    def parse_line(self, line: str, line_number: int, byte_offset: int) -> LogEvent: ...
    def timestamp_width(self) -> int: ...                # 19 for weechat
    def parse_timestamp(self, line: str) -> datetime: ... # fast parse of timestamp prefix
```

`readers/weechat.py` implements the format from §1. It is the only reader in v1.
The reader registry allows auto-detection via `detect()`.

### `window.py`

```python
def parse_when(expr: str, *, ref_year: int, ref_month: int) -> datetime:
    """NL → datetime. Injects ref_year/ref_month (from filename) to disambiguate
    phrases like 'day 13 at 18'. See risk #1 in STAGES Stage 1."""

def parse_period(expr: str) -> timedelta:
    """'+1h', '+30m', '2h30m' → timedelta (pytimeparse)."""

def find_window(path: str, t_from: datetime, t_to: datetime,
                reader: BaseReader) -> tuple[int, int]:
    """Binary search by byte offset on a sorted file.
    Returns (start_offset, end_offset) delimiting the exact slice."""

def read_slice(path: str, start: int, end: int) -> Iterator[tuple[int, int, str]]:
    """Yield (line_number, byte_offset, line) for the slice [start, end)."""
```

### `filtering.py`

```python
def build_nick_alternation(nicks: list[str]) -> str:
    """Regex alternation of escaped nicks, case-insensitive, anchored to the
    nick column / event body. Do NOT use \\w."""

def filter_by_nicks(slice_bytes: bytes, nicks: list[str]) -> list[str]:
    """pyrg.search(pattern, input_data=slice_bytes) → matching lines."""

def expand_nick_changes(slice_bytes: bytes, seed: list[str]) -> list[Identity]:
    """Bidirectional fixed-point over 'is now known as' (logic inherited from
    rg.py update_nick_changes), grouping aliases into Identity with stable color.
    CONSTRAIN to the window (risk #2)."""

def expand_participants(events: list[LogEvent], identities: list[Identity]
                        ) -> tuple[list[Identity], list[Suggestion]]:
    """Auto: adds nicks mentioned by / replying to traced identities.
    Suggestions: indirect candidates (interleaved within N s window) → do NOT add,
    return as Suggestion for the TUI to decide."""
```

Heuristics for `expand_participants`:
- **Mention (auto):** nick X appears as a token in the `text` of a message from a traced nick (match against known aliases; respect word boundaries).
- **Reply (auto):** a traced nick mentions X, **or** X mentions a traced nick (typical IRC: `nick: ...` or `nick, ...` at the start of the message).
- **Suggestion (manual):** X speaks interleaved within a time window (configurable, default 60 s) with a traced nick but without direct mention/reply. Return with a score (number of interleaved messages) for ordering.

### `cache.py` — see §5.

### `render.py`

Rich coloring inherited from `ColorLine` in `rg.py` (256-color), rewritten to consume `list[LogEvent]` + `list[Identity]` instead of re-parsing strings. Must:
- Color the actor's nick by `Identity.color_index`.
- Color the target nick in NICK/KICK/MODE if it belongs to an identity.
- **Announce nick changes** inline (e.g. `→ casda49 (was Lobo}Torpe)`).
- Mark JOIN/PART/QUIT of traced/added identities.

### `sentiment.py` — see §6.
### `llm.py` — see §7.

---

## 4. CLI

`argparse` with `analyze` subcommand:

```
pycl analyze <log> --nicks foo,bar --from "day 13 at 18" --to "day 13 at 19"
pycl analyze <log> --nicks foo --from "day 13 at 18" --period "+1h"

Flags:
  --nicks   CSV of nicks to trace (required)
  --from    NL date (required)
  --to      NL date (mutually exclusive with --period)
  --period  relative delta '+1h' (mutually exclusive with --to)
  -S, --sentiment   activate pysentimiento (ES transformer). Without flag → lightweight lexicon
  --no-tui  static Rich output + pager instead of Textual TUI
  --export  html | md  (evidence dump)
  --model   OpenRouter model (configurable default)
  --participant-window  seconds for suggestions (default 60)
  --no-cache  force recalculation
  --debug
```

Year/month default is inferred from filename (`#madrid.04.2025.log` → 2025-04). `parse_when` receives them as `ref_year`/`ref_month`.

---

## 5. Layered cache

`.cache/` directory (next to the log or configurable). Three layers, each entry with a **validation sidecar** `{mtime, size}` of the source log; if they don't match the current file → recalculate (the old version does NOT invalidate; this must be fixed).

| Layer | Key (sha1 of…)                          | Content          |
|-------|-----------------------------------------|------------------|
| (a)   | `path + mtime + size + from + to`       | slice lines (text) |
| (b)   | `key_a + sorted_nickset`                | JSON: identities + filtered lines |
| (c)   | `hash(content) + model + prompt_ver`    | JSON: `{model, prompt_version, request, response}` |

Structure: `.cache/<layer>/<sha1>.json` + `.cache/<layer>/<sha1>.meta`.
`prompt_version` is an integer incremented when the system prompt changes, to invalidate old LLM analyses.

---

## 6. Sentiment (3 levels)

`sentiment.py` exposes a common interface:

```python
@dataclass
class SentimentResult:
    label: str          # "positive" | "negative" | "neutral" | "hostile"
    score: float        # -1.0 .. 1.0
    backend: str        # "lexicon" | "pysentimiento" | "llm"
    per_nick: dict[str, float]  # aggregated by identity
    detail: str | None  # text summary (llm backend only)

def analyze_sentiment(events, identities, *, backend: str) -> SentimentResult: ...
```

- **`lexicon` (default, no heavy deps):** ES sentiment lexicon + list of insults/hostile terms common in IRC. Fast pass per message, aggregated per identity and globally. Lightweight but limited with slang → mark this in output.
- **`pysentimiento` (flag `-S`):** ES transformer model (POS/NEG/NEU + emotion). Pulls `torch` (~GB + model download on first use) → lazy import only if `-S`.
- **`llm`:** on demand from the TUI; deep analysis ("is this a fight? who escalates?") comes from the LLM (§7), not this scoring module.

---

## 7. LLM (OpenRouter)

`llm.py`: `httpx` client against OpenRouter. `OPENROUTER_API_KEY` via environment, **never in code**. Token streaming. Two modes: one-shot analysis and chat with transcript as context.

### System prompt (forensic-neutral) — `prompt_version = 1`

```
You are a forensic analyst of IRC chat conversations assisting a channel moderator
in investigating a user dispute. Your work is objective and evidence-based; do not
take sides.

You receive a timestamped transcript from an IRC channel, with the relevant nicks
already highlighted. Some users change nicks during the conversation; you will be
told which aliases belong to the same person.

Your analysis must:
1. Reconstruct the chronology of events in temporal order.
2. Identify the trigger and escalation of the conflict, citing lines with their timestamp.
3. Distinguish who initiates/provokes from who responds, without assuming intent not
   evidenced in the text.
4. Flag potentially sanctionable behaviour: threats, harassment, doxxing (revealing
   personal data), spam/flood, incitement, hate speech.
5. Evaluate the overall tone (cordial, tense, hostile) and its evolution.
6. Be explicit about uncertainty: if context is insufficient to conclude, say so.
   Do not invent facts or intentions.

Always cite textual evidence (nick + timestamp + phrase). Do not issue a sanctioning
verdict: provide the facts for the moderator to decide. Answer in Spanish.
```

### Chat mode

System message = previous prompt + the transcript (or its summary if it exceeds the model's context). The user can ask iteratively; maintain the conversation history. Stream to the TUI.

---

## 8. Change in `pyrg` (D:\devel\pyrg)

Add **stdin** support for filtering the window in memory without temp files.

`search()` and `run()` receive a new parameter:

```python
input_data: bytes | str | None = None
```

(Named `input_data`, not `input`, to avoid shadowing the builtin.)

Behaviour:
- If `input_data is not None`: `paths` must be empty; ripgrep reads from stdin (do not add paths to the command; rg reads stdin automatically). The path reported by rg will be `<stdin>`.
- In `run()`: open `Popen(..., stdin=subprocess.PIPE)`. **Avoid deadlock**: write `input_data` in a dedicated **writer thread** (same pattern already used for stderr) that writes and closes `proc.stdin`, while the main thread iterates `proc.stdout`. If `input_data` is `str`, encode to UTF-8.
- Validation: if `input_data is None and not paths` → current behaviour (default to `.`). If both `input_data` and `paths` → `ValueError`.

Optional (forward-compat, low priority): `extra_args: list[str] = None` for injecting arbitrary rg flags.

Tests to add in pyrg: filter a string in memory; verify streaming without deadlock with large input (>64 KB, exceeds pipe buffer).
