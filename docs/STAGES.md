# pycl v2 — Implementation roadmap by stage

Execution guide for the implementation. Each stage is **independently verifiable** before proceeding to the next. Exact contracts (signatures, format, data model) are in `ARCHITECTURE.md`; do not duplicate them here — reference them.

**First usable milestone cut:** after Stage 6 the tool is functional via CLI (no TUI or LLM). Stages 8–9 are the most expensive and come after.

**Code conventions** (from global CLAUDE.md): Python with type hints, PEP 8, `ruff` for lint/format. Comments, names, and output strings **in English**. No secrets in code (use environment variables). Conventional Commits.

---

## Stage 0 — Scaffolding + `pyrg` change

**Goal:** package structure and the only external library dependency.

**Files (all under `src/pycl/`, src-layout — see `ARCHITECTURE.md §0`):**
- `src/pycl/`: `model.py`, `readers/__init__.py`, `readers/base.py`,
  `cli.py` (skeleton), `defaults.py` (port palette from `pycl/defaults.py`).
- `pyproject.toml` (root) in src-layout, with deps (see `ARCHITECTURE.md §8` for optional versions).
- `D:\devel\pyrg`: implement `input_data` (stdin) per `ARCHITECTURE.md §8`.
- **Do not touch anything under `pycl/`** (reference prototype).

**Contracts:** `model.py` complete (`EventType`, `LogEvent`, `Identity`).

**Acceptance criteria:**
- `pyrg.search("foo", input_data="foo bar\nbaz\n")` returns the line `foo bar`.
- pyrg test with input >64 KB does not deadlock (verifies the writer thread).
- `import pycl` without errors; `pycl analyze --help` shows the flags from §4.

**Verification:** `pytest` in pyrg (new stdin tests) + `ruff check`.

**Risks/traps:** the stdin/stdout deadlock is the critical point — write in a separate thread, not with `proc.communicate()` (would break lazy streaming).

---

## Stage 1 — Time window (binary search)

**Goal:** extract the exact window slice without date regex.

**Files:** `window.py` (`parse_when`, `parse_period`, `find_window`, `read_slice`).

**Acceptance criteria:**
- `find_window` over the real log with `from=2025-04-13 18:00:00`,
  `to=2025-04-13 19:00:00` returns offsets whose slice starts at the first line
  `>= from` and ends at the last `<= to` (verify to the second with the first/last
  line of the slice).
- `parse_period("+1h")` → `timedelta(hours=1)`.
- Binary search, not linear scan (measure: must be instantaneous over 954k lines).

**Verification:**
```bash
python -m pycl.window_smoke "#madrid.04.2025.log" "2025-04-13 18:00:00" "+1h"
# must print first and last line of slice and number of lines
```

**Risk #1 (validate HERE before continuing):** `dateparser` with the literal phrase
`"day 13 at 18"`. Test `dateparser.parse("day 13 at 18", settings=...)` with
injected `ref_year/ref_month`. If it doesn't work directly, implement prior
normalization (map "day N at H" → "2025-04-N H:00:00"). **Document the real test result in a module comment.**

---

## Stage 2 — Structured parsing + weechat reader

**Goal:** `slice` → `list[LogEvent]` robustly.

**Files:** `readers/weechat.py`, registration in `readers/__init__.py`.

**Acceptance criteria (anchored in real samples, see `ARCHITECTURE.md §1.4`):**
- Correctly parses: MESSAGE (with and without `+/@/%` prefix), ACTION (both **formats**), JOIN, PART, QUIT (with reason containing parentheses/URL), NICK, KICK (reason with `[...]` and URL), MODE (server setter and nick setter), TOPIC (both sub-forms).
- Nicks with `{}[]` (`Raton{SinLuces97`, `Lobo}Torpe`, `akane{ZDK}`) do NOT break.
- Unrecognised `-!-` line → `EventType.UNKNOWN` with `raw` intact (not discarded).
- `mode_prefix` is separated from nick in messages (`+Titus` → prefix `+`, nick `Titus`).

**Verification:** parameterised test with one real line of each type (copy from `ARCHITECTURE.md §1.4` examples) + parse the full Stage 1 slice and assert `UNKNOWN` is a minimal fraction.

**Traps:** parse by tabs first (`split("\t", 2)`), regex only in `rest` of events. No `\w+`. QUIT/KICK reasons: from the first relevant `(` to the last `)`.

---

## Stage 3 — Nick filtering + identities

**Goal:** trace nicks, expand nick changes, assign stable color.

