"""Input parsing and UI-level validation helpers."""

from __future__ import annotations

from typing import Tuple
from pydantic import ValidationError


def format_pydantic_error(exc: ValidationError) -> str:
    """Convert a Pydantic ValidationError into concise user-friendly messages."""
    messages = []
    for err in exc.errors():
        loc = " -> ".join(str(part) for part in err.get("loc", []) if part != "__root__")
        msg = err.get("msg", "Invalid input")
        if msg.startswith("Value error, "):
            msg = msg.removeprefix("Value error, ")
        messages.append(f"{loc}: {msg}" if loc else msg)
    return " | ".join(messages)


def parse_safe_float(raw: str | float | int, default: float = 0.0) -> Tuple[bool, float]:
    """Parse a float safely from UI input."""
    try:
        return True, float(raw)
    except (TypeError, ValueError):
        return False, default
