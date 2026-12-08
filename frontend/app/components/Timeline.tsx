"use client";

import { motion } from "framer-motion";
import { useEffect, useMemo, useRef } from "react";
import type { ReactNode } from "react";
import { buildEvidenceBadges, formatToolParams } from "../lib/view";
import type { TimelineEntry } from "../lib/types";

const DECISION_LABEL = { escalate: "建议升级", close: "建议关闭" };

function EvidenceBadge({
  id,
  label,
  missing,
  onClick,
}: {
  id: string;
  label: string;
  missing: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      title={id}
      onClick={onClick}
      className={
        missing
          ? "inline-flex rounded-full bg-red-50 px-2 py-0.5 text-xs text-red-700"
          : "inline-flex rounded-full bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-700 hover:bg-blue-100"
      }
    >
      {missing ? "未找到证据" : label}
    </button>
  );
}

function EvidenceText({
  text,
  badges,
  missingRefs,
  onSelect,
}: {
  text: string;
  badges: Map<string, string>;
  missingRefs: string[];
  onSelect: (id: string) => void;
}) {
  const ids = [...badges.keys()].sort((left, right) => right.length - left.length);
  if (ids.length === 0 || !ids.some((id) => text.includes(id))) {
    return <p className="text-sm leading-6 text-slate-700">{text}</p>;
  }
  const pattern = new RegExp(ids.map((id) => id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "g");
  const parts = text.split(pattern);
  const found = text.match(pattern) ?? [];
  return (
    <p className="text-sm leading-6 text-slate-700">
      {parts.map((part, index) => {
        const id = found[index - 1];
        return (
          <span key={`${index}-${part.slice(0, 12)}`}>
            {index > 0 && id ? (
              <EvidenceBadge
                id={id}
                label={badges.get(id) ?? "证据"}
                missing={missingRefs.includes(id)}
                onClick={() => onSelect(id)}
              />
            ) : null}
            {part}
          </span>
        );
      })}
    </p>
  );
}

function Node({
  icon,
  kicker,
  tone,
  selected,
  children,
}: {
  icon: string;
  kicker: string;
  tone: "slate" | "blue" | "emerald" | "red";
  selected?: boolean;
  children: ReactNode;
}) {
  const toneClass = {
    slate: "bg-slate-50 text-slate-500",
    blue: "bg-blue-50 text-blue-700",
    emerald: "bg-emerald-50 text-emerald-700",
    red: "bg-red-50 text-red-700",
  }[tone];
  return (
    <motion.li
      className="relative pb-4 pl-8"
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.28 }}
    >
      <span className="absolute -left-[15px] top-0 flex h-7 w-7 items-center justify-center rounded-full border border-slate-200 bg-white text-sm shadow-sm">
        {icon}
      </span>
      <div className={`rounded-xl bg-white p-3 shadow-sm ${selected ? "ring-2 ring-blue-500" : ""}`}>
        <div className={`mb-1 inline-flex rounded-full px-2 py-0.5 text-[11px] font-semibold ${toneClass}`}>{kicker}</div>
        {children}
      </div>
    </motion.li>
  );
}

