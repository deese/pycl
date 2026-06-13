# pycl skills usage guide

## What are skills

Skills are specialized instructions that activate automatically when they detect a related task. They contain the exact commands to use for each type of analysis, without ad-hoc scripts.

## Available skills

| Skill | Trigger | Main use |
|-------|---------|----------|
| `irc-log-parsing` | `extract window`, `binary search`, `parse timestamp`, `filter nick` | Extract time windows and filter nicks |
| `irc-forensic-analysis` | `analyze dispute`, `sentiment`, `nick tracking`, `LLM analysis` | Full forensic analysis of user disputes |
| `irc-moderation-audit` | `audit moderation`, `kick ban`, `ChatHispano rules` | Evaluate moderator actions against network rules |
| `irc-incident-reporting` | `incident report`, `formal report`, `severity` | Generate formal reports or quick triage |
| `irc-user-behavior-analysis` | `insults`, `fights`, `user conflicts`, `tension`, `user conduct` | Detect insults, fights, and user rule violations |

## Main command: `pycl analyze`

```bash
pycl analyze <log> --nicks <nicks> --from "<expr>" --to "<expr>" [options]
```

### Time options

- `--from "day 13 at 18:00"` or `--from "2025-04-13 18:00:00"` — window start
- `--to "day 13 at 19:00"` — exact end
- `--period "+1h"` — duration from `--from` (alternative to `--to`)

Year and month are inferred from the filename (`#madrid.04.2025.log` → April 2025).

### Available prompts

| Prompt | Description |
|--------|-------------|
| `prompts/moderator_audit.md` | Moderator audit (kicks, bans, modes) |
| `prompts/incident_report.md` | Formal report for network admins |
| `prompts/quick_triage.md` | Quick triage (classify and recommend action) |
| (none) | Built-in forensic analysis (default) |

### Other options

| Flag | Description |
|------|-------------|
| `--nicks alice,bob` | Nicks to trace (omit for full window) |
| `--no-tui` | Static output with pager |
| `--export html` | Export transcript to HTML |
| `--export md` | Export transcript to Markdown |
| `--prompt FILE` | Custom system prompt |
| `--rules FILE` | Channel rules appended to prompt |
| `--model MODEL` | OpenRouter model (default: claude-opus-4-8) |
| `-S` | Sentiment with pysentimiento (requires `pycl[sentiment]`) |
| `--no-cache` | Force recalculation, ignore cache |
| `--debug` | Internal debug info |

## Quick examples

```bash
# Basic forensic analysis
pycl analyze "#madrid.04.2025.log" --nicks alice,bob --from "day 13 at 18:00" --period "+1h"

# Moderation audit
pycl analyze "#madrid.04.2025.log" --from "day 10 at 10:00" --to "day 10 at 15:00" --prompt prompts/moderator_audit.md --no-tui

# Formal incident report
pycl analyze "#madrid.04.2025.log" --nicks alice,bob --from "day 10 at 10:00" --to "day 10 at 15:00" --prompt prompts/incident_report.md --no-tui

# Quick triage
pycl analyze "#madrid.04.2025.log" --nicks alice,bob --from "day 10 at 10:00" --period "+1h" --prompt prompts/quick_triage.md --no-tui

# Export window to HTML
pycl analyze "#madrid.04.2025.log" --from "day 10 at 10:00" --period "+2h" --export html
```

## Secondary tool: `rg` (ripgrep)

For quick queries without the full pipeline:

```bash
# Count messages from a nick
rg -c "^[^\t]+\tPaciencia\t" "#madrid.04.2025.log"

# See all kicks
rg -i "^[^\t]+\t-!-\t.*has kicked" "#madrid.04.2025.log"

# See mode changes
rg -i "^[^\t]+\t-!-\tMode " "#madrid.04.2025.log"

# Find line by content (nick in -!- event)
rg -i "^[^\t]+\t-!-\t.*alice" "#madrid.04.2025.log"
```

## How to request an analysis

To trigger the skill with the right commands, specify:

1. **Log file** — `#madrid.04.2025.log`
2. **Time window** — `day 10 from 10 to 15` translates to `--from "day 10 at 10:00" --to "day 10 at 15:00"`
3. **Nicks to trace** (optional) — `rastamdrz25y,Chica_de_ayer`
4. **Analysis type** — forensic (default), moderation audit (`--prompt prompts/moderator_audit.md`), report (`--prompt prompts/incident_report.md`), or triage (`--prompt prompts/quick_triage.md`)

Example: *"Analyze log #madrid.04.2025.log and give a moderation summary of day 10 between 10 and 15."*

Translates to:

```bash
pycl analyze "#madrid.04.2025.log" --from "day 10 at 10:00" --to "day 10 at 15:00" --prompt prompts/moderator_audit.md --no-tui
```

If you want the interactive TUI, omit `--no-tui`. If you want to chat with the LLM, use the TUI and type in the bottom panel.
