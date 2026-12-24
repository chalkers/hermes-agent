"""Vision declarations on individual OpenAI-compatible /models rows."""

from __future__ import annotations

from typing import Any


def _vision_declaration(row: dict[str, Any]) -> bool | None:
    """Missing, malformed or disagreeing declarations are not evidence of image support."""
    if row.get("enabled", True) is not True:
        return False
    verdicts = set()
    caps = row.get("capabilities")
    if isinstance(caps, dict) and "vision" in caps:
        if not isinstance(caps["vision"], bool):
            return None
        verdicts.add(caps["vision"])
    for source in (row, row.get("architecture")):
        if not isinstance(source, dict) or "input_modalities" not in source:
            continue
        modes = source["input_modalities"]
        if not isinstance(modes, list) or not modes or not all(isinstance(m, str) and m for m in modes):
            return None
        verdicts.add("image" in modes)
    return verdicts.pop() if len(verdicts) == 1 else None


def with_vision(cache: dict[str, dict[str, Any]], rows: list) -> dict[str, dict[str, Any]]:
    """Attach a verdict only to unique, explicit ids, not aliases generated for pricing."""
    declarations: dict[str, bool | None] = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if isinstance(key, str) and key in cache:
            declarations[key] = None if key in declarations else _vision_declaration(row)
    for key, verdict in declarations.items():
        if verdict is not None:
            # Short names can share the exact same entry object. Do not mutate it.
            cache[key] = {**cache[key], "supports_vision": verdict}
    return cache
