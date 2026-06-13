# pycl v2 — Design Plan

IRC chat log forensic analyzer for channel moderation (analysis of user disputes). Rewrite of the prototype version (`pycl/rg.py`).

## Context and observations from the old version

**Keep:**
- Nick expansion through nick changes to a fixed point (`update_nick_changes`).
- 256-color coloring by identity.
- Hash-based caching.

**Discard / fix:**
1. `guess_regex()` (prefix alternation every 15 min to feed ripgrep): fragile, 15-min granularity, regex explosion over long ranges, doesn't respect exact minute/second boundaries. → Replace with **binary search by byte offset** (the log is sorted chronologically and the timestamp is a fixed-width prefix). O(log n), exact to the second, no regex.
2. Nick parsing with `(?P<nick>\w+)` / `[^\s]+` greedy: **fails** with real IRC nicks (`Raton{SinLuces97`, `Lobo}Torpe`, `akane{ZDK}` — the characters ``{}[]\`^_|-`` are valid in IRC). The format is **tab-separated** (`ts \t nick \t msg` or `ts \t -!- \t event`): parse by tabs and reserve regex only for `-!-` event bodies.
3. `pyrg` (in `D:\devel\pyrg`) only accepts paths, not stdin. The only library change actually needed (see below).

**Log format** (`pycl/#madrid.04.2025.log`, ~954k lines/month, sorted):
- Message: `YYYY-MM-DD HH:MM:SS \t <nick> \t <message>`
- Event:   `YYYY-MM-DD HH:MM:SS \t -!- \t <event text>`
- Action:  body `* nick action`

## Closed decisions

- **Dynamic participant addition:** mentions and replies are added automatically. Indirect candidates (interleaved but without direct mention/reply) → shown as **suggestions** in the TUI to accept/discard.
- **Sentiment (3 levels):**
  - Lightweight ES lexicon by default (no heavy deps, fast pass).
  - `-S` / `--sentiment` activates **pysentimiento** (ES transformer, brings torch).
  - LLM (OpenRouter) on demand from the TUI for deep analysis.
- **TUI:** Textual.
- **Formats:** only weechat tab-separated reader now; `BaseReader` prepared for adding other formats later.

## Execution flow

```
CLI → NL date parsing (--from/--to | --from/--period)
    → Stage 1: binary search mmap → exact slice of the window
    → cache hit? (hash file+from+to, invalidated by mtime+size)
    → Stage 2: slice → pyrg(stdin) with nick alternation
              → nick-change expansion (fixed point, stable color by identity)
              → participant expansion: mentions/replies (auto) + suggestions (manual)
    → Stage 3: structured parsing (tabs + IRC-charset regex on events)
    → lexicon sentiment (always) | pysentimiento (if -S)
    → interactive Textual TUI
```

## Data pipeline (3 stages)

**Stage 1 — Time window (binary search, no regex).**
mmap + bisection by offset to locate first line `>= from` and last `<= to`. Returns exact slice. Natural language dates with `dateparser` for `--from/--to`; `--period "+1h"` with `pytimeparse`. Year/month inferred from filename (`#madrid.04.2025.log`) so `--from "day 13 at 18"` is unambiguous.

**Stage 2 — Nick filtering (pyrg/ripgrep).**
The slice is passed to ripgrep **via stdin** with a nick alternation. On the result:
- Nick-change expansion (bidirectional fixed point) → groups aliases into an **identity** with stable color.
- Dynamic participant expansion (auto mentions/replies; indirect as suggestions).

**Stage 3 — Structured parsing.**
Each line → `LogEvent(type, ts, nick, target, text, host, raw)` with types `MESSAGE/ACTION/JOIN/PART/QUIT/NICK/KICK/MODE/TOPIC`. Tab parsing + regex only on event bodies, with correct IRC charset.

## Module structure

New code in `src/pycl/` (src-layout). The old prototype in `pycl/` is kept **as reference only** (not touched); see full layout in `docs/ARCHITECTURE.md §0`.

```
src/pycl/
readers/      BaseReader interface (detect + parse) → weechat tab-format, pluggable
window.py     binary search + NL date parsing
filtering.py  pyrg + nick-change expansion + participant expansion
identity.py   alias grouping, stable colors across nick changes
sentiment.py  lightweight lexicon + pysentimiento (-S) + LLM path
llm.py        OpenRouter client, system prompts, streaming chat
cache.py      layered cache with mtime/size invalidation
render.py     Rich coloring
tui/          Textual app (panels, search, chat)
cli.py        entrypoint
```

## Textual TUI — panels

- **Center:** colorized transcript, scroll, incremental search `/`.
- **Sidebar:** traced identities (color toggle) + **participant suggestion** tray to accept/discard.
- **Bottom:** sentiment + LLM chat (streaming).
- **Commands:** add nick, extend window ↑/↓ (re-runs stages 1+2 incrementally and caches), send to LLM, export.

## CLI (sketch)

```
pycl analyze <log> --nicks foo,bar --from "day 13 at 18" --to "day 13 at 19"
pycl analyze <log> --nicks foo --from "day 13 at 18" --period "+1h" -S
                   [--no-tui] [--export html|md] [--model <openrouter-model>]
```

## Change in `pyrg` (D:\devel\pyrg)

`search(..., input: bytes|str|None=None)`: if there is `input` and no `paths`, write to `proc.stdin` and ripgrep reads from there. Merges the in-memory window with ripgrep filtering without temp files. (Optional: `extra_args: list[str]` for future use.)

## Layered cache

- (a) parsed window: `hash(file+from+to)`.
- (b) nick filtering: `hash(window+nickset)`.
- (c) LLM analysis: `hash(content+model+prompt_version)`.
- **Invalidation by mtime+size** of the log (the old version doesn't do this).

## LLM (OpenRouter)

Forensic-neutral system prompt: reconstruct chronology, identify escalation, distinguish aggressor/provocateur from responder, detect threats/doxxing/harassment, avoid taking sides without evidence, cite lines. Chat mode with transcript as context, streaming. `OPENROUTER_API_KEY` via environment, never in code.

## Proposed extras (moderation priority)

High:
- Export evidence (colorized transcript + analysis to HTML/Markdown; Rich exports HTML natively).
- Interaction graph (who replies/mentions whom and frequency).
- Statistics panel (messages per nick, time histogram, caps ratio, insult frequency).
- Moderation annotations (per-line notes, saved alongside cache).
- Highlight events against traced nicks (kicks/bans/modes).
- Flood/spam/repetition detection.
- Temporal minimap / activity sparkline.
- Redaction mode (mask hosts when sharing).
- Diff between two windows; follow a nick across the whole month.

Low: multi-channel correlation, configurable timezone, local LLM fallback (Ollama).

## Dependencies

`dateparser`, `pytimeparse`, `rich`, `textual`, `pyrg` (local editable), `httpx` (OpenRouter). Optional with `-S`: `pysentimiento` + `torch`.

## Risks to validate before implementing

1. `dateparser` with the literal phrase `"day 13 at 18"` — probably requires prior normalization (inject year/month from filename). Verify first.
2. Temporal nick identity: a reused alias outside the window can contaminate the expansion; always constrain to the window.
3. `pysentimiento` pulls torch (~several GB + model download on first use) — that's why it's behind a flag.
