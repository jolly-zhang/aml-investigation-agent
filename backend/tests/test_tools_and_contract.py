import json
import os

import asyncpg
import pytest

from app.agent import Action, run_investigation
from app.events import ZERO_HASH, canonical_json, chain_hash
from app.tools import check_sanctions, get_alert_detail, query_kyc, query_transactions


class Settings:
    llm_api_key = "test-key"
    llm_base_url = "http://127.0.0.1:9/v1"
    llm_model = "test-model"
    llm_timeout_sec = 5
    llm_temperature = 0
    agent_max_steps = 6


async def _disconnected():
    return False


@pytest.fixture
async def conn():
    try:
        connection = await asyncpg.connect(os.environ["DATABASE_URL"])
        await connection.fetchval("SELECT 1 FROM alerts WHERE alert_id = 'AL-004'")
    except Exception as exc:
        pytest.skip(f"数据库不可用: {exc}")
    try:
        yield connection
    finally:
        await connection.execute("UPDATE alerts SET status = '待分诊'")
        await connection.close()


def _ids(outcome):
    return [item["evidence_id"] for item in outcome["evidence"]["items"]]


@pytest.mark.asyncio
async def test_tools_cover_ok_missing_invalid_and_limits(conn):
    ok_alert = await get_alert_detail(conn, "inv_test", "s1", {"alert_id": "AL-001"})
    assert ok_alert["status"] == "ok"
    assert "expected_decision" not in ok_alert["llm_payload"]
    assert "status" not in ok_alert["llm_payload"]
    assert ok_alert["llm_payload"]["evidence_ids"] == _ids(ok_alert)

    missing_alert = await get_alert_detail(conn, "inv_test", "s1", {"alert_id": "AL-404"})
    assert missing_alert["status"] == "not_found"
    assert missing_alert["llm_payload"]["evidence_ids"] == _ids(missing_alert)
    assert (await get_alert_detail(conn, "inv_test", "s1", {}))["status"] == "invalid_argument"

    ok_kyc = await query_kyc(conn, "inv_test", "s2", {"customer_id": "C-004"})
    assert ok_kyc["status"] == "ok"
    assert ok_kyc["llm_payload"]["evidence_ids"] == _ids(ok_kyc)
    assert set(ok_kyc["evidence"]["items"][0]["fields"]) == {
        "customer_id",
        "name",
        "risk_rating",
        "last_review",
        "occupation",
        "country",
    }
    assert (await query_kyc(conn, "inv_test", "s2", {"customer_id": "C-404"}))["status"] == "not_found"
    assert (await query_kyc(conn, "inv_test", "s2", {"customer_id": ""}))["status"] == "invalid_argument"

    ok_tx = await query_transactions(conn, "inv_test", "s3", {"customer_id": "C-001", "limit": 5})
    assert ok_tx["status"] == "ok"
    assert ok_tx["truncated"] is True
    assert ok_tx["total_count"] == 6
    assert ok_tx["llm_payload"]["evidence_ids"] == _ids(ok_tx)
    assert "hint" in ok_tx["llm_payload"]
    assert (await query_transactions(conn, "inv_test", "s3", {"customer_id": "C-404"}))["total_count"] == 0
    assert (await query_transactions(conn, "inv_test", "s3", {"customer_id": "C-001", "limit": 11}))["status"] == "invalid_argument"
    assert (await query_transactions(conn, "inv_test", "s3", {}))["status"] == "invalid_argument"

    hit = await check_sanctions(conn, "inv_test", "s4", {"names": ["ACME HARBOR LTD", "acme-harbor, ltd."]})
    assert hit["status"] == "ok"
    assert hit["llm_payload"]["matched_count"] == 1
    assert hit["llm_payload"]["evidence_ids"] == _ids(hit)
    miss = await check_sanctions(conn, "inv_test", "s4", {"names": ["NOT A LISTED NAME"]})
    assert miss["llm_payload"]["matched_count"] == 0
    assert miss["llm_payload"]["evidence_ids"] == _ids(miss)
    assert (await check_sanctions(conn, "inv_test", "s4", {"names": []}))["status"] == "invalid_argument"
    assert (await check_sanctions(conn, "inv_test", "s4", {"names": [f"NAME {i}" for i in range(31)]}))["status"] == "invalid_argument"


def _action(content, name, args, call_id):
    return Action(content, name, args, call_id)


