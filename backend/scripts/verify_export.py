#!/usr/bin/env python3
"""离线校验导出 JSON 的哈希链。不连接数据库，不读取密钥。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.events import ZERO_HASH, chain_hash  # noqa: E402


def verify(data: dict) -> int | None:
    events = data.get("events") or []
    prev = ZERO_HASH
    for index, event in enumerate(events):
        seq = event.get("seq")
        payload = event.get("payload")
        if seq != index or not isinstance(payload, dict):
            return seq if isinstance(seq, int) else index
        digest = chain_hash(prev, seq, payload)
        if event.get("prev_hash") != prev or event.get("event_hash") != digest:
            return seq
        prev = digest
    return None


def main() -> int:
    if len(sys.argv) != 2:
        print("用法: verify_export.py <export.json>", file=sys.stderr)
        return 2
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    failed = verify(data)
    if failed is not None:
        print(failed)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
