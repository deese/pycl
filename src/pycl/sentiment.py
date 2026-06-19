from __future__ import annotations

from dataclasses import dataclass, field

from .model import EventType, Identity, LogEvent

# Lightweight Spanish sentiment lexicon for IRC hostility detection.
# Deliberately minimal: covers common insults and escalation markers.
_HOSTILE_TOKENS = frozenset(
    [
        "idiota", "imbecil", "imbécil", "gilipollas", "capullo", "capulla",
        "mierda", "coño", "puta", "puto", "marica", "maricón", "maricon",
        "tonto", "tonta", "estupido", "estúpido", "estupida", "estúpida",
        "subnormal", "retrasado", "retrasada", "inutil", "inútil",
        "feo", "fea", "asco", "asqueroso", "odio", "odias", "odia",
        "callete", "cállate", "callate", "muerto", "muere",
        "amenaza", "amenazas", "te mato", "te voy a matar", "te callo",
    ]
)

_POSITIVE_TOKENS = frozenset(
    [
        "gracias", "genial", "excelente", "bien", "bueno", "buena",
        "perfecto", "perfecta", "amor", "amistad", "jajaja", "jeje",
        "xd", ":)", ":-)", ":d", "feliz", "contento", "contenta",
    ]
)


@dataclass
class UserRating:
    nick: str
    score: float          # -1.0 .. 1.0
    label: str            # "positive" | "neutral" | "negative" | "hostile"
    message_count: int
    positive_count: int   # positive-signal token hits across all messages
    hostile_count: int    # hostile-signal token hits across all messages


@dataclass
class SentimentResult:
    label: str          # "positive" | "negative" | "neutral" | "hostile"
    score: float        # -1.0 .. 1.0
    backend: str        # "lexicon" | "pysentimiento" | "llm"
    per_nick: dict[str, float] = field(default_factory=dict)
    user_ratings: dict[str, UserRating] = field(default_factory=dict)
    detail: str | None = None


def _tokenize(text: str) -> list[str]:
    return [t.lower().strip(".,!?;:\"'()[]") for t in text.split()]


def _score_to_label(score: float) -> str:
    if score > 0.2:
        return "positive"
    if score < -0.5:
        return "hostile"
    if score < -0.2:
        return "negative"
    return "neutral"


def _score_text(text: str) -> float:
    tokens = _tokenize(text)
    pos = sum(1 for t in tokens if t in _POSITIVE_TOKENS)
    neg = sum(1 for t in tokens if t in _HOSTILE_TOKENS)
    total = pos + neg
    if total == 0:
        return 0.0
    return (pos - neg) / total


def _lexicon_backend(events: list[LogEvent], identities: list[Identity]) -> SentimentResult:
    from .identity import nick_to_identity

    nick_stats: dict[str, dict] = {}
    all_scores: list[float] = []

    for ev in events:
        if ev.type not in (EventType.MESSAGE, EventType.ACTION):
            continue
        if ev.text is None or ev.nick is None:
            continue
        tokens = _tokenize(ev.text)
        pos = sum(1 for t in tokens if t in _POSITIVE_TOKENS)
        neg = sum(1 for t in tokens if t in _HOSTILE_TOKENS)
        total = pos + neg
        s = (pos - neg) / total if total else 0.0
        all_scores.append(s)
        ident = nick_to_identity(identities, ev.nick)
        key = ident.canonical if ident else ev.nick
        if key not in nick_stats:
            nick_stats[key] = {"scores": [], "pos": 0, "neg": 0}
        nick_stats[key]["scores"].append(s)
        nick_stats[key]["pos"] += pos
        nick_stats[key]["neg"] += neg

    user_ratings: dict[str, UserRating] = {}
    per_nick: dict[str, float] = {}
    for nick, stats in nick_stats.items():
        avg = sum(stats["scores"]) / len(stats["scores"])
        per_nick[nick] = round(avg, 3)
        user_ratings[nick] = UserRating(
            nick=nick,
            score=round(avg, 3),
            label=_score_to_label(avg),
            message_count=len(stats["scores"]),
            positive_count=stats["pos"],
            hostile_count=stats["neg"],
        )

    global_score = sum(all_scores) / len(all_scores) if all_scores else 0.0

    return SentimentResult(
        label=_score_to_label(global_score),
        score=round(global_score, 3),
        backend="lexicon",
        per_nick=per_nick,
        user_ratings=user_ratings,
        detail="[lexicon] Limited accuracy with informal IRC Spanish; treat as indicative only.",
    )


