from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console

from .config import get_model, get_prompt_file, get_rules_file, load_env
from .defaults import DEFAULT_LLM_MODEL, DEFAULT_PARTICIPANT_WINDOW_SECS
from .readers import detect_reader
from .window import infer_year_month, parse_period, parse_when


def _build_parser(
    default_model: str = DEFAULT_LLM_MODEL,
    default_prompt_file: str = "",
    default_rules_file: str = "",
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pycl",
        description="IRC chat log forensic analyzer",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    analyze = sub.add_parser("analyze", help="Analyze a chat log")
    analyze.add_argument("log", metavar="LOG", help="Path to the log file")
    analyze.add_argument(
        "--nicks",
        default=None,
        help="Comma-separated nicks to trace (omit to analyze the full window)",
    )
    analyze.add_argument("--from", dest="t_from", required=True, help="Start time (NL or ISO)")
    grp = analyze.add_mutually_exclusive_group(required=True)
    grp.add_argument("--to", dest="t_to", help="End time (NL or ISO)")
    grp.add_argument("--period", dest="period", help="Duration from --from (e.g. '+1h')")

    analyze.add_argument(
        "-S", "--sentiment",
        action="store_true",
        help="Use pysentimiento transformer backend (requires pycl[sentiment])",
    )
    analyze.add_argument(
        "--inject-ratings",
        action="store_true",
        help="Prepend per-user sentiment ratings to the LLM system prompt (second-pass context)",
    )
    analyze.add_argument(
        "--no-tui",
        action="store_true",
        help="Print static Rich output instead of the interactive TUI",
    )
    analyze.add_argument(
        "--export",
        choices=["html", "md"],
        help="Export transcript to HTML or Markdown",
    )
    analyze.add_argument(
        "--model",
        default=default_model,
        help="OpenRouter model (default from PYCL_MODEL env or .env)",
    )
    analyze.add_argument(
        "--participant-window",
        type=int,
        default=DEFAULT_PARTICIPANT_WINDOW_SECS,
        metavar="SECS",
        help="Seconds window for indirect participant suggestions (default 60)",
    )
    analyze.add_argument(
        "--no-cache",
        action="store_true",
        help="Force recalculation (ignore cache)",
    )
    analyze.add_argument("--debug", action="store_true")

    prompt_help = "System prompt file (.md). Overrides the built-in forensic prompt."
    if default_prompt_file:
        prompt_help += f" (default from PYCL_PROMPT_FILE: {default_prompt_file})"
    analyze.add_argument("--prompt", metavar="FILE", default=None, help=prompt_help)

    rules_help = "Channel rules file (.md). Appended to the system prompt so the LLM can cite specific violations."
    if default_rules_file:
        rules_help += f" (default from PYCL_RULES_FILE: {default_rules_file})"
    analyze.add_argument("--rules", metavar="FILE", default=None, help=rules_help)

    return parser


def _resolve_system_prompt(args: argparse.Namespace) -> str | None:
    """Return custom system prompt text, or None to use the built-in default."""
    path: Path | None = Path(args.prompt) if getattr(args, "prompt", None) else get_prompt_file()
    if path is None:
        return None
    if not path.exists():
        print(f"error: prompt file not found: {path}", file=sys.stderr)
        sys.exit(1)
    return path.read_text(encoding="utf-8")


def _resolve_rules(args: argparse.Namespace) -> str | None:
    """Return channel rules text, or None if no rules file was specified."""
    path: Path | None = Path(args.rules) if getattr(args, "rules", None) else get_rules_file()
    if path is None:
        return None
    if not path.exists():
        print(f"error: rules file not found: {path}", file=sys.stderr)
        sys.exit(1)
    return path.read_text(encoding="utf-8")


def _run_analyze(args: argparse.Namespace) -> None:
    import os

    from . import cache as cache_mod
    from .filtering import expand_nick_changes, expand_participants, filter_by_nicks
    from .render import render_transcript
    from .sentiment import analyze_sentiment
    from .window import find_window, read_slice

    log_path = Path(args.log)
    if not log_path.exists():
        print(f"error: log file not found: {log_path}", file=sys.stderr)
        sys.exit(1)

    nicks = [n.strip() for n in args.nicks.split(",") if n.strip()] if args.nicks else []
    ref_year, ref_month = infer_year_month(log_path.name)

    # Parse time bounds
    t_from = parse_when(args.t_from, ref_year=ref_year, ref_month=ref_month)
    if args.t_to:
        t_to = parse_when(args.t_to, ref_year=ref_year, ref_month=ref_month)
    else:
        t_to = t_from + parse_period(args.period)

    if args.debug:
        print(f"[debug] window: {t_from} → {t_to}", file=sys.stderr)
        print(f"[debug] nicks: {nicks or '(all — no filter)'}", file=sys.stderr)

    # Detect log format
    sample = log_path.read_text(encoding="utf-8", errors="replace")[:4096]
    reader = detect_reader(sample)

    # Cache layer (a): window slice
    wkey = cache_mod.window_key(log_path, str(t_from), str(t_to))
    cached_lines: list[str] | None = None if args.no_cache else cache_mod.load_window(log_path, wkey)

    if cached_lines is not None:
        if args.debug:
            print(f"[debug] window cache hit ({len(cached_lines)} lines)", file=sys.stderr)
        slice_text = "\n".join(cached_lines)
    else:
        start_off, end_off = find_window(log_path, t_from, t_to, reader)
        if args.debug:
            print(f"[debug] binary search offsets: {start_off}–{end_off}", file=sys.stderr)
        raw_lines = list(read_slice(log_path, start_off, end_off))
        cached_lines = [line for _, _, line in raw_lines]
        if not args.no_cache:
            cache_mod.save_window(log_path, wkey, cached_lines)
        slice_text = "\n".join(cached_lines)

    slice_bytes = slice_text.encode("utf-8")

    if nicks:
        # Cache layer (b): filtered lines + identities
        fkey = cache_mod.filter_key(wkey, nicks)
        filtered_payload = None if args.no_cache else cache_mod.load_filter(log_path, fkey)

        if filtered_payload is not None:
            if args.debug:
                print("[debug] filter cache hit", file=sys.stderr)
            filtered_lines: list[str] = filtered_payload["lines"]
            identities = expand_nick_changes(slice_bytes, nicks)
        else:
            identities = expand_nick_changes(slice_bytes, nicks)
            all_nicks = list({a for ident in identities for a in ident.aliases})
            filtered_lines = filter_by_nicks(slice_bytes, all_nicks)
            if not args.no_cache:
                cache_mod.save_filter(
                    log_path, fkey,
                    {"lines": filtered_lines, "nick_count": len(all_nicks)},
                )

        events = [reader.parse_line(line, i, 0) for i, line in enumerate(filtered_lines)]
        identities, suggestions = expand_participants(events, identities, args.participant_window)

        if args.debug and suggestions:
            print(f"[debug] {len(suggestions)} participant suggestions:", file=sys.stderr)
            for s in suggestions[:5]:
                print(f"  {s.nick} (score={s.score})", file=sys.stderr)
    else:
        # No nick filter: use the full window without identity tracking
        events = [reader.parse_line(line, i, 0) for i, line in enumerate(cached_lines)]
        identities = []
        suggestions = []
        if len(events) > 500:
            print(
                f"warning: {len(events)} lines in window with no --nicks filter — "
                "this may generate a large and expensive LLM request.",
                file=sys.stderr,
            )

    # Sentiment
    sentiment_backend = "pysentimiento" if args.sentiment else "lexicon"
    sentiment = analyze_sentiment(events, identities, backend=sentiment_backend)

    raw_prompt = _resolve_system_prompt(args)
    # --inject-ratings: prepend pre-computed per-user ratings to the system prompt
    if args.inject_ratings and sentiment.user_ratings:
        from .sentiment import format_ratings_for_prompt
        from .llm import resolve_system_prompt as _resolve_sp
        ratings_block = format_ratings_for_prompt(sentiment.user_ratings)
        base = _resolve_sp(raw_prompt)
        raw_prompt = ratings_block + "\n\n" + base
    raw_rules = _resolve_rules(args)
    if raw_prompt is not None or raw_rules is not None:
        from .llm import build_system_prompt
        system_prompt: str | None = build_system_prompt(raw_prompt, raw_rules)
    else:
        system_prompt = None  # downstream uses built-in

    # Output
    console = Console(color_system="256", force_terminal=True)

    if args.no_tui or args.export:
        _static_output(args, events, identities, suggestions, sentiment, console, log_path, system_prompt=system_prompt)
    else:
        _launch_tui(args, events, identities, suggestions, sentiment, system_prompt=system_prompt)


def _print_token_estimate(
    console: Console,
    events: list,
    identities: list,
    model: str,
    system_prompt: str | None,
) -> None:
    from .llm import estimate_input_tokens, fetch_model_pricing, resolve_system_prompt
    from .render import render_event

    transcript = "\n".join(
        t.plain
        for ev in events
        if (t := render_event(ev, identities)) is not None
    )
    sp = resolve_system_prompt(system_prompt)
    tokens = estimate_input_tokens(sp, transcript)

    console.rule("[bold]LLM cost estimate[/bold]")
    console.print(f"  Model:                  [cyan]{model}[/cyan]")
    console.print(
        f"  Estimated input tokens: [yellow]~{tokens:,}[/yellow]"
        "  [dim](system prompt + transcript · ~4 chars/token)[/dim]"
    )

    console.print("  [dim]Fetching model pricing from OpenRouter…[/dim]")
    pricing = fetch_model_pricing(model)

    if pricing is None:
        console.print("  Pricing:                [dim]unavailable (network error or unknown model)[/dim]")
        return

    per_m_in = pricing["prompt"] * 1_000_000
    per_m_out = pricing["completion"] * 1_000_000
    cost_input = tokens * pricing["prompt"]

    if per_m_in == 0:
        console.print("  Input price:            [green]free[/green]")
        console.print("  Estimated input cost:   [green]$0.00[/green]")
    else:
        console.print(f"  Input price:            ${per_m_in:.4f}/M tokens")
        console.print(
            f"  Estimated input cost:   [yellow]~${cost_input:.5f}[/yellow]"
            "  [dim](input only — excludes completion)[/dim]"
        )
    if per_m_out > 0:
        console.print(f"  Completion price:       [dim]${per_m_out:.4f}/M tokens[/dim]")


def _static_output(args, events, identities, suggestions, sentiment, console, log_path, system_prompt: str | None = None) -> None:
    from rich.panel import Panel

    if args.export == "html":
        export_console = Console(record=True, width=160)
        from .render import render_transcript
        render_transcript(events, identities, export_console)
        html = export_console.export_html()
        out_path = log_path.with_suffix(".html")
        out_path.write_text(html, encoding="utf-8")
        console.print(f"[green]Exported to {out_path}[/green]")
        return

    if args.export == "md":
        lines = []
        for ev in events:
            from .render import render_event
            t = render_event(ev, identities)
            if t is not None:
                lines.append(t.plain)
        out_path = log_path.with_suffix(".md")
        out_path.write_text("\n".join(lines), encoding="utf-8")
        console.print(f"[green]Exported to {out_path}[/green]")
        return

    # Default: print to terminal with pager
    from .render import render_transcript
    with console.pager(styles=True):
        render_transcript(events, identities, console)
        # Sentiment summary
        console.rule("Sentiment")
        console.print(
            f"[bold]Overall:[/bold] {sentiment.label} "
            f"(score={sentiment.score}, backend={sentiment.backend})"
        )
        if sentiment.per_nick:
            console.print("[bold]Per nick:[/bold]")
            for nick, sc in sorted(sentiment.per_nick.items(), key=lambda kv: kv[1]):
                console.print(f"  {nick}: {sc:+.3f}")
        if suggestions:
            console.rule("Suggested participants")
            for s in suggestions:
                console.print(f"  {s.nick} (score={s.score})")

    _print_token_estimate(console, events, identities, args.model, system_prompt)


def _launch_tui(args, events, identities, suggestions, sentiment, system_prompt: str | None = None) -> None:
    from .tui.app import PyclApp
    app = PyclApp(
        events=events,
        identities=identities,
        suggestions=suggestions,
        sentiment=sentiment,
        model=args.model,
        system_prompt=system_prompt,
    )
    app.run()


def main() -> None:
    load_env()
    pf = get_prompt_file()
    rf = get_rules_file()
    parser = _build_parser(
        default_model=get_model(DEFAULT_LLM_MODEL),
        default_prompt_file=str(pf) if pf else "",
        default_rules_file=str(rf) if rf else "",
    )
    args = parser.parse_args()
    if args.command == "analyze":
        _run_analyze(args)


if __name__ == "__main__":
    main()
