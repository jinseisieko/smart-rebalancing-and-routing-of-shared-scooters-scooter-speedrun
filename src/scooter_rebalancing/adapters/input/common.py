"""Shared validation helpers for JSON input adapters."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from ...core import InvalidInputError


def read_json(path: Path) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8-sig") as stream:
            value = json.load(stream)
    except (OSError, json.JSONDecodeError) as error:
        raise InvalidInputError(f"Cannot read JSON input {path}: {error}") from error
    if not isinstance(value, dict):
        raise InvalidInputError("Scenario root must be a JSON object")
    return value


def require_number(value: Any, name: str, minimum: float = 0.0) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value < minimum:
        raise InvalidInputError(f"{name} must be finite and >= {minimum}")
    return float(value)


def require_int(value: Any, name: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise InvalidInputError(f"{name} must be an integer >= {minimum}")
    return value


def require_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise InvalidInputError(f"{name} must be a non-empty string")
    return value


def require_list(value: Any, name: str) -> list[Any]:
    if not isinstance(value, list):
        raise InvalidInputError(f"{name} must be a list")
    return value