def _pysentimiento_backend(
    events: list[LogEvent], identities: list[Identity]
) -> SentimentResult:
    # Lazy import — only triggered when -S flag is passed
    try:
        from pysentimiento import create_analyzer  # type: ignore[import]
    except ImportError as exc:
        raise ImportError(
            "pysentimiento is not installed. Run: pip install pycl[sentiment]"
        ) from exc

    analyzer = create_analyzer(task="sentiment", lang="es")

    from .identity import nick_to_identity

    nick_stats: dict[str, dict] = {}
    all_scores: list[float] = []

    label_score = {"POS": 1.0, "NEU": 0.0, "NEG": -1.0}

    eligible: list[tuple[LogEvent, str]] = []
    for ev in events:
        if ev.type not in (EventType.MESSAGE, EventType.ACTION):
            continue
        if ev.text is None or ev.nick is None or len(ev.text.strip()) < 3:
            continue
        ident = nick_to_identity(identities, ev.nick)
        key = ident.canonical if ident else ev.nick
        eligible.append((ev, key))

    results = analyzer.predict([ev.text for ev, _ in eligible])

    for (ev, key), result in zip(eligible, results):
        s = label_score.get(result.output, 0.0)
        all_scores.append(s)
        if key not in nick_stats:
            nick_stats[key] = {"scores": [], "pos": 0, "neg": 0}
        nick_stats[key]["scores"].append(s)
        if result.output == "POS":
            nick_stats[key]["pos"] += 1
        elif result.output == "NEG":
            nick_stats[key]["neg"] += 1

    user_ratings: dict[str, UserRating] = {}
    per_nick: dict[str, float] = {}
    for nick, stats in nick_stats.items():
        avg = sum(stats["scores"]) / len(stats["scores"])
        per_nick[nick] = round(avg, 3)
        user_ratings[nick] = UserRating(
            nick=nick,
            score=round(avg, 3),
            label=_score_to_label(avg),
            message_count=len(stats["scores"]),
            positive_count=stats["pos"],
            hostile_count=stats["neg"],
        )

    global_score = sum(all_scores) / len(all_scores) if all_scores else 0.0

    return SentimentResult(
        label=_score_to_label(global_score),
        score=round(global_score, 3),
        backend="pysentimiento",
        per_nick=per_nick,
        user_ratings=user_ratings,
    )


def analyze_sentiment(
    events: list[LogEvent],
    identities: list[Identity],
    *,
    backend: str = "lexicon",
) -> SentimentResult:
    if backend == "lexicon":
        return _lexicon_backend(events, identities)
    if backend == "pysentimiento":
        return _pysentimiento_backend(events, identities)
    raise ValueError(f"Unknown sentiment backend: {backend!r}")


def format_ratings_for_prompt(user_ratings: dict[str, UserRating]) -> str:
    """Serialize per-user sentiment ratings as a compact block for LLM injection."""
    if not user_ratings:
        return ""
    lines = ["## Pre-computed user sentiment ratings (lexical/statistical pass)"]
    for nick, r in sorted(user_ratings.items(), key=lambda kv: kv[1].score):
        lines.append(
            f"- {nick}: {r.label} "
            f"(score={r.score:+.3f}, {r.message_count} msgs, "
            f"{r.positive_count} positive signals, {r.hostile_count} hostile signals)"
        )
    return "\n".join(lines)
