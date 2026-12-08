from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from datetime import datetime, timezone

import httpx

from app.errors import ERROR_SPEC
from app.events import ZERO_HASH, chain_hash, dumps_event, limit_llm_payload, to_jsonable
from app.tools import EXECUTORS

SYSTEM_PROMPT = """你是反洗钱预警证据组装助手。你只为调查员收集并核对证据，并给出 escalate 或 close 的建议。你不执行分诊，不关闭预警。

可用工具：
- get_alert_detail：按 alert_id 读取预警。找不到时 status 为 not_found。
- query_kyc：按 customer_id 读取档案。risk_rating 只可能是 low、medium、high。找不到时 status 为 not_found。
- query_transactions：按 customer_id 查询流水。txn_type 只可能是 wire_out、wire_in、cash_deposit、crypto_out、crypto_in、internal_transfer。since_days 默认 90，limit 默认 5、最大 10。返回里的 hint 说明可以调整 since_days 和 limit 再查。找不到客户的流水时笔数为 0，这是有效结果。
- check_sanctions：对 names 做精确匹配（忽略大小写、空格和标点）。未命中时 matched_count 为 0，这是有效证据。
- submit_final_conclusion：唯一可以提交结论的方式。不要输出自由 JSON，不要只写一段文字当作结论。evidence_refs 只填写工具结果里的证据序号，形如 s2:1，不要写 investigation_id，不要编造序号。

规则：
1. 提交结论前，至少调用过 3 个不同的数据工具（不含 submit_final_conclusion）。
2. reason 去掉首尾空白后至少 50 个字符，并且必须原样写入至少一个工具返回的证据序号，形如 s2:1。不要写 investigation_id。
3. claims 为 2 到 6 条。每条 text 至少 20 个字符，只写工具结果里出现过的事实。每条 evidence_refs 为 1 到 3 个证据序号，只能从 llm_payload.evidence_ids 或 matches[].evidence_id 原样抄写，形如 s2:1。
4. 禁止编造工具结果中没有的名称、金额或命中。
5. 调用 check_sanctions 时至少传入客户名。如果已经查到流水，把交易对手方去重后一并传入。
6. 金额都是 USD，可以直接比较。
7. 制裁名单精确命中时，强烈倾向 escalate。无命中、低风险、且金额与职业相符时，可以 close。无命中但风险评级为 high、且金额与职业明显不符时，倾向 escalate。材料不够时继续调用工具，不要猜测。
8. 每次调用工具时，用文字说明本步要核对的问题。说明只描述这一步，不要安排后续步骤的固定顺序。

请使用中文撰写说明和结论。"""

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "get_alert_detail",
            "description": "按预警编号读取预警详情",
            "parameters": {
                "type": "object",
                "properties": {"alert_id": {"type": "string"}},
                "required": ["alert_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_kyc",
            "description": "按客户编号读取 KYC 档案",
            "parameters": {
                "type": "object",
                "properties": {"customer_id": {"type": "string"}},
                "required": ["customer_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_transactions",
            "description": "查询客户在指定天数内的交易流水",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {"type": "string"},
                    "since_days": {"type": "integer"},
                    "limit": {"type": "integer"},
                },
                "required": ["customer_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_sanctions",
            "description": "对一组名称做制裁名单精确匹配",
            "parameters": {
                "type": "object",
                "properties": {"names": {"type": "array", "items": {"type": "string"}}},
                "required": ["names"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_final_conclusion",
            "description": "提交调查结论。reason 至少 50 字，并写入至少一个证据序号，形如 s2:1。claims 为 2 到 6 条。evidence_refs 只填 s2:1 这种序号，不要写 investigation_id。",
            "parameters": {
                "type": "object",
                "properties": {
                    "decision": {"type": "string", "enum": ["escalate", "close"]},
                    "reason": {"type": "string"},
                    "claims": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 6,
                        "items": {
                            "type": "object",
                            "properties": {
                                "text": {"type": "string"},
                                "evidence_refs": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "minItems": 1,
                                    "maxItems": 3,
                                },
                            },
                            "required": ["text", "evidence_refs"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["decision", "reason", "claims"],
                "additionalProperties": False,
            },
        },
    },
]


class LlmFailure(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Action:
    def __init__(self, content, tool_name, tool_args, tool_call_id, error_code=None, reasoning_content=""):
        self.content = content or ""
        self.tool_name = tool_name
        self.tool_args = tool_args if isinstance(tool_args, dict) else {}
        self.tool_call_id = tool_call_id
        self.error_code = error_code
        self.reasoning_content = reasoning_content or ""


class ClientAbort(Exception):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_investigation_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"inv_{stamp}_{secrets.token_hex(2)}"


_SHORT_REF = re.compile(r"(?<![A-Za-z0-9_:])s\d+:\d+")


def short_evidence_ref(evidence_id: str) -> str:
    if isinstance(evidence_id, str) and evidence_id.startswith("inv_") and ":s" in evidence_id:
        return evidence_id.split(":", 1)[1]
    return evidence_id


def shorten_evidence_ids(value):
    if isinstance(value, dict):
        shortened = {}
        for key, item in value.items():
            if key == "evidence_id" and isinstance(item, str):
                shortened[key] = short_evidence_ref(item)
            elif key == "evidence_ids" and isinstance(item, list):
                shortened[key] = [short_evidence_ref(entry) if isinstance(entry, str) else entry for entry in item]
            else:
                shortened[key] = shorten_evidence_ids(item)
        return shortened
    if isinstance(value, list):
        return [shorten_evidence_ids(item) for item in value]
    return value


def resolve_evidence_ref(ref, investigation_id: str, known_ids: set):
    if not isinstance(ref, str):
        return None
    token = ref.strip()
    if not token:
        return None
    if token in known_ids:
        return token
    full = f"{investigation_id}:{token}"
    if full in known_ids:
        return full
    return None


def expand_reason(reason: str, investigation_id: str, known_ids: set) -> str:
    def replace(match):
        full = f"{investigation_id}:{match.group(0)}"
        if full in known_ids:
            return full
        return match.group(0)

    return _SHORT_REF.sub(replace, reason)


def validate_conclusion(args: dict, known_ids: set, investigation_id: str) -> list:
    errors = []
    if not isinstance(args, dict):
        return ["结论参数必须是对象"]
    decision = args.get("decision")
    if decision not in ("escalate", "close"):
        errors.append("decision 只能是 escalate 或 close")
    reason = args.get("reason")
    reason_text = reason.strip() if isinstance(reason, str) else ""
    if len(reason_text) < 50:
        errors.append("reason 去首尾空白后至少 50 个字符")
    claims = args.get("claims")
    if not isinstance(claims, list) or not 2 <= len(claims) <= 6:
        errors.append("claims 数量必须为 2 到 6")
        claims = []
    used = []
    for index, claim in enumerate(claims, start=1):
        if not isinstance(claim, dict):
            errors.append(f"第 {index} 条主张必须是对象")
            continue
        text = claim.get("text")
        text = text.strip() if isinstance(text, str) else ""
        if len(text) < 20:
            errors.append(f"第 {index} 条主张 text 至少 20 个字符")
        refs = claim.get("evidence_refs")
        if not isinstance(refs, list) or not 1 <= len(refs) <= 3:
            errors.append(f"第 {index} 条主张 evidence_refs 数量必须为 1 到 3")
            refs = []
        if len(refs) != len(set(refs)):
            errors.append(f"第 {index} 条主张 evidence_refs 有重复")
        resolved = []
        for ref in refs:
            full = resolve_evidence_ref(ref, investigation_id, known_ids)
            if full is None:
                errors.append(f"未知 evidence_id: {ref}")
            elif full not in resolved:
                resolved.append(full)
        for full in resolved:
            if full not in used:
                used.append(full)
    mentioned = {match.group(0) for match in _SHORT_REF.finditer(reason_text)}
    if not any(evidence_id in reason_text or short_evidence_ref(evidence_id) in mentioned for evidence_id in used):
        errors.append("reason 必须包含至少一个本次证据序号，形如 s2:1")
    return errors


def build_claims(raw_claims: list, investigation_id: str, known_ids: set) -> tuple:
    claims = []
    evidence_refs = []
    for index, claim in enumerate(raw_claims, start=1):
        refs = []
        for ref in claim["evidence_refs"]:
            full = resolve_evidence_ref(ref, investigation_id, known_ids) or ref
            if full not in refs:
                refs.append(full)
            if full not in evidence_refs:
                evidence_refs.append(full)
        claims.append({"claim_id": f"c{index}", "text": claim["text"].strip(), "evidence_refs": refs})
    return claims, evidence_refs


def parse_completion(data: dict) -> Action:
    choices = data.get("choices") or []
    if not choices:
        raise LlmFailure("LLM_ERROR")
    message = choices[0].get("message") or {}
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    reasoning_content = message.get("reasoning_content") or ""
    if not isinstance(reasoning_content, str):
        reasoning_content = ""
    if not content.strip() and reasoning_content.strip():
        content = reasoning_content.strip()
    tool_calls = message.get("tool_calls") or []
    if not tool_calls:
        return Action(content, None, None, None)
    call = tool_calls[0]
    function = call.get("function") or {}
    raw_args = function.get("arguments") or "{}"
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args) if raw_args.strip() else {}
        except json.JSONDecodeError:
            parsed = {}
    elif isinstance(raw_args, dict):
        parsed = raw_args
    else:
        parsed = {}
    return Action(
        content,
        function.get("name"),
        parsed,
        call.get("id") or f"call_{secrets.token_hex(4)}",
        reasoning_content=reasoning_content,
    )


async def complete_chat_once(messages: list, settings) -> Action:
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": settings.llm_model,
        "temperature": settings.llm_temperature,
        "tools": TOOL_SCHEMAS,
        "tool_choice": "required",
        "messages": messages,
    }
    if "deepseek" in settings.llm_base_url.lower():
        body["thinking"] = {"type": "enabled"}
    timeout = httpx.Timeout(settings.llm_timeout_sec)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {settings.llm_api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
            )
    except httpx.TimeoutException as exc:
        raise LlmFailure("LLM_TIMEOUT") from exc
    except httpx.HTTPError as exc:
        raise LlmFailure("LLM_ERROR") from exc
    if response.status_code < 200 or response.status_code >= 300:
        raise LlmFailure("LLM_ERROR")
    try:
        return parse_completion(response.json())
    except LlmFailure:
        raise
    except Exception as exc:
        raise LlmFailure("LLM_ERROR") from exc


async def complete_chat(messages: list, settings) -> Action:
    delays = (1, 2)
    last_code = "LLM_ERROR"
    for attempt in range(3):
        try:
            return await complete_chat_once(messages, settings)
        except LlmFailure as exc:
            last_code = exc.code
            if attempt == 2:
                return Action("", None, None, None, error_code=last_code)
            await asyncio.sleep(delays[attempt])
    return Action("", None, None, None, error_code=last_code)


def _assistant_message(action: Action) -> dict:
    message = {
        "role": "assistant",
        "content": action.content,
        "tool_calls": [
            {
                "id": action.tool_call_id,
                "type": "function",
                "function": {
                    "name": action.tool_name,
                    "arguments": json.dumps(action.tool_args, ensure_ascii=False),
                },
            }
        ],
    }
    if action.reasoning_content:
        message["reasoning_content"] = action.reasoning_content
    return message


def _tool_message(action: Action, content: str) -> dict:
    return {"role": "tool", "tool_call_id": action.tool_call_id, "content": content}


async def _persist(conn, investigation_id: str, alert_id: str, event: dict, prev_hash: str, columns: dict) -> str:
    digest = chain_hash(prev_hash, event["seq"], event)
    await conn.execute(
        """
        INSERT INTO step_events (
          investigation_id, alert_id, seq, event_type, step_id, tool_name,
          tool_input, tool_output, reasoning_summary, payload, prev_hash, event_hash
        ) VALUES (
          $1, $2, $3, $4, $5, $6,
          $7::jsonb, $8::jsonb, $9, $10::jsonb, $11, $12
        )
        """,
        investigation_id,
        alert_id,
        event["seq"],
        event["type"],
        columns.get("step_id"),
        columns.get("tool_name"),
        _json_or_none(columns.get("tool_input")),
        _json_or_none(columns.get("tool_output")),
        columns.get("reasoning_summary"),
        dumps_event(event),
        prev_hash,
        digest,
    )
    return digest


def _json_or_none(value):
    if value is None:
        return None
    return dumps_event(value)


async def _finish(conn, investigation_id: str, alert_id: str, code: str, max_steps: int) -> None:
    spec = ERROR_SPEC[code]
    message = spec["message"].format(max_steps=max_steps)
    await conn.execute(
        """
        UPDATE investigations
        SET status = $2, finished_at = now(), step_count = (
          SELECT count(*) FROM step_events
          WHERE investigation_id = $1 AND event_type = 'step_start'
        )
        WHERE investigation_id = $1
        """,
        investigation_id,
        spec["investigation_status"],
    )
    await conn.execute(
        "UPDATE alerts SET status = $2 WHERE alert_id = $1",
        alert_id,
        spec["alert_status"],
    )
    return message


async def run_investigation(conn, settings, alert_id: str, is_disconnected):
    investigation_id = new_investigation_id()
    started_at = utc_now()
    started_db = datetime.strptime(started_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    await conn.execute(
        """
        INSERT INTO investigations (investigation_id, alert_id, status, step_count, started_at)
        VALUES ($1, $2, 'running', 0, $3::timestamptz)
        """,
        investigation_id,
        alert_id,
        started_db,
    )
    await conn.execute("UPDATE alerts SET status = '调查中' WHERE alert_id = $1", alert_id)

    seq = 0
    prev_hash = ZERO_HASH
    known_ids = []
    done = 0
    tool_reminders = 0
    conclusion_reminders = 0
    streak_tool = None
    streak_count = 0
    data_tool_count = 0
    last_sent = time.monotonic()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"请组装预警 {alert_id} 的证据。alert_id 是 {alert_id}。"},
    ]

    async def watch_disconnect():
        while True:
            try:
                disconnected = await is_disconnected()
            except Exception:
                return True
            if disconnected:
                return True
            await asyncio.sleep(0.2)

    disc_task = asyncio.create_task(watch_disconnect())

    async def persist_and_track(event, columns):
        nonlocal prev_hash, last_sent
        prev_hash = await _persist(conn, investigation_id, alert_id, event, prev_hash, columns)
        last_sent = time.monotonic()
        return event

    def heartbeat():
        nonlocal last_sent
        last_sent = time.monotonic()
        return {
            "type": "heartbeat",
            "investigation_id": investigation_id,
            "heartbeat_at": utc_now(),
            "seq": None,
        }

    async def next_action():
        task = asyncio.create_task(complete_chat(messages, settings))
        try:
            while not task.done():
                if disc_task.done() and disc_task.result():
                    task.cancel()
                    raise ClientAbort()
                remain = 5 - (time.monotonic() - last_sent)
                timeout = remain if remain > 0 else 0.01
                finished, _pending = await asyncio.wait(
                    {task, disc_task},
                    timeout=timeout,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if disc_task in finished and disc_task.result():
                    task.cancel()
                    raise ClientAbort()
                if task in finished:
                    yield task.result()
                    return
                yield heartbeat()
            yield task.result()
        finally:
            if not task.done():
                task.cancel()

    try:
        start_event = {
            "type": "investigation_start",
            "investigation_id": investigation_id,
            "alert_id": alert_id,
            "started_at": started_at,
            "seq": seq,
        }
        yield await persist_and_track(start_event, {})

        while True:
            if disc_task.done() and disc_task.result():
                raise ClientAbort()
            if done >= settings.agent_max_steps:
                async for item in _emit_error(
                    conn, investigation_id, alert_id, "MAX_STEPS_EXCEEDED", settings.agent_max_steps, seq, persist_and_track
                ):
                    yield item
                return

            action = None
            async for item in next_action():
                if isinstance(item, Action):
                    action = item
                    break
                yield item
            if action is None:
                raise ClientAbort()

            if action.error_code:
                async for item in _emit_error(
                    conn, investigation_id, alert_id, action.error_code, settings.agent_max_steps, seq, persist_and_track
                ):
                    yield item
                return

            if not action.tool_name:
                if tool_reminders >= 2:
                    async for item in _emit_error(
                        conn,
                        investigation_id,
                        alert_id,
                        "LLM_NO_TOOL_CALL",
                        settings.agent_max_steps,
                        seq,
                        persist_and_track,
                    ):
                        yield item
                    return
                tool_reminders += 1
                messages.append(
                    {
                        "role": "user",
                        "content": "你必须调用一个工具。结论只能通过 submit_final_conclusion 提交，不要只回复文字。",
                    }
                )
                continue

            if not action.content.strip():
                messages.append(
                    {"role": "user", "content": "请用文字说明本步要核对的问题，并重新发起工具调用。"}
                )
                action = None
                async for item in next_action():
                    if isinstance(item, Action):
                        action = item
                        break
                    yield item
                if action is None:
                    raise ClientAbort()
                if action.error_code:
                    async for item in _emit_error(
                        conn, investigation_id, alert_id, action.error_code, settings.agent_max_steps, seq, persist_and_track
                    ):
                        yield item
                    return
                if not action.tool_name:
                    if tool_reminders >= 2:
                        async for item in _emit_error(
                            conn,
                            investigation_id,
                            alert_id,
                            "LLM_NO_TOOL_CALL",
                            settings.agent_max_steps,
                            seq,
                            persist_and_track,
                        ):
                            yield item
                        return
                    tool_reminders += 1
                    messages.append(
                        {
                            "role": "user",
                            "content": "你必须调用一个工具。结论只能通过 submit_final_conclusion 提交，不要只回复文字。",
                        }
                    )
                    continue
                if not action.content.strip():
                    action.content = "未提供逐步理由"

            tool_reminders = 0
            if not action.tool_call_id:
                action.tool_call_id = f"call_{secrets.token_hex(4)}"

            if action.tool_name == "submit_final_conclusion":
                problems = validate_conclusion(action.tool_args, set(known_ids), investigation_id)
                if problems:
                    if conclusion_reminders >= 2:
                        async for item in _emit_error(
                            conn,
                            investigation_id,
                            alert_id,
                            "INVALID_CONCLUSION",
                            settings.agent_max_steps,
                            seq,
                            persist_and_track,
                        ):
                            yield item
                        return
                    conclusion_reminders += 1
                    messages.append(_assistant_message(action))
                    messages.append(
                        _tool_message(
                            action,
                            json.dumps(
                                {
                                    "status": "invalid_argument",
                                    "message": "；".join(problems),
                                    "valid_evidence_ids": [short_evidence_ref(item) for item in known_ids],
                                },
                                ensure_ascii=False,
                            ),
                        )
                    )
                    continue
                done += 1
                seq += 1
                step_id = f"s{done}"
                known = set(known_ids)
                reason = expand_reason(action.tool_args["reason"].strip(), investigation_id, known)
                claims, evidence_refs = build_claims(action.tool_args["claims"], investigation_id, known)
                yield await persist_and_track(
                    {
                        "type": "step_start",
                        "investigation_id": investigation_id,
                        "seq": seq,
                        "step_id": step_id,
                        "tool": "submit_final_conclusion",
                        "tool_input": {
                            "decision": action.tool_args["decision"],
                            "reason": reason,
                            "claims": claims,
                        },
                        "reasoning": action.content.strip(),
                    },
                    {
                        "step_id": step_id,
                        "tool_name": "submit_final_conclusion",
                        "tool_input": {
                            "decision": action.tool_args["decision"],
                            "reason": reason,
                            "claims": claims,
                        },
                        "reasoning_summary": action.content.strip(),
                    },
                )
                seq += 1
                finished_at = utc_now()
                finished_db = datetime.strptime(finished_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                conclusion = {
                    "type": "conclusion",
                    "investigation_id": investigation_id,
                    "seq": seq,
                    "decision": action.tool_args["decision"],
                    "reason": reason,
                    "claims": claims,
                    "evidence_refs": evidence_refs,
                    "steps_used": data_tool_count,
                    "finished_at": finished_at,
                }
                yield await persist_and_track(
                    conclusion,
                    {
                        "step_id": step_id,
                        "tool_name": "submit_final_conclusion",
                        "reasoning_summary": conclusion["reason"],
                    },
                )
                await conn.execute(
                    """
                    UPDATE investigations
                    SET status = 'completed', decision = $2, reason = $3, step_count = $4, finished_at = $5::timestamptz
                    WHERE investigation_id = $1
                    """,
                    investigation_id,
                    conclusion["decision"],
                    conclusion["reason"],
                    done,
                    finished_db,
                )
                await conn.execute("UPDATE alerts SET status = '已完成' WHERE alert_id = $1", alert_id)
                return

            executor = EXECUTORS.get(action.tool_name)
            if executor is None:
                done += 1
                seq += 1
                step_id = f"s{done}"
                outcome = {
                    "status": "error",
                    "error_code": "UNKNOWN_TOOL",
                    "summary": f"未知工具 {action.tool_name}",
                    "message": f"没有名为 {action.tool_name} 的工具，请改用给定工具",
                    "llm_payload": {"evidence_ids": [], "message": f"未知工具 {action.tool_name}"},
                    "evidence": {"type": "alert_detail", "items": []},
                    "truncated": False,
                }
            else:
                done += 1
                seq += 1
                step_id = f"s{done}"
                started = time.perf_counter()
                outcome = await executor(conn, investigation_id, step_id, action.tool_args)
                outcome["duration_ms"] = int((time.perf_counter() - started) * 1000)

            yield await persist_and_track(
                {
                    "type": "step_start",
                    "investigation_id": investigation_id,
                    "seq": seq,
                    "step_id": step_id,
                    "tool": action.tool_name,
                    "tool_input": to_jsonable(action.tool_args),
                    "reasoning": action.content.strip(),
                },
                {
                    "step_id": step_id,
                    "tool_name": action.tool_name,
                    "tool_input": to_jsonable(action.tool_args),
                    "reasoning_summary": action.content.strip(),
                },
            )
            seq += 1
            llm_payload, shrunk = limit_llm_payload(outcome["llm_payload"])
            truncated = bool(outcome.get("truncated")) or shrunk
            for item in outcome["evidence"]["items"]:
                evidence_id = item.get("evidence_id")
                if evidence_id and evidence_id not in known_ids:
                    known_ids.append(evidence_id)
            tool_event = {
                "type": "tool_result",
                "investigation_id": investigation_id,
                "seq": seq,
                "step_id": step_id,
                "tool": action.tool_name,
                "status": outcome["status"],
                "duration_ms": outcome.get("duration_ms", 0),
                "summary": outcome["summary"],
                "llm_payload": llm_payload,
                "evidence": outcome["evidence"],
                "truncated": truncated,
            }
            if outcome.get("total_count") is not None:
                tool_event["total_count"] = outcome["total_count"]
            yield await persist_and_track(
                tool_event,
                {
                    "step_id": step_id,
                    "tool_name": action.tool_name,
                    "tool_input": to_jsonable(action.tool_args),
                    "tool_output": outcome["evidence"],
                },
            )
            data_tool_count += 1
            messages.append(_assistant_message(action))
            messages.append(_tool_message(action, dumps_event(shorten_evidence_ids(llm_payload))))
            failed = outcome["status"] in ("error", "invalid_argument")
            if failed and streak_tool == action.tool_name:
                streak_count += 1
            elif failed:
                streak_tool = action.tool_name
                streak_count = 1
            else:
                streak_tool = None
                streak_count = 0
            if streak_count >= 2:
                async for item in _emit_error(
                    conn, investigation_id, alert_id, "TOOL_ERROR", settings.agent_max_steps, seq, persist_and_track
                ):
                    yield item
                return
    except ClientAbort:
        seq += 1
        try:
            message = await _finish(conn, investigation_id, alert_id, "ABORTED", settings.agent_max_steps)
            event = _error_event(investigation_id, seq, "ABORTED", message)
            yield await persist_and_track(event, {"reasoning_summary": message})
        except Exception:
            return
    except Exception:
        seq += 1
        try:
            message = await _finish(conn, investigation_id, alert_id, "DB_ERROR", settings.agent_max_steps)
            event = _error_event(investigation_id, seq, "DB_ERROR", message)
            yield await persist_and_track(event, {"reasoning_summary": message})
        except Exception:
            return
    finally:
        if not disc_task.done():
            disc_task.cancel()
        try:
            status = await conn.fetchval(
                "SELECT status FROM investigations WHERE investigation_id = $1",
                investigation_id,
            )
            if status == "running":
                seq += 1
                message = await _finish(conn, investigation_id, alert_id, "ABORTED", settings.agent_max_steps)
                event = _error_event(investigation_id, seq, "ABORTED", message)
                await _persist(
                    conn,
                    investigation_id,
                    alert_id,
                    event,
                    prev_hash,
                    {"reasoning_summary": message},
                )
        except Exception:
            pass


def _error_event(investigation_id: str, seq: int, code: str, message: str) -> dict:
    spec = ERROR_SPEC[code]
    return {
        "type": "error",
        "investigation_id": investigation_id,
        "seq": seq,
        "code": code,
        "message": message,
        "fatal": spec["fatal"],
        "recoverable": spec["recoverable"],
    }


async def _emit_error(conn, investigation_id, alert_id, code, max_steps, seq, persist):
    seq += 1
    message = await _finish(conn, investigation_id, alert_id, code, max_steps)
    if code == "MAX_STEPS_EXCEEDED":
        message = ERROR_SPEC[code]["message"].format(max_steps=max_steps)
    event = _error_event(investigation_id, seq, code, message)
    yield await persist(event, {"reasoning_summary": message})