def _script_close():
    async def complete(messages, _settings):
        tool_messages = [item for item in messages if item.get("role") == "tool"]
        if not tool_messages:
            return _action("读取预警，核对客户、金额和规则。", "get_alert_detail", {"alert_id": "AL-004"}, "call_1")
        if len(tool_messages) == 1:
            payload = json.loads(tool_messages[-1]["content"])
            return _action("核对客户风险评级、职业和国籍。", "query_kyc", {"customer_id": payload["customer_id"]}, "call_2")
        if len(tool_messages) == 2:
            payload = json.loads(tool_messages[-1]["content"])
            return _action(
                "核对窗口内交易金额是否与职业相符。",
                "query_transactions",
                {"customer_id": payload["customer_id"], "limit": 5},
                "call_3",
            )
        if len(tool_messages) == 3:
            names = ["BRIGHT LOOM STUDIO"]
            tx = json.loads(tool_messages[-1]["content"])
            for row in tx.get("top_by_amount") or []:
                name = row.get("counterparty")
                if name and name not in names:
                    names.append(name)
            return _action("核对客户名和对手方是否精确命中名单。", "check_sanctions", {"names": names}, "call_4")
        ids = []
        for item in tool_messages:
            for evidence_id in json.loads(item["content"]).get("evidence_ids") or []:
                if evidence_id not in ids:
                    ids.append(evidence_id)
        reason = (
            f"档案、流水和名单都已核对。依据 {ids[0]} 与 {ids[1]} ，"
            "客户为低风险，交易金额与纺织工作室的职业相符，名单没有精确命中，建议关闭。"
        )
        return _action(
            "材料已经足够，提交关闭建议。",
            "submit_final_conclusion",
            {
                "decision": "close",
                "reason": reason,
                "claims": [
                    {"text": "客户风险评级为低，职业是纺织工作室主理人。", "evidence_refs": [ids[1]]},
                    {"text": "窗口内交易金额较小，且名单筛查没有精确命中。", "evidence_refs": [ids[2], ids[3]]},
                ],
            },
            "call_5",
        )

    return complete


async def _run(conn, settings, alert_id, complete, monkeypatch):
    monkeypatch.setattr("app.agent.complete_chat", complete)
    events = []
    async for event in run_investigation(conn, settings, alert_id, _disconnected):
        events.append(event)
    return events


def _assert_chain(events):
    business = [event for event in events if event["type"] != "heartbeat"]
    assert [event["seq"] for event in business] == list(range(len(business)))
    prev = ZERO_HASH
    for event in business:
        digest = chain_hash(prev, event["seq"], event)
        prev = digest
    stored_types = [event["type"] for event in business]
    assert "heartbeat" not in stored_types
    assert stored_types[0] == "investigation_start"
    assert stored_types[-1] == "conclusion"
    conclusion = business[-1]
    assert conclusion["evidence_refs"]
    referenced = []
    for claim in conclusion["claims"]:
        referenced.extend(claim["evidence_refs"])
    assert conclusion["evidence_refs"] == list(dict.fromkeys(referenced))
    known = []
    for event in business:
        if event["type"] != "tool_result":
            continue
        for item in event["evidence"]["items"]:
            known.append(item["evidence_id"])
    assert all(evidence_id in known for evidence_id in conclusion["evidence_refs"])
    return business


@pytest.mark.asyncio
async def test_scripted_investigation_matches_database_and_survives_export_check(conn, monkeypatch, tmp_path, capsys):
    events = await _run(conn, Settings(), "AL-004", _script_close(), monkeypatch)
    business = _assert_chain(events)
    investigation_id = business[0]["investigation_id"]
    rows = await conn.fetch(
        """
        SELECT seq, event_type, payload, prev_hash, event_hash
        FROM step_events
        WHERE investigation_id = $1
        ORDER BY seq
        """,
        investigation_id,
    )
    assert [row["event_type"] for row in rows] == [event["type"] for event in business]
    prev = ZERO_HASH
    export_events = []
    for row, event in zip(rows, business):
        payload = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
        assert canonical_json(payload) == canonical_json(event)
        assert row["prev_hash"] == prev
        assert row["event_hash"] == chain_hash(prev, row["seq"], payload)
        prev = row["event_hash"]
        export_events.append(
            {
                "seq": row["seq"],
                "payload": payload,
                "prev_hash": row["prev_hash"],
                "event_hash": row["event_hash"],
            }
        )
    from scripts.verify_export import main, verify

    document = {"events": export_events}
    assert verify(document) is None
    path = tmp_path / "export.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["verify_export.py", str(path)])
    assert main() == 0
    tampered = json.loads(path.read_text(encoding="utf-8"))
    tampered["events"][1]["payload"]["tool"] = "query_kyc"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(tampered), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["verify_export.py", str(bad)])
    assert main() == 1
    printed = capsys.readouterr().out.strip().splitlines()[-1]
    assert printed == "1"


@pytest.mark.asyncio
async def test_step_cap_and_missing_tool_call_stop_without_a_script(conn, monkeypatch):
    async def always_alert(_messages, _settings):
        return _action("再次读取同一条预警。", "get_alert_detail", {"alert_id": "AL-005"}, "call_x")

    settings = Settings()
    settings.agent_max_steps = 2
    events = await _run(conn, settings, "AL-005", always_alert, monkeypatch)
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "MAX_STEPS_EXCEEDED"
    status = await conn.fetchval("SELECT status FROM alerts WHERE alert_id = 'AL-005'")
    assert status == "未完成"

    async def no_tool(_messages, _settings):
        return Action("只写文字", None, None, None)

    events = await _run(conn, Settings(), "AL-005", no_tool, monkeypatch)
    assert events[-1]["code"] == "LLM_NO_TOOL_CALL"


@pytest.mark.asyncio
async def test_repeated_invalid_conclusion_fails_the_investigation(conn, monkeypatch):
    async def bad_conclusion(_messages, _settings):
        return _action(
            "材料不足，仍然尝试提交结论。",
            "submit_final_conclusion",
            {"decision": "close", "reason": "太短", "claims": []},
            "call_bad",
        )

    events = await _run(conn, Settings(), "AL-003", bad_conclusion, monkeypatch)
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "INVALID_CONCLUSION"
    status = await conn.fetchval("SELECT status FROM alerts WHERE alert_id = 'AL-003'")
    assert status == "失败"
