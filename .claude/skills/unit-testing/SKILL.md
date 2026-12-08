---
name: unit-testing
description: 为 aml-agent 编写/补齐单元测试与数据库集成测试。当需要给后端 Python(FastAPI/asyncpg) 或前端 TypeScript(Next.js) 新增、审查或补齐测试时使用。
---

# aml-agent 单元测试技能

反洗钱（AML）预警证据组装 agent：FastAPI 后端 + Next.js 前端。本技能固化这个项目的测试栈、可复用的 mock 接缝，以及当前覆盖缺口清单。补测试时，先看「覆盖清单」确认缺口，再按「Mock 接缝」和「测试模板」落地，避免重复造已有测试。

## 测试栈与运行方式

后端（Python / pytest）：
- 配置在 `backend/pytest.ini`：`asyncio_mode=auto`、`pythonpath=.`
- 运行：`cd backend && .venv/bin/python -m pytest`（或激活 venv 后 `pytest`）
- DB 集成用例在无 Postgres 时自动 `pytest.skip`，纯单元用例始终执行
- `backend/tests/conftest.py` 注入测试环境变量（LLM 指向死端口 `http://127.0.0.1:9/v1`）

前端（TypeScript / node:test）：
- 运行：`cd frontend && npm test`（`tsx --test app/lib/*.test.ts "app/api/[...path]/route.test.ts"`）
- 类型检查：`cd frontend && npm run typecheck`
- 纯函数测试放 `frontend/app/lib/*.test.ts`；BFF 代理测试在 `app/api/[...path]/route.test.ts`
- 新增测试文件时确认它被 `package.json` 的 `test` 脚本 glob 覆盖

## Mock 接缝（可复用）

### 后端

**LLM 调用** —— 编排层通过 `app.agent.complete_chat` 调用模型。测试 monkeypatch 该符号，用脚本化 `complete` 函数按消息队列逐步返回 `Action`：

```python
def _action(content, name, args, call_id):
    return Action(content, name, args, call_id)

async def _run(conn, settings, alert_id, complete, monkeypatch):
    monkeypatch.setattr("app.agent.complete_chat", complete)
    events = []
    async for event in run_investigation(conn, settings, alert_id, _disconnected):
        events.append(event)
    return events
```

参考 `backend/tests/test_tools_and_contract.py` 的 `_script_close` / `_run` / `Settings`（`Settings` 是手写的假 settings，LLM URL 用死端口兜底）。

**httpx（`complete_chat_once` 错误分类）** —— 单测 `complete_chat_once` 的超时/HTTP 错误映射时，monkeypatch `httpx.AsyncClient` 为一个假的 async 上下文管理器，令 `client.post` 抛 `httpx.TimeoutException` / `httpx.HTTPError`，断言抛出 `LlmFailure("LLM_TIMEOUT")` / `LlmFailure("LLM_ERROR")`。

**数据库** —— 工具与编排函数只使用 `conn.fetchrow` / `conn.fetch` / `conn.fetchval` / `conn.execute`。纯单元测试可注入一个只实现这四个方法的 fake `conn`；集成测试则用真实 asyncpg 连接 + 不可用时 skip（沿用现有 `conn` fixture 模式）：

```python
@pytest.fixture
async def conn():
    try:
        connection = await asyncpg.connect(os.environ["DATABASE_URL"])
        await connection.fetchval("SELECT 1 FROM alerts WHERE alert_id = 'AL-004'")
    except Exception as exc:
        pytest.skip(f"数据库不可用: {exc}")
    ...
```

### 前端

**`readSse`** —— 构造 fake `ReadableStream`（`new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode("data: ...\\n\\n")); c.close(); } })`），包成 `Response` 传入。

**`route.ts::proxy`** —— mock 全局 `fetch`，断言目标 URL 拼接、hop-by-hop 头过滤与 SSE 响应头注入。

## 覆盖清单

当前已覆盖的可测逻辑。补测试前先查这里，避免重复；给新模块写测试后把它的关键函数补进下表。

### 后端（`backend/tests/`）