export function Timeline({
  entries,
  selectedStepId,
  missingRefs,
  onSelectStep,
  onSelectEvidence,
  onRetry,
  placeholder,
}: {
  entries: TimelineEntry[];
  selectedStepId: string | null;
  missingRefs: string[];
  onSelectStep: (stepId: string) => void;
  onSelectEvidence: (evidenceId: string) => void;
  onRetry: () => void;
  placeholder?: string | null;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const badges = useMemo(() => buildEvidenceBadges(entries), [entries]);
  const nodeCount = entries.reduce((count, entry) => {
    if (entry.kind === "step") {
      return count + (entry.done ? 3 : 2);
    }
    return count + 1;
  }, 0);

  useEffect(() => {
    const node = scroller.current;
    if (stick.current && node) {
      node.scrollTop = node.scrollHeight;
    }
  }, [nodeCount]);

  useEffect(() => {
    if (!selectedStepId) {
      return;
    }
    document.getElementById(`step-${selectedStepId}`)?.scrollIntoView({ block: "nearest" });
  }, [selectedStepId]);

  return (
    <section
      className="min-h-0 overflow-auto bg-slate-50"
      ref={scroller}
      onScroll={() => {
        const node = scroller.current;
        if (!node) {
          return;
        }
        stick.current = node.scrollHeight - node.scrollTop - node.clientHeight < 48;
      }}
    >
      <h2 className="px-5 pb-2 pt-4 text-xs font-semibold tracking-wide text-slate-500">决策轨迹</h2>
      {entries.length === 0 && placeholder ? (
        <div className="mx-5 rounded-xl border border-dashed border-slate-300 bg-white p-4 text-sm leading-6 text-slate-600 shadow-sm">
          {placeholder}
        </div>
      ) : null}
      {entries.length === 0 ? null : (
      <ol className="relative mx-5 mb-6 ml-8 list-none border-l-2 border-slate-200 p-0">
        {entries.map((entry) => {
          if (entry.kind === "head") {
            return (
              <Node key={`head-${entry.seq}`} icon="▶️" kicker="调查开始" tone="slate">
                <p className="text-sm text-slate-700">预警 {entry.alertId}</p>
                <p className="mt-1 text-xs text-slate-400">{entry.startedAt}</p>
              </Node>
            );
          }
          if (entry.kind === "thought") {
            return (
              <Node key={`thought-${entry.seq}`} icon="🤖" kicker="Agent 思考" tone="slate">
                <p className="text-sm leading-6 text-slate-800">{entry.reasoning}</p>
              </Node>
            );
          }
          if (entry.kind === "step") {
            const selected = entry.stepId === selectedStepId;
            return (
              <li key={entry.stepId} className="list-none">
                <ol className="list-none p-0">
                  <Node key={`${entry.stepId}-think`} icon="🤖" kicker="Agent 思考" tone="slate">
                    <p className="text-sm leading-6 text-slate-800">{entry.reasoning}</p>
                  </Node>
                  <Node key={`${entry.stepId}-call`} icon="🔧" kicker="工具调用" tone="blue" selected={selected && !entry.done}>
                    <code className="block whitespace-pre-wrap font-mono text-[13px] leading-5 text-slate-800">
                      {`${entry.tool}\n参数：${formatToolParams(entry.toolInput)}`}
                    </code>
                    {!entry.done ? <p className="mt-2 text-xs text-blue-600">等待工具返回…</p> : null}
                  </Node>
                  {entry.done ? (
                    <Node key={`${entry.stepId}-result`} icon="⬇️" kicker="返回结果" tone="emerald" selected={selected}>
                      <div id={`step-${entry.stepId}`}>
                        <p className="text-sm leading-6 text-slate-800">{entry.summary}</p>
                        {entry.evidence ? (
                          <button
                            type="button"
                            className="mt-2 rounded-full bg-slate-900 px-3 py-1 text-xs text-white"
                            onClick={() => onSelectStep(entry.stepId)}
                          >
                            在右侧打开
                          </button>
                        ) : null}
                      </div>
                    </Node>
                  ) : null}
                </ol>
              </li>
            );
          }
          if (entry.kind === "conclusion") {
            const escalate = entry.decision === "escalate";
            return (
              <Node key={`conclusion-${entry.seq}`} icon={escalate ? "⚠️" : "✅"} kicker="结论" tone={escalate ? "red" : "emerald"}>
                <p className={`text-sm font-semibold ${escalate ? "text-red-700" : "text-emerald-700"}`}>
                  {DECISION_LABEL[entry.decision]} · {entry.stepsUsed} 步
                </p>
                <div className="mt-2">
                  <EvidenceText text={entry.reason} badges={badges} missingRefs={missingRefs} onSelect={onSelectEvidence} />
                </div>
                <div className="mt-3 flex flex-col gap-2">
                  {entry.claims.map((claim) => (
                    <div key={claim.claim_id} className="rounded-lg bg-slate-50 p-2">
                      <EvidenceText text={claim.text} badges={badges} missingRefs={missingRefs} onSelect={onSelectEvidence} />
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {claim.evidence_refs.map((evidenceId) => (
                          <EvidenceBadge
                            key={evidenceId}
                            id={evidenceId}
                            label={badges.get(evidenceId) ?? "证据"}
                            missing={missingRefs.includes(evidenceId)}
                            onClick={() => onSelectEvidence(evidenceId)}
                          />
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </Node>
            );
          }
          return (
            <Node key={`error-${entry.seq}`} icon="⚠️" kicker="调查中断" tone="red">
              <p className="text-sm font-medium text-red-700">{entry.code}</p>
              <p className="mt-1 text-sm text-slate-700">{entry.message}</p>
              {entry.recoverable ? (
                <button type="button" className="mt-2 rounded-full bg-red-600 px-3 py-1 text-xs text-white" onClick={onRetry}>
                  重试
                </button>
              ) : null}
            </Node>
          );
        })}
      </ol>
      )}
    </section>
  );
}
