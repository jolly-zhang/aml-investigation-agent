import json
from pathlib import Path

import pytest

from app.config import ConfigError, load_settings
from app.agent import build_claims, expand_reason, parse_completion, shorten_evidence_ids, validate_conclusion
from app.events import ZERO_HASH, chain_hash, limit_llm_payload
from app.pdf_report import MissingFont, render_investigation_pdf
from app.tools import _parse_positive_int, normalize_match_key
from scripts.verify_export import verify


def test_parse_completion_keeps_chinese_content_and_falls_back_to_reasoning():
    spoken = parse_completion(
        {
            "choices": [
                {
                    "message": {
                        "content": "先核对预警金额和规则。",
                        "reasoning_content": "Need the alert first.",
                        "tool_calls": [
                            {"id": "call_1", "function": {"name": "get_alert_detail", "arguments": "{\"alert_id\":\"AL-004\"}"}}
                        ],
                    }
                }
            ]
        }
    )
    assert spoken.content == "先核对预警金额和规则。"
    assert spoken.reasoning_content == "Need the alert first."
    silent = parse_completion(
        {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "reasoning_content": "先核对客户档案。",
                        "tool_calls": [{"id": "call_2", "function": {"name": "query_kyc", "arguments": "{}"}}],
                    }
                }
            ]
        }
    )
    assert silent.content == "先核对客户档案。"


def test_investigation_pdf_is_a_pdf_document():
    document = {
        "investigation_id": "inv_test",
        "alert_id": "AL-004",
        "status": "completed",
        "started_at": "2026-12-07T00:00:00Z",
        "finished_at": "2026-12-07T00:01:00Z",
        "decision": "close",
        "reason": "客户档案与流水已核对，名单未命中，建议关闭此预警并归档。",
        "claims": [{"claim_id": "c1", "text": "客户风险评级为低。", "evidence_refs": ["inv_test:s1:1"]}],
        "steps_used": 1,
        "events": [
            {
                "seq": 0,
                "event_type": "investigation_start",
                "payload": {"type": "investigation_start", "alert_id": "AL-004"},
                "event_hash": "a" * 64,
            },
            {
                "seq": 1,
                "event_type": "tool_result",
                "payload": {
                    "type": "tool_result",
                    "summary": "近 90 天共 1 笔",
                    "evidence": {
                        "type": "transactions",
                        "items": [
                            {
                                "evidence_id": "inv_test:s1:1",
                                "fields": {
                                    "txn_date": "2026-12-01",
                                    "amount": 800,
                                    "currency": "USD",
                                    "counterparty": "LOCAL THREAD SUPPLY",
                                    "txn_type": "wire_in",
                                },
                            }
                        ],
                    },
                },
                "event_hash": "b" * 64,
            },
        ],
    }
    try:
        content = render_investigation_pdf(document)
    except MissingFont:
        pytest.skip("本机没有中文字体")
    assert content.startswith(b"%PDF")
    assert len(content) > 1000


def test_match_key_strips_case_space_and_punctuation():
    assert normalize_match_key("ACME HARBOR LTD") == "acmeharborltd"
    assert normalize_match_key("ACME-HARBOR, LTD.") == "acmeharborltd"


def test_parse_positive_int_branches():
    assert _parse_positive_int(None, "since_days", 90, None) == (90, None)
    assert _parse_positive_int(7, "limit", 5, 10) == (7, None)
    assert _parse_positive_int(True, "limit", 5, 10) == (None, "limit 必须是整数")
    assert _parse_positive_int("5", "limit", 5, 10) == (None, "limit 必须是整数")
    assert _parse_positive_int(0, "since_days", 90, None) == (None, "since_days 必须是大于 0 的整数")
    assert _parse_positive_int(0, "limit", 5, 10) == (None, "limit 必须是 1 到 10 的整数，请改小后重试")
    assert _parse_positive_int(11, "limit", 5, 10) == (None, "limit 必须是 1 到 10 的整数，请改小后重试")


def test_conclusion_rejects_short_reason_unknown_id_and_accepts_valid():
    known = {"inv_1:s1:1", "inv_1:s2:1"}
    errors = validate_conclusion(
        {"decision": "close", "reason": "太短", "claims": [{"text": "短", "evidence_refs": ["missing"]}]},
        known,
        "inv_1",
    )
    assert errors
    reason = "客户档案与流水已核对，名单未命中。依据 inv_1:s1:1 ，金额与职业相符，建议关闭此预警并归档。"
    assert len(reason.strip()) >= 50
    assert validate_conclusion(
        {
            "decision": "close",
            "reason": reason,
            "claims": [
                {"text": "客户风险评级为低，职业与流水规模相符，可关闭。", "evidence_refs": ["inv_1:s1:1"]},
                {"text": "制裁名单筛查没有精确命中，因此无需升级处理。", "evidence_refs": ["inv_1:s2:1"]},
            ],
        },
        known,
        "inv_1",
    ) == []