| 模块 | 覆盖点 | 所在文件 |
| --- | --- | --- |
| `tools.py` | `normalize_match_key`、`_parse_positive_int` 各分支 | `test_unit.py` |
| `tools.py` | 四个工具的 ok/missing/invalid/limits（DB） | `test_tools_and_contract.py` |
| `agent.py` | `parse_completion`、`validate_conclusion`、`build_claims`、`expand_reason`、`shorten_evidence_ids` | `test_unit.py` |
| `agent.py` | `short_evidence_ref`、`resolve_evidence_ref`、`_assistant_message`、`_tool_message`、`complete_chat` 重试、`complete_chat_once` 错误分类 | `test_agent_helpers.py` |
| `agent.py` | `run_investigation` 脚本化全流程、步数上限、无工具调用、非法结论 | `test_tools_and_contract.py` |
| `events.py` | `to_jsonable`、`canonical_json`、`dumps_event`、`format_sse`、`chain_hash`、`limit_llm_payload`、`format_amount` | `test_events.py`、`test_unit.py` |
| `pdf_report.py` | `render_investigation_pdf`（冒烟 + 决策轨迹含结论）、`_text`、`_field_value`（金额千分位）、`format_tool_params`、`_evidence_lines`（字段规范排序） | `test_unit.py`、`test_pdf_report.py` |
| `config.py` | `load_settings` 缺失变量、env 文件与默认值 | `test_unit.py` |
| `errors.py` | `ERROR_SPEC` 必需键完整 | `test_unit.py` |
| `main.py` | `_stamp`、`_iso`、`_load_payload` | `test_main_helpers.py` |
| `scripts/verify_export.py` | `verify` 哈希链篡改检测 | `test_unit.py` |

### 前端（`frontend/app/`）

| 模块 | 覆盖点 | 所在文件 |
| --- | --- | --- |
| `lib/view.ts` | `orderedEvents`、`buildTimeline`、`findEvidence`、`buildEvidenceBadges`、`formatToolParams`、`countCompletedSteps` | `lib/view.test.ts` |
| `lib/labels.ts` | `fieldLabel`、`fieldValue`（枚举映射、null/数组/对象） | `lib/labels.test.ts` |
| `lib/sse.ts` | `readSse`（分片缓冲、终止、abort） | `lib/sse.test.ts` |
| `api/[...path]/route.ts` | BFF 代理（URL 拼接、hop-by-hop 过滤、SSE 头注入） | `api/[...path]/route.test.ts` |

## 测试模板

### 后端纯单元（按模块加到 `backend/tests/test_<module>.py`）

```python
def test_parse_positive_int_branches():
    from app.tools import _parse_positive_int

    assert _parse_positive_int(None, "since_days", 90, None) == (90, None)
    assert _parse_positive_int(7, "limit", 5, 10) == (7, None)
    assert _parse_positive_int(True, "limit", 5, 10) == (None, "limit 必须是整数")
    assert _parse_positive_int(0, "since_days", 90, None) == (None, "since_days 必须是大于 0 的整数")
    assert _parse_positive_int(0, "limit", 5, 10) == (None, "limit 必须是 1 到 10 的整数，请改小后重试")
    assert _parse_positive_int(11, "limit", 5, 10) == (None, "limit 必须是 1 到 10 的整数，请改小后重试")
```

### 后端 DB 集成（加到 `backend/tests/`，用 `conn` fixture + skip）

```python
@pytest.mark.asyncio
async def test_...(conn):
    outcome = await query_transactions(conn, "inv_test", "s3", {"customer_id": "C-001"})
    assert outcome["status"] == "ok"
```

### 前端（加到 `frontend/app/lib/*.test.ts`）

```ts
import assert from "node:assert/strict";
import test from "node:test";
import { fieldLabel, fieldValue } from "./labels";

test("labels map known and unknown keys", () => {
  assert.equal(fieldLabel("risk_rating"), "风险评级");
  assert.equal(fieldLabel("nope"), "nope");
  assert.equal(fieldValue("risk_rating", "high"), "高");
});
```
