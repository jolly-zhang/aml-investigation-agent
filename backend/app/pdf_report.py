from __future__ import annotations

import json
from pathlib import Path

from fpdf import FPDF

from app.events import format_amount

FONT_CANDIDATES = (
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansSC-Regular.otf",
)

DECISION_LABEL = {"escalate": "建议升级", "close": "建议关闭"}

STATUS_LABEL = {
    "running": "进行中",
    "completed": "已完成",
    "failed": "失败",
    "incomplete": "未完成",
    "aborted": "已取消",
}

FIELD_LABEL = {
    "alert_id": "预警编号",
    "customer_id": "客户编号",
    "customer_name": "客户名称",
    "amount": "金额",
    "currency": "币种",
    "rule": "触发规则",
    "status": "状态",
    "name": "名称",
    "risk_rating": "风险评级",
    "last_review": "上次复审",
    "occupation": "职业",
    "country": "国家或地区",
    "txn_id": "交易编号",
    "txn_date": "交易日期",
    "txn_type": "交易类型",
    "counterparty": "交易对手",
    "query_name": "查询名称",
    "matched_name": "命中名称",
    "list_source": "名单来源",
    "entry_id": "名单条目",
    "matched_count": "命中条数",
    "query_names": "查询名称",
}

RISK_LABEL = {"low": "低", "medium": "中", "high": "高"}
TXN_LABEL = {
    "wire_out": "电汇转出",
    "wire_in": "电汇转入",
    "cash_deposit": "现金存入",
    "crypto_out": "加密资产转出",
    "crypto_in": "加密资产转入",
    "internal_transfer": "内部转账",
}
EVENT_LABEL = {
    "investigation_start": "调查开始",
    "step_start": "步骤开始",
    "tool_result": "工具结果",
    "conclusion": "结论",
    "error": "错误",
}


class MissingFont(Exception):
    pass


def find_cjk_font() -> Path:
    for candidate in FONT_CANDIDATES:
        path = Path(candidate)
        if path.is_file():
            return path
    raise MissingFont("未找到可嵌入的中文字体")


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "、".join(_text(item) for item in value)
    if isinstance(value, dict):
        return "；".join(f"{FIELD_LABEL.get(key, key)} {_text(item)}" for key, item in value.items())
    return str(value)


def _field_value(key: str, value) -> str:
    if key == "amount" and isinstance(value, (int, float)) and not isinstance(value, bool):
        return format_amount(value)
    text = _text(value)
    if key == "risk_rating":
        return RISK_LABEL.get(text, text)
    if key == "txn_type":
        return TXN_LABEL.get(text, text)
    return text


def format_tool_params(tool_input) -> str:
    value = tool_input
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                value = json.loads(stripped)
            except json.JSONDecodeError:
                return value
        else:
            return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if value is None:
        return "{}"
    return _text(value)


class InvestigationPDF(FPDF):
    def footer(self):
        self.set_y(-14)
        self.set_font("cjk", size=8)
        self.set_text_color(110, 120, 130)
        self.cell(0, 8, f"虚构演示数据    第 {self.page_no()} 页", align="C")


def _write(pdf: InvestigationPDF, text: str, height: float) -> None:
    pdf.multi_cell(0, height, text, new_x="LMARGIN", new_y="NEXT")


def _heading(pdf: InvestigationPDF, title: str) -> None:
    pdf.ln(3)
    pdf.set_font("cjk", size=13)
    pdf.set_text_color(23, 32, 51)
    _write(pdf, title, 8)
    y = pdf.get_y()
    pdf.set_draw_color(210, 216, 224)
    pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
    pdf.ln(2)
    pdf.set_text_color(36, 44, 56)
    pdf.set_font("cjk", size=10)


def _para(pdf: InvestigationPDF, text: str) -> None:
    _write(pdf, text or "—", 6)
    pdf.ln(1)


def _ordered_fields(fields: dict) -> list[tuple]:
    order = {key: index for index, key in enumerate(FIELD_LABEL)}
    return sorted(fields.items(), key=lambda item: order.get(item[0], len(order)))