def test_short_evidence_refs_are_prefixed_when_the_conclusion_is_built():
    known = {"inv_1:s1:1", "inv_1:s2:1"}
    reason = "客户档案与流水已核对，名单未命中。依据 s1:1 ，金额与职业相符，建议关闭此预警并归档，不再升级。"
    args = {
        "decision": "close",
        "reason": reason,
        "claims": [
            {"text": "客户风险评级为低，职业与流水规模相符，可关闭。", "evidence_refs": ["s1:1"]},
            {"text": "制裁名单筛查没有精确命中，因此无需升级处理。", "evidence_refs": ["s2:1"]},
        ],
    }
    assert validate_conclusion(args, known, "inv_1") == []
    claims, refs = build_claims(args["claims"], "inv_1", known)
    assert claims[0]["evidence_refs"] == ["inv_1:s1:1"]
    assert refs == ["inv_1:s1:1", "inv_1:s2:1"]
    assert "inv_1:s1:1" in expand_reason(reason, "inv_1", known)
    assert shorten_evidence_ids({"evidence_ids": ["inv_1:s2:1"], "matches": [{"evidence_id": "inv_1:s1:1"}]}) == {
        "evidence_ids": ["s2:1"],
        "matches": [{"evidence_id": "s1:1"}],
    }
    assert validate_conclusion(
        {"decision": "close", "reason": reason, "claims": [{"text": "这条引用不存在于本次调查的证据中。", "evidence_refs": ["s9:1"]}, {"text": "另一条主张同样引用了不存在的序号。", "evidence_refs": ["s1:1"]}]},
        known,
        "inv_1",
    )


def test_llm_payload_truncation_keeps_evidence_ids():
    payload = {"evidence_ids": ["inv_1:s1:1"], "blob": "x" * 2000, "note": "drop-me"}
    shrunk, truncated = limit_llm_payload(payload, limit=80)
    assert truncated
    assert shrunk["evidence_ids"] == ["inv_1:s1:1"]
    assert "blob" not in shrunk
    rows = {
        "evidence_ids": ["e1", "e2", "e3"],
        "total_count": 3,
        "top_by_amount": [{"evidence_id": f"e{i}", "counterparty": "X" * 40} for i in range(1, 4)],
    }
    kept, was_cut = limit_llm_payload(rows, limit=180)
    assert was_cut
    assert kept["evidence_ids"] == ["e1", "e2", "e3"]
    assert kept["total_count"] == 3
    assert 0 < len(kept["top_by_amount"]) < 3


def test_hash_chain_and_tamper_points_at_seq(tmp_path: Path):
    first = {"type": "investigation_start", "seq": 0, "alert_id": "AL-004"}
    second = {"type": "step_start", "seq": 1, "tool": "query_kyc"}
    hash_0 = chain_hash(ZERO_HASH, 0, first)
    hash_1 = chain_hash(hash_0, 1, second)
    document = {
        "events": [
            {"seq": 0, "payload": first, "prev_hash": ZERO_HASH, "event_hash": hash_0},
            {"seq": 1, "payload": second, "prev_hash": hash_0, "event_hash": hash_1},
        ]
    }
    assert verify(document) is None
    tampered = json.loads(json.dumps(document))
    tampered["events"][1]["payload"]["tool"] = "check_sanctions"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(tampered), encoding="utf-8")
    from scripts.verify_export import main
    import sys

    sys.argv = ["verify_export.py", str(path)]
    assert main() == 1


def test_missing_api_key_names_the_variable(monkeypatch):
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ConfigError, match="LLM_API_KEY"):
        load_settings(env_file=None)


def test_load_settings_reads_env_file_and_defaults(monkeypatch, tmp_path):
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    path.write_text(
        "LLM_API_KEY=file-key\n"
        "LLM_BASE_URL=http://file/v1\n"
        "LLM_MODEL=file-model\n"
        "DATABASE_URL=postgresql://u:p@h/db\n",
        encoding="utf-8",
    )
    settings = load_settings(str(path))
    assert settings.llm_api_key == "file-key"
    assert settings.llm_base_url == "http://file/v1"
    assert settings.llm_model == "file-model"
    assert settings.database_url == "postgresql://u:p@h/db"
    assert settings.agent_max_steps == 6
    assert settings.llm_timeout_sec == 20
    assert settings.llm_temperature == 0


def test_error_spec_has_required_keys():
    from app.errors import ERROR_SPEC

    for code, spec in ERROR_SPEC.items():
        assert {"fatal", "recoverable", "alert_status", "investigation_status", "message"} <= set(spec)
        assert spec["fatal"] is True


def test_agent_has_no_hardcoded_tool_sequence():
    text = Path("app/agent.py").read_text(encoding="utf-8")
    assert '["get_alert_detail", "query_kyc"' not in text
    assert "step == 1" not in text
    assert "if step_count ==" not in text
