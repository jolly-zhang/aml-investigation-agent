from datetime import date, datetime, timezone
from decimal import Decimal

from app.events import canonical_json, dumps_event, format_amount, format_sse, to_jsonable


def test_to_jsonable_converts_decimal_integer_and_fraction():
    assert to_jsonable(Decimal("42")) == 42
    assert to_jsonable(Decimal("42.5")) == 42.5


def test_to_jsonable_converts_datetime_and_date():
    aware = datetime(2026, 12, 7, 10, 30, 0, tzinfo=timezone.utc)
    naive = datetime(2026, 12, 7, 10, 30, 0)
    assert to_jsonable(aware) == "2026-12-07T10:30:00Z"
    assert to_jsonable(naive) == "2026-12-07T10:30:00Z"
    assert to_jsonable(date(2026, 12, 7)) == "2026-12-07"


def test_to_jsonable_recurse_into_containers():
    value = {"k": [Decimal("1"), (Decimal("2"),)], "nested": {"d": Decimal("3")}}
    assert to_jsonable(value) == {"k": [1, [2]], "nested": {"d": 3}}


def test_canonical_json_sorts_keys_and_minifies():
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_dumps_event_and_format_sse():
    event = {"type": "conclusion", "decision": "close"}
    assert dumps_event(event) == '{"type":"conclusion","decision":"close"}'
    assert format_sse(event) == 'data: {"type":"conclusion","decision":"close"}\n\n'


def test_format_amount_thousands_separator():
    assert format_amount(486000) == "486,000"
    assert format_amount(75000) == "75,000"
    assert format_amount(486000.0) == "486,000"
    assert format_amount(1234.56) == "1,234.56"
    assert format_amount(True) == "True"