def _evidence_lines(evidence: dict) -> list[str]:
    lines = []
    items = (evidence or {}).get("items") or []
    kind = (evidence or {}).get("type")
    for index, item in enumerate(items, start=1):
        fields = item.get("fields") or {}
        evidence_id = item.get("evidence_id") or ""
        if kind == "transactions":
            line = "  ".join(
                [
                    f"交易 {index}",
                    _field_value("txn_date", fields.get("txn_date")),
                    f"{_field_value('amount', fields.get('amount'))} {_field_value('currency', fields.get('currency'))}".strip(),
                    _field_value("counterparty", fields.get("counterparty")),
                    _field_value("txn_type", fields.get("txn_type")),
                ]
            )
        else:
            pairs = [f"{FIELD_LABEL.get(key, key)}：{_field_value(key, value)}" for key, value in _ordered_fields(fields)]
            line = "；".join(pairs)
        lines.append(f"{line}    [{evidence_id}]")
    return lines


def render_investigation_pdf(document: dict, font_path: Path | None = None) -> bytes:
    font = font_path or find_cjk_font()
    pdf = InvestigationPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_font("cjk", fname=str(font))
    pdf.add_page()
    pdf.set_title("AML 预警调查记录")

    pdf.set_font("cjk", size=18)
    pdf.set_text_color(23, 32, 51)
    _write(pdf, "AML 预警调查记录", 10)
    pdf.set_font("cjk", size=9)
    pdf.set_text_color(110, 120, 130)
    _write(pdf, "虚构演示数据", 6)
    pdf.ln(2)

    decision = DECISION_LABEL.get(document.get("decision") or "", document.get("decision") or "未形成结论")
    status = STATUS_LABEL.get(document.get("status") or "", document.get("status") or "")
    _heading(pdf, "调查概要")
    _para(
        pdf,
        "\n".join(
            [
                f"调查编号：{document.get('investigation_id') or ''}",
                f"预警编号：{document.get('alert_id') or ''}",
                f"状态：{status}",
                f"开始：{document.get('started_at') or ''}",
                f"结束：{document.get('finished_at') or ''}",
                f"结论：{decision}",
                f"使用步数：{document.get('steps_used') if document.get('steps_used') is not None else ''}",
            ]
        ),
    )
    _heading(pdf, "结论理由")
    _para(pdf, document.get("reason") or "尚未提交结论")

    claims = document.get("claims") or []
    if claims:
        _heading(pdf, "主张与证据")
        for claim in claims:
            refs = "、".join(claim.get("evidence_refs") or [])
            _para(pdf, f"{claim.get('claim_id', '')}  {claim.get('text') or ''}\n证据：{refs or '无'}")

    _heading(pdf, "决策轨迹")
    for event in document.get("events") or []:
        payload = event.get("payload") or {}
        kind = payload.get("type") or event.get("event_type")
        if kind == "investigation_start":
            _para(pdf, f"调查开始    预警 {payload.get('alert_id') or document.get('alert_id')}")
            continue
        if kind == "step_start":
            tool = payload.get("tool") or ""
            reasoning = payload.get("reasoning") or "未提供逐步理由"
            if tool == "submit_final_conclusion":
                _para(pdf, f"Agent 思考    {reasoning}")
                continue
            _para(
                pdf,
                "\n".join(
                    [
                        f"Agent 思考    {reasoning}",
                        f"工具调用：{tool}",
                        f"参数：{format_tool_params(payload.get('tool_input'))}",
                    ]
                ),
            )
            continue
        if kind == "tool_result":
            lines = [f"返回结果    {payload.get('summary') or ''}"]
            lines.extend(_evidence_lines(payload.get("evidence") or {}))
            _para(pdf, "\n".join(lines))
            continue
        if kind == "conclusion":
            decision = DECISION_LABEL.get(payload.get("decision") or "", payload.get("decision") or "未形成结论")
            _para(pdf, f"结论    {decision}\n{payload.get('reason') or ''}")
            continue
        if kind == "error":
            _para(pdf, f"调查中断    {payload.get('code') or ''}  {payload.get('message') or ''}")

    _heading(pdf, "审计哈希")
    _para(pdf, "每一行是序号、事件类型和 event_hash。改动任意已记录事件都会使后续哈希对不上。")
    for event in document.get("events") or []:
        payload = event.get("payload") or {}
        kind = EVENT_LABEL.get(payload.get("type") or event.get("event_type"), event.get("event_type") or "")
        _para(pdf, f"{event.get('seq')}    {kind}\n{event.get('event_hash') or ''}")

    output = pdf.output()
    return bytes(output)
