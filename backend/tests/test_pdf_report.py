from fpdf import FPDF

import pytest

from app.pdf_report import (
    MissingFont,
    _evidence_lines,
    _field_value,
    _text,
    format_tool_params,
    render_investigation_pdf,
)


def test_text_formats_none_list_and_dict():
    assert _text(None) == ""
    assert _text(["a", "b"]) == "a、b"
    assert _text({"amount": 100}) == "金额 100"
    assert _text(42) == "42"


def test_field_value_maps_risk_and_txn_labels():
    assert _field_value("risk_rating", "high") == "高"
    assert _field_value("risk_rating", "medium") == "中"
    assert _field_value("txn_type", "wire_in") == "电汇转入"
    assert _field_value("txn_type", "crypto_out") == "加密资产转出"
    assert _field_value("amount", 100) == "100"


def test_format_tool_params_handles_dict_str_and_none():
    assert format_tool_params({"customer_id": "C-1"}) == '{"customer_id": "C-1"}'
    assert format_tool_params('{"a": 1}') == '{"a": 1}'
    assert format_tool_params("[1, 2]") == "[1, 2]"
    assert format_tool_params("plain text") == "plain text"
    assert format_tool_params(None) == "{}"


def test_field_value_formats_amount():
    assert _field_value("amount", 486000) == "486,000"
    assert _field_value("amount", 75000) == "75,000"
    assert _field_value("amount", 1234.56) == "1,234.56"


def test_evidence_lines_order_fields_canonically():
    evidence = {
        "type": "alert_detail",
        "items": [
            {
                "evidence_id": "inv_1:s1:1",
                "fields": {"status": "待分诊", "rule": "大额跨境电汇", "alert_id": "AL-001"},
            }
        ],
    }
    lines = _evidence_lines(evidence)
    assert "预警编号" in lines[0]
    assert lines[0].index("预警编号") < lines[0].index("触发规则")


def _render_text(document):
    captured = []
    original = FPDF.multi_cell

    def capture(self, w, h=None, text="", *args, **kwargs):
        if text:
            captured.append(str(text))
        return original(self, w, h, text, *args, **kwargs)

    FPDF.multi_cell = capture
    try:
        render_investigation_pdf(document)
    finally:
        FPDF.multi_cell = original
    return captured


def test_trajectory_includes_conclusion():
    document = {
        "investigation_id": "inv_1",
        "alert_id": "AL-001",
        "status": "completed",
        "decision": "escalate",
        "reason": "r",
        "events": [
            {
                "seq": 0,
                "event_type": "investigation_start",
                "payload": {"type": "investigation_start", "alert_id": "AL-001"},
                "event_hash": "a" * 64,
            },
            {
                "seq": 1,
                "event_type": "conclusion",
                "payload": {"type": "conclusion", "decision": "escalate", "reason": "命中名单"},
                "event_hash": "b" * 64,
            },
        ],
    }
    try:
        text = _render_text(document)
    except MissingFont:
        pytest.skip("本机没有中文字体")
    joined = "\n".join(text)
    assert "建议升级" in joined
    assert "命中名单" in joined
