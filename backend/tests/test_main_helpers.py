from datetime import datetime, timezone

from app.main import _iso, _load_payload, _stamp


def test_load_payload_parses_json_string():
    assert _load_payload('{"a": 1}') == {"a": 1}
    assert _load_payload({"a": 1}) == {"a": 1}


def test_iso_handles_none_naive_and_aware():
    assert _iso(None) is None
    assert _iso(datetime(2026, 12, 7, 10, 30, 0, tzinfo=timezone.utc)) == "2026-12-07T10:30:00Z"
    assert _iso(datetime(2026, 12, 7, 10, 30, 0)) == "2026-12-07T10:30:00Z"


def test_stamp_formats_compact_utc():
    assert _stamp(datetime(2026, 12, 7, 10, 30, 5, tzinfo=timezone.utc)) == "20261207T103005"
    assert _stamp(datetime(2026, 12, 7, 10, 30, 5)) == "20261207T103005"
