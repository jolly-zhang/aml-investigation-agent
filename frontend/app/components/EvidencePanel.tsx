"use client";

import { useEffect } from "react";
import { fieldLabel, fieldValue } from "../lib/labels";
import { evidenceKind } from "../lib/view";
import type { Evidence, EvidenceItem } from "../lib/types";

const TX_COLUMNS = ["txn_date", "amount", "counterparty", "txn_type"] as const;
const TX_HEADERS: Record<(typeof TX_COLUMNS)[number], string> = {
  txn_date: "日期",
  amount: "金额",
  counterparty: "对手方",
  txn_type: "类型",
};

function hitSanction(item: EvidenceItem): boolean {
  return Boolean(item.fields.matched_name) || Number(item.fields.matched_count) > 0;
}

function FieldCard({ item, active }: { item: EvidenceItem; active: boolean }) {
  const hot = hitSanction(item);
  return (
    <article
      id={`evidence-${item.evidence_id}`}
      title={item.evidence_id}
      className={[
        "rounded-xl bg-white p-3 shadow-sm",
        active ? "ring-2 ring-blue-500" : "",
        hot ? "border-l-4 border-red-500" : "border border-slate-200",
      ].join(" ")}
    >
      <div className="mb-2 text-xs font-medium text-slate-400">{evidenceKind(item.type)}</div>
      <dl className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-y-1.5 text-sm">
        {Object.entries(item.fields).map(([key, value]) => {
          const text = fieldValue(key, value);
          const danger = key === "risk_rating" && (text === "高" || value === "high");
          return (
            <div key={key} className="contents">
              <dt className="text-slate-500">{fieldLabel(key)}</dt>
              <dd className={danger || (key === "matched_name" && text) ? "text-red-700" : "text-slate-900"}>{text}</dd>
            </div>
          );
        })}
      </dl>
    </article>
  );
}

export function EvidencePanel({
  evidence,
  activeEvidenceId,
  totalCount,
}: {
  evidence: Evidence | null;
  activeEvidenceId: string | null;
  truncated: boolean;
  totalCount?: number;
}) {
  useEffect(() => {
    if (!activeEvidenceId) {
      return;
    }
    document.getElementById(`evidence-${activeEvidenceId}`)?.scrollIntoView({ block: "nearest" });
  }, [activeEvidenceId, evidence]);

  if (!evidence) {
    return (
      <aside className="flex min-h-0 flex-col overflow-auto border-l border-slate-200 bg-slate-50">
        <h2 className="px-4 pb-2 pt-4 text-xs font-semibold tracking-wide text-slate-500">证据</h2>
        <p className="px-4 text-sm text-slate-500">选择时间线上的证据标签以查看原文</p>
      </aside>
    );
  }

  const transactions = evidence.type === "transactions";
  return (
    <aside className="flex min-h-0 flex-col overflow-auto border-l border-slate-200 bg-slate-50">
      <h2 className="px-4 pb-2 pt-4 text-xs font-semibold tracking-wide text-slate-500">
        {evidenceKind(evidence.type)}
      </h2>
      {totalCount !== undefined && evidence.items.length < totalCount ? (
        <p className="px-4 pb-2 text-xs text-slate-500">
          已显示 {evidence.items.length} 条，窗口内共 {totalCount} 条
        </p>
      ) : null}
      {transactions ? (
        <div className="mx-3 mb-4 overflow-hidden rounded-xl bg-white shadow-sm">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-slate-50 text-slate-500">
              <tr>
                <th className="px-2 py-2 font-medium">证据</th>
                {TX_COLUMNS.map((key) => (
                  <th key={key} className="px-2 py-2 font-medium">
                    {TX_HEADERS[key]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {evidence.items.map((item, index) => (
                <tr
                  key={item.evidence_id}
                  id={`evidence-${item.evidence_id}`}
                  title={item.evidence_id}
                  className={item.evidence_id === activeEvidenceId ? "bg-blue-50" : "border-t border-slate-100"}
                >
                  <td className="px-2 py-2 text-blue-700">交易 {index + 1}</td>
                  {TX_COLUMNS.map((key) => (
                    <td key={key} className="px-2 py-2 text-slate-800">
                      {key === "amount"
                        ? `${fieldValue(key, item.fields[key])} ${fieldValue("currency", item.fields.currency)}`
                        : fieldValue(key, item.fields[key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="flex flex-col gap-2 px-3 pb-4">
          {evidence.items.map((item) => (
            <FieldCard key={item.evidence_id} item={item} active={item.evidence_id === activeEvidenceId} />
          ))}
        </div>
      )}
    </aside>
  );
}
