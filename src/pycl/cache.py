from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any


def _sha1(*parts: str) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(p.encode("utf-8"))
    return h.hexdigest()


def _log_meta(log_path: str | Path) -> dict[str, int]:
    st = os.stat(log_path)
    return {"mtime": int(st.st_mtime), "size": st.st_size}


def _cache_dir(log_path: str | Path) -> Path:
    return Path(log_path).parent / ".cache"


def _paths(cache_dir: Path, layer: str, key: str) -> tuple[Path, Path]:
    d = cache_dir / layer
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{key}.json", d / f"{key}.meta"


def _valid(meta_path: Path, expected_meta: dict[str, int]) -> bool:
    if not meta_path.exists():
        return False
    try:
        stored = json.loads(meta_path.read_text())
        return stored == expected_meta
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Layer (a): window slice
# ---------------------------------------------------------------------------

def window_key(log_path: str | Path, t_from: str, t_to: str) -> str:
    meta = _log_meta(log_path)
    return _sha1(str(log_path), str(meta["mtime"]), str(meta["size"]), t_from, t_to)


def load_window(log_path: str | Path, key: str) -> list[str] | None:
    data_p, meta_p = _paths(_cache_dir(log_path), "a", key)
    if not _valid(meta_p, _log_meta(log_path)):
        return None
    if not data_p.exists():
        return None
    try:
        return json.loads(data_p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_window(log_path: str | Path, key: str, lines: list[str]) -> None:
    data_p, meta_p = _paths(_cache_dir(log_path), "a", key)
    data_p.write_text(json.dumps(lines, ensure_ascii=False), encoding="utf-8")
    meta_p.write_text(json.dumps(_log_meta(log_path)), encoding="utf-8")


# ---------------------------------------------------------------------------
# Layer (b): filtered identities + lines
# ---------------------------------------------------------------------------

def filter_key(window_key: str, nicks: list[str]) -> str:
    nick_str = ",".join(sorted(n.lower() for n in nicks))
    return _sha1(window_key, nick_str)


def load_filter(log_path: str | Path, key: str) -> Any | None:
    data_p, meta_p = _paths(_cache_dir(log_path), "b", key)
    if not _valid(meta_p, _log_meta(log_path)):
        return None
    if not data_p.exists():
        return None
    try:
        return json.loads(data_p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_filter(log_path: str | Path, key: str, payload: Any) -> None:
    data_p, meta_p = _paths(_cache_dir(log_path), "b", key)
    data_p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    meta_p.write_text(json.dumps(_log_meta(log_path)), encoding="utf-8")


# ---------------------------------------------------------------------------
# Layer (c): LLM analysis
# ---------------------------------------------------------------------------

def llm_key(content_hash: str, model: str, prompt_version: int) -> str:
    return _sha1(content_hash, model, str(prompt_version))


def load_llm(log_path: str | Path, key: str) -> Any | None:
    data_p, _ = _paths(_cache_dir(log_path), "c", key)
    if not data_p.exists():
        return None
    try:
        return json.loads(data_p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_llm(log_path: str | Path, key: str, payload: Any) -> None:
    data_p, _ = _paths(_cache_dir(log_path), "c", key)
    data_p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def content_hash(text: str) -> str:
    return _sha1(text)
