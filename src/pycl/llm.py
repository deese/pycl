from __future__ import annotations

import hashlib
import json
from typing import Generator, Iterator

import httpx

from .defaults import DEFAULT_LLM_MODEL, PROMPT_VERSION

_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

_SYSTEM_PROMPT = """\
Eres un moderador senior de canales de chat IRC. Tu trabajo es objetivo y basado en evidencia.
Recibes una transcripción de un log del canal. Contesta a las preguntas que se te hagan de forma clara,
concisa y sin florituras. 

Cita siempre evidencia textual (nick + timestamp + frase). No emitas un veredicto
sancionador: aporta los hechos para que el moderador decida. Responde en español.\
"""


def _get_api_key() -> str:
    from .config import get_api_key
    return get_api_key()


def _build_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def analyze_oneshot(
    transcript: str,
    model: str = DEFAULT_LLM_MODEL,
    system_prompt: str | None = None,
) -> Iterator[str]:
    """Yield streamed token chunks from a one-shot forensic analysis."""
    api_key = _get_api_key()
    sp = system_prompt if system_prompt is not None else _SYSTEM_PROMPT
    payload = {
        "model": model,
        "stream": True,
        "messages": [
            {"role": "system", "content": sp},
            {"role": "user", "content": transcript},
        ],
    }
    yield from _stream_request(api_key, payload)


class ChatSession:
    """Stateful chat session with the transcript as fixed context."""

    def __init__(
        self,
        transcript: str,
        model: str = DEFAULT_LLM_MODEL,
        system_prompt: str | None = None,
    ) -> None:
        self.model = model
        sp = system_prompt if system_prompt is not None else _SYSTEM_PROMPT
        self._history: list[dict[str, str]] = [
            {"role": "system", "content": sp + "\n\nTranscripción:\n" + transcript},
        ]

    def send(self, user_message: str) -> Iterator[str]:
        """Send a user message and yield streamed response chunks."""
        self._history.append({"role": "user", "content": user_message})
        api_key = _get_api_key()
        payload = {
            "model": self.model,
            "stream": True,
            "messages": self._history,
        }
        accumulated = []
        for chunk in _stream_request(api_key, payload):
            accumulated.append(chunk)
            yield chunk
        full_response = "".join(accumulated)
        self._history.append({"role": "assistant", "content": full_response})


def _stream_request(api_key: str, payload: dict) -> Iterator[str]:
    headers = _build_headers(api_key)
    with httpx.Client(timeout=120) as client:
        with client.stream("POST", _OPENROUTER_URL, json=payload, headers=headers) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                line = line.strip()
                if not line or line == "data: [DONE]":
                    continue
                if line.startswith("data: "):
                    data = line[6:]
                    try:
                        msg = json.loads(data)
                        delta = msg["choices"][0]["delta"].get("content", "")
                        if delta:
                            yield delta
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue


def transcript_hash(transcript: str) -> str:
    return hashlib.sha1(transcript.encode("utf-8")).hexdigest()


def prompt_version() -> int:
    return PROMPT_VERSION


def resolve_system_prompt(custom: str | None) -> str:
    """Return custom system prompt or the built-in default."""
    return custom if custom is not None else _SYSTEM_PROMPT


def build_system_prompt(custom: str | None = None, rules: str | None = None) -> str:
    """
    Compose the final system prompt.

    - base  = custom if provided, else the built-in forensic prompt
    - rules = appended under a section header so the LLM can cite specific articles
    """
    base = custom if custom is not None else _SYSTEM_PROMPT
    if not rules:
        return base
    return base + "\n\n---\n\n## Channel rules in effect\n\n" + rules.strip()


def estimate_input_tokens(system_prompt: str, transcript: str) -> int:
    """Rough token count using the ~4 chars/token heuristic (adequate for Claude/GPT)."""
    return max(1, (len(system_prompt) + len(transcript)) // 4)


def fetch_model_pricing(model: str) -> dict[str, float] | None:
    """
    Query OpenRouter's public /api/v1/models endpoint for per-token pricing.
    Returns {"prompt": float, "completion": float} in USD/token, or None on failure.
    """
    try:
        with httpx.Client(timeout=6) as client:
            resp = client.get("https://openrouter.ai/api/v1/models")
            resp.raise_for_status()
            for entry in resp.json().get("data", []):
                if entry.get("id") == model:
                    p = entry.get("pricing", {})
                    return {
                        "prompt": float(p.get("prompt") or 0),
                        "completion": float(p.get("completion") or 0),
                    }
    except Exception:
        pass
    return None
