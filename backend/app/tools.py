from __future__ import annotations

from datetime import date
from typing import Any

from app.events import format_amount, to_jsonable


def normalize_match_key(value: str) -> str:
    return "".join(ch for ch in value.lower() if ch.isalnum())


def _risk_label(value: str) -> str:
    return {"low": "低", "medium": "中", "high": "高"}.get(value, value)


def _invalid(evidence_type: str, message: str) -> dict:
    return {
        "status": "invalid_argument",
        "summary": message,
        "message": message,
        "llm_payload": {"evidence_ids": [], "message": message},
        "evidence": {"type": evidence_type, "items": []},
        "truncated": False,
    }


def _error(evidence_type: str, error_code: str, message: str) -> dict:
    return {
        "status": "error",
        "error_code": error_code,
        "summary": message,
        "message": message,
        "llm_payload": {"evidence_ids": [], "message": message, "error_code": error_code},
        "evidence": {"type": evidence_type, "items": []},
        "truncated": False,
    }


def _evidence_id(investigation_id: str, step_id: str, index: int) -> str:
    return f"{investigation_id}:{step_id}:{index}"


def _require_text(args: dict, field: str) -> str | None:
    value = args.get(field) if isinstance(args, dict) else None
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


async def get_alert_detail(conn, investigation_id: str, step_id: str, args: dict) -> dict:
    evidence_type = "alert_detail"
    alert_id = _require_text(args, "alert_id")
    if alert_id is None:
        return _invalid(evidence_type, "alert_id 必须是非空字符串")
    try:
        row = await conn.fetchrow(
            """
            SELECT alert_id, customer_id, customer_name, amount, currency, rule
            FROM alerts
            WHERE alert_id = $1
            """,
            alert_id,
        )
    except Exception:
        return _error(evidence_type, "DB_READ_FAILED", "读取预警失败，请稍后重试")
    evidence_id = _evidence_id(investigation_id, step_id, 1)
    if row is None:
        fields = {"alert_id": alert_id}
        return {
            "status": "not_found",
            "summary": f"未找到预警 {alert_id}",
            "llm_payload": {"evidence_ids": [evidence_id], "alert_id": alert_id},
            "evidence": {
                "type": evidence_type,
                "items": [{"evidence_id": evidence_id, "type": evidence_type, "fields": fields}],
            },
            "truncated": False,
        }
    fields = to_jsonable(dict(row))
    assert "expected_decision" not in fields
    return {
        "status": "ok",
        "summary": f"预警 {fields['alert_id']}，客户 {fields['customer_name']}，金额 {format_amount(fields['amount'])} {fields['currency']}，规则 {fields['rule']}",
        "llm_payload": {"evidence_ids": [evidence_id], **fields},
        "evidence": {
            "type": evidence_type,
            "items": [{"evidence_id": evidence_id, "type": evidence_type, "fields": fields}],
        },
        "truncated": False,
    }


async def query_kyc(conn, investigation_id: str, step_id: str, args: dict) -> dict:
    evidence_type = "kyc_profile"
    customer_id = _require_text(args, "customer_id")
    if customer_id is None:
        return _invalid(evidence_type, "customer_id 必须是非空字符串")
    try:
        row = await conn.fetchrow(
            """
            SELECT customer_id, name, risk_rating, last_review, occupation, country
            FROM kyc_profiles
            WHERE customer_id = $1
            """,
            customer_id,
        )
    except Exception:
        return _error(evidence_type, "DB_READ_FAILED", "读取 KYC 失败，请稍后重试")
    evidence_id = _evidence_id(investigation_id, step_id, 1)
    if row is None:
        return {
            "status": "not_found",
            "summary": f"未找到客户 {customer_id} 的 KYC 档案",
            "llm_payload": {"evidence_ids": [evidence_id], "customer_id": customer_id},
            "evidence": {
                "type": evidence_type,
                "items": [{"evidence_id": evidence_id, "type": evidence_type, "fields": {"customer_id": customer_id}}],
            },
            "truncated": False,
        }
    fields = to_jsonable(dict(row))
    if isinstance(fields.get("last_review"), date):
        fields["last_review"] = fields["last_review"].isoformat()
    return {
        "status": "ok",
        "summary": f"客户风险评级：{_risk_label(fields['risk_rating'])}，上次复审 {fields['last_review']}，国籍 {fields['country']}",
        "llm_payload": {"evidence_ids": [evidence_id], **fields},
        "evidence": {
            "type": evidence_type,
            "items": [{"evidence_id": evidence_id, "type": evidence_type, "fields": fields}],
        },
        "truncated": False,
    }


def _parse_positive_int(value: Any, field: str, default: int, maximum: int | None) -> tuple[int | None, str | None]:
    if value is None:
        return default, None
    if isinstance(value, bool) or not isinstance(value, int):
        return None, f"{field} 必须是整数"
    if value < 1 or (maximum is not None and value > maximum):
        if maximum is None:
            return None, f"{field} 必须是大于 0 的整数"
        return None, f"{field} 必须是 1 到 {maximum} 的整数，请改小后重试"
    return value, None


