from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

ZERO_HASH = "0" * 64


def to_jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        number = float(value)
        if number.is_integer():
            return int(number)
        return number
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    return value


def format_amount(value) -> str:
    """Format a numeric amount with thousands separators for display."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if value.is_integer():
            return f"{int(value):,}"
        return f"{value:,.2f}"
    return str(value)


def canonical_json(payload: dict) -> str:
    return json.dumps(to_jsonable(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def chain_hash(prev_hash: str, seq: int, payload: dict) -> str:
    material = prev_hash + "\n" + str(seq) + "\n" + canonical_json(payload)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def dumps_event(payload: dict) -> str:
    return json.dumps(to_jsonable(payload), ensure_ascii=False, separators=(",", ":"))


def format_sse(payload: dict) -> str:
    return "data: " + dumps_event(payload) + "\n\n"


def limit_llm_payload(payload: dict, limit: int = 1200) -> tuple[dict, bool]:
    def size(value: dict) -> int:
        return len(canonical_json(value))

    clean = to_jsonable(payload)
    if size(clean) <= limit:
        return clean, False
    current = dict(clean)
    while size(current) > limit:
        lists = [
            key
            for key, value in current.items()
            if key != "evidence_ids" and isinstance(value, list) and value
        ]
        if not lists:
            break
        key = max(lists, key=lambda name: len(canonical_json(current[name])))
        shortened = current[key][:-1]
        if shortened:
            current[key] = shortened
        else:
            current.pop(key)
    while size(current) > limit:
        keys = [key for key in current if key != "evidence_ids"]
        if not keys:
            break
        key = max(keys, key=lambda name: len(canonical_json({name: current[name]})))
        current.pop(key)
    if size(current) > limit:
        current = {"evidence_ids": clean.get("evidence_ids", [])}
    return current, True