**Files:** `filtering.py` (`build_nick_alternation`, `filter_by_nicks`, `expand_nick_changes`), `identity.py`.

**Acceptance criteria:**
- `filter_by_nicks` uses `pyrg` with `input_data` (slice in bytes), no temp files.
- `expand_nick_changes`: given a nick that changes (`Lobo}Torpe is now known as casda49`), both aliases end up in the same `Identity` with the **same** `color_index`. Bidirectional fixed point (inherit logic from `rg.py update_nick_changes`).
- Identity **constrained to the window** (risk #2): do not expand with nick changes outside the slice.

**Verification:** pick a nick with a change within a window from the log and assert that the subsequent render maintains color and announces the change.

---

## Stage 4 — Participant expansion

**Goal:** auto-add those who mention/reply; suggest indirect ones.

**Files:** `filtering.py` (`expand_participants`), `model.py` (`Suggestion`).

**Acceptance criteria (heuristics in `ARCHITECTURE.md §3`):**
- Direct mentions and replies are added automatically as `Identity` with `source="mention"|"reply"`.
- Indirect candidates (interleaved within `--participant-window` s) are returned as `Suggestion` with score, **without being added**.
- New participants receive a color from the palette without colliding with traced ones.

**Verification:** synthetic case + real case (a known dispute from the log).

---

## Stage 5 — Layered cache

**Goal:** avoid recalculation; invalidate by mtime+size.

**Files:** `cache.py`.

**Acceptance criteria (`ARCHITECTURE.md §5`):**
- Layers (a) window, (b) filtering+identities. (Layer (c) LLM connects in Stage 9.)
- Sidecar `{mtime, size}`: if the log changes, the entry is invalidated and recalculated.
- `--no-cache` forces recalculation.
- Identical second run: cache hit (measurable, without running rg again).

**Verification:** run twice and check hit; `touch` the log → miss.

---

## Stage 6 — Rich render + no-TUI output  ⟵ FIRST USABLE MILESTONE

**Goal:** fully functional end-to-end CLI tool.

**Files:** `render.py`, `cli.py` (complete `analyze` flow with `--no-tui`, `--export`).

**Acceptance criteria:**
- `pycl analyze "#madrid.04.2025.log" --nicks <a>,<b> --from "..." --period "+1h" --no-tui` prints the transcript colored by identity, with nick-change announcements and JOIN/PART/QUIT marks for traced nicks.
- `--export html` / `--export md` dumps evidence (Rich exports HTML natively).
- Reuses `ColorLine` from `rg.py` but consuming `LogEvent`/`Identity`, not re-parsing strings.

**Verification:** real execution over the log; review colored output and export.

---

## Stage 7 — Sentiment

**Goal:** sentiment scoring in 3 backends.

**Files:** `sentiment.py`.

**Acceptance criteria (`ARCHITECTURE.md §6`):**
- Default `lexicon` without heavy deps; aggregated per identity and globally.
- `-S` activates `pysentimiento` with **lazy import** (do not import torch if not used).
- Common interface `analyze_sentiment(..., backend=...)`.

**Verification:** run both backends over a window; compare labels.

---

## Stage 8 — Textual TUI

**Goal:** real interactivity.

**Files:** `tui/` (app + widgets).

**Acceptance criteria (`PLAN.md` / `ARCHITECTURE.md §3 render`):**
- Panels: central transcript (scroll + incremental search `/`), identity sidebar (toggle) + suggestion tray (accept/discard), sentiment + chat bottom.
- Add nick at runtime → re-filters and recolors.
- Extend window ↑/↓ → re-runs Stages 1–3 incrementally and caches.

**Verification:** manual session; checklist of each action.

---

## Stage 9 — LLM OpenRouter

**Goal:** deep analysis + chat over the transcript.

**Files:** `llm.py`, integration in `tui/` and cache layer (c).

**Acceptance criteria (`ARCHITECTURE.md §7`):**
- `OPENROUTER_API_KEY` via environment; without key → clear error, not crash.
- One-shot analysis with the forensic system prompt (`prompt_version=1`), streaming.
- Iterative chat with transcript as context; history maintained.
- Responses cached in layer (c) by `hash(content)+model+prompt_version`.

**Verification:** real call (or mock) with a test key; verify streaming and cache hit on identical second query.

---

## Stage 10 — Extras (priority from `PLAN.md`)

In order of moderation value: advanced evidence export, interaction graph, statistics panel, moderation annotations, event highlighting against traced nicks, flood/spam detection, temporal minimap, redaction mode, window diff, follow a nick across the whole month.

Implement on demand; each is independent.