async def query_transactions(conn, investigation_id: str, step_id: str, args: dict) -> dict:
    evidence_type = "transactions"
    if not isinstance(args, dict):
        return _invalid(evidence_type, "参数必须是对象")
    customer_id = _require_text(args, "customer_id")
    if customer_id is None:
        return _invalid(evidence_type, "customer_id 必须是非空字符串")
    since_days, since_error = _parse_positive_int(args.get("since_days"), "since_days", 90, None)
    if since_error:
        return _invalid(evidence_type, since_error)
    limit, limit_error = _parse_positive_int(args.get("limit"), "limit", 5, 10)
    if limit_error:
        return _invalid(evidence_type, limit_error)
    try:
        rows = await conn.fetch(
            """
            SELECT txn_id, txn_date, amount, currency, txn_type, counterparty
            FROM transactions
            WHERE customer_id = $1
              AND txn_date >= CURRENT_DATE - $2::int
            ORDER BY txn_date DESC, txn_id DESC
            """,
            customer_id,
            since_days,
        )
        bounds = await conn.fetchrow(
            """
            SELECT (CURRENT_DATE - $1::int)::text AS from_date, CURRENT_DATE::text AS to_date
            """,
            since_days,
        )
    except Exception:
        return _error(evidence_type, "DB_READ_FAILED", "查询流水失败，请缩小 since_days 或稍后重试")
    total_count = len(rows)
    chosen = list(rows[:limit])
    items = []
    for index, row in enumerate(chosen, start=1):
        fields = to_jsonable(dict(row))
        evidence_id = _evidence_id(investigation_id, step_id, index)
        items.append({"evidence_id": evidence_id, "type": "transaction", "fields": fields})
    by_amount = sorted(items, key=lambda item: item["fields"]["amount"], reverse=True)
    top = []
    for item in by_amount:
        entry = {"evidence_id": item["evidence_id"]}
        entry.update(item["fields"])
        top.append(entry)
    total_amount = sum(to_jsonable(row["amount"]) for row in rows)
    evidence_ids = [item["evidence_id"] for item in items]
    truncated = total_count > len(items)
    payload = {
        "evidence_ids": evidence_ids,
        "total_count": total_count,
        "total_amount_usd": total_amount,
        "date_range": {"from": bounds["from_date"], "to": bounds["to_date"]},
        "top_by_amount": top,
        "hint": "可用 since_days 与 limit 再查",
    }
    summary = f"近 {since_days} 天共 {total_count} 笔，合计 USD {total_amount:,}；本次返回 {len(items)} 笔"
    return {
        "status": "ok",
        "summary": summary,
        "llm_payload": payload,
        "evidence": {"type": evidence_type, "items": items},
        "truncated": truncated,
        "total_count": total_count,
    }


async def check_sanctions(conn, investigation_id: str, step_id: str, args: dict) -> dict:
    evidence_type = "sanctions"
    if not isinstance(args, dict):
        return _invalid(evidence_type, "参数必须是对象")
    names = args.get("names")
    if not isinstance(names, list) or len(names) == 0:
        return _invalid(evidence_type, "names 必须是 1 到 30 个非空字符串，请至少传入一个名字")
    if len(names) > 30:
        return _invalid(evidence_type, "names 最多 30 项，请去重后重试")
    if not all(isinstance(name, str) and name.strip() for name in names):
        return _invalid(evidence_type, "names 的每一项都必须是非空字符串")
    ordered: list[tuple[str, str]] = []
    seen = set()
    for raw in names:
        key = normalize_match_key(raw)
        if not key or key in seen:
            continue
        seen.add(key)
        ordered.append((raw.strip(), key))
    if not ordered:
        return _invalid(evidence_type, "names 去空格和标点后没有可匹配的字符，请传入有效名称")
    try:
        rows = await conn.fetch(
            """
            SELECT entry_id, name, match_key, list_source
            FROM sanctions_list
            WHERE match_key = ANY($1::text[])
            """,
            [key for _, key in ordered],
        )
    except Exception:
        return _error(evidence_type, "DB_READ_FAILED", "名单筛查失败，请稍后重试")
    by_key: dict[str, list] = {}
    for row in rows:
        by_key.setdefault(row["match_key"], []).append(row)
    matches = []
    items = []
    index = 1
    for raw, key in ordered:
        for row in by_key.get(key, []):
            evidence_id = _evidence_id(investigation_id, step_id, index)
            index += 1
            match = {
                "evidence_id": evidence_id,
                "query_name": raw,
                "matched_name": row["name"],
                "list_source": row["list_source"],
            }
            matches.append(match)
            items.append(
                {
                    "evidence_id": evidence_id,
                    "type": "sanction",
                    "fields": {
                        "query_name": raw,
                        "matched_name": row["name"],
                        "list_source": row["list_source"],
                        "entry_id": row["entry_id"],
                    },
                }
            )
    if not items:
        evidence_id = _evidence_id(investigation_id, step_id, 1)
        items.append(
            {
                "evidence_id": evidence_id,
                "type": "sanction",
                "fields": {"matched_count": 0, "query_names": [raw for raw, _ in ordered]},
            }
        )
        evidence_ids = [evidence_id]
        summary = "制裁名单未命中"
    else:
        evidence_ids = [item["evidence_id"] for item in items]
        summary = f"制裁名单命中 {len(matches)} 条"
    return {
        "status": "ok",
        "summary": summary,
        "llm_payload": {
            "evidence_ids": evidence_ids,
            "matched_count": len(matches),
            "matches": matches,
        },
        "evidence": {"type": evidence_type, "items": items},
        "truncated": False,
    }


EXECUTORS = {
    "get_alert_detail": get_alert_detail,
    "query_kyc": query_kyc,
    "query_transactions": query_transactions,
    "check_sanctions": check_sanctions,
}
