"use client";

import { useEffect, useRef, useState } from "react";
import { AlertQueue } from "./components/AlertQueue";
import { EvidencePanel } from "./components/EvidencePanel";
import { Timeline } from "./components/Timeline";
import { readSse } from "./lib/sse";
import type { Alert, SseEvent } from "./lib/types";
import { buildTimeline, findEvidence } from "./lib/view";

type StoredRun = {
  events: SseEvent[];
  investigationId: string | null;
  decision?: "escalate" | "close";
};

const RUNS_KEY = "aml-agent-runs";

function loadRuns(): Record<string, StoredRun> {
  if (typeof window === "undefined") {
    return {};
  }
  try {
    const raw = window.sessionStorage.getItem(RUNS_KEY);
    if (!raw) {
      return {};
    }
    const parsed = JSON.parse(raw) as Record<string, StoredRun>;
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function decisionsFrom(runs: Record<string, StoredRun>): Record<string, "escalate" | "close"> {
  const decisions: Record<string, "escalate" | "close"> = {};
  for (const [alertId, run] of Object.entries(runs)) {
    if (run.decision) {
      decisions[alertId] = run.decision;
    }
  }
  return decisions;
}

export default function Page() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [runs, setRuns] = useState<Record<string, StoredRun>>({});
  const [runsReady, setRunsReady] = useState(false);
  const [selectedStepId, setSelectedStepId] = useState<string | null>(null);
  const [activeEvidenceId, setActiveEvidenceId] = useState<string | null>(null);
  const [missingRefs, setMissingRefs] = useState<string[]>([]);
  const [decisions, setDecisions] = useState<Record<string, "escalate" | "close">>({});
  const [banner, setBanner] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const runRef = useRef(0);

  useEffect(() => {
    const loaded = loadRuns();
    setRuns(loaded);
    setDecisions(decisionsFrom(loaded));
    setRunsReady(true);
  }, []);

  useEffect(() => {
    if (!runsReady) {
      return;
    }
    try {
      window.sessionStorage.setItem(RUNS_KEY, JSON.stringify(runs));
    } catch {
      // 轨迹只留在内存里，刷新后已完成预警会显示占位说明。
    }
  }, [runs, runsReady]);

  useEffect(() => {
    fetch("/api/alerts")
      .then(async (response) => {
        if (!response.ok) {
          throw new Error("预警列表加载失败");
        }
        setAlerts(await response.json());
      })
      .catch(() => setLoadError("预警列表加载失败"));
  }, []);

  function patchStatus(alertId: string, status: string) {
    setAlerts((current) =>
      current.map((alert) => (alert.alert_id === alertId ? { ...alert, status } : alert)),
    );
  }

  async function start(alertId: string, resumed: boolean) {
    const previous = abortRef.current;
    const hadStream = Boolean(previous && !previous.signal.aborted);
    previous?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const run = ++runRef.current;
    setSelectedId(alertId);
    setRuns((current) => ({ ...current, [alertId]: { events: [], investigationId: null } }));
    setSelectedStepId(null);
    setActiveEvidenceId(null);
    setMissingRefs([]);
    setBanner(null);
    setBusyId(alertId);
    setDecisions((current) => {
      const next = { ...current };
      delete next[alertId];
      return next;
    });
    patchStatus(alertId, "调查中");
    try {
      const response = await fetch("/api/investigate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ alert_id: alertId }),
        signal: controller.signal,
      });
      if (response.status === 409 && hadStream && !resumed) {
        await new Promise((resolve) => setTimeout(resolve, 400));
        if (runRef.current === run) {
          await start(alertId, true);
        }
        return;
      }
      if (response.status === 409) {
        setBanner("已有调查进行中，请先取消或等待完成");
        return;
      }
      if (!response.ok) {
        setBanner(response.status === 404 ? "预警不存在" : "调查请求失败");
        return;
      }
      const terminal = await readSse(
        response,
        (event) => {
          if (event.type === "heartbeat") {
            return;
          }
          setRuns((current) => {
            const previous = current[alertId] ?? { events: [], investigationId: null };
            const investigationId =
              event.type === "investigation_start" || event.type === "conclusion" || event.type === "error"
                ? event.investigation_id
                : previous.investigationId;
            return {
              ...current,
              [alertId]: {
                events: [...previous.events, event],
                investigationId,
                decision: event.type === "conclusion" ? event.decision : previous.decision,
              },
            };
          });
          if (event.type === "conclusion") {
            setDecisions((current) => ({ ...current, [alertId]: event.decision }));
            patchStatus(alertId, "已完成");
          }
          if (event.type === "error") {
            patchStatus(alertId, event.code === "MAX_STEPS_EXCEEDED" ? "未完成" : "失败");
          }
        },
        controller.signal,
      );
      if (!terminal && !controller.signal.aborted && runRef.current === run) {
        setBanner("连接中断");
      }
    } catch (error) {
      if (!controller.signal.aborted && runRef.current === run) {
        setBanner("连接中断");
      }
    } finally {
      if (runRef.current === run) {
        setBusyId(null);
      }
    }
  }

  function openAlert(alertId: string) {
    const alert = alerts.find((item) => item.alert_id === alertId);
    if (alert?.status === "已完成" && alertId !== busyId) {
      setSelectedId(alertId);
      setSelectedStepId(null);
      setActiveEvidenceId(null);
      setMissingRefs([]);
      setBanner(null);
      return;
    }
    void start(alertId, false);
  }

  function selectEvidence(evidenceId: string) {
    const found = findEvidence(events, evidenceId);
    if (!found) {
      setMissingRefs((current) => (current.includes(evidenceId) ? current : [...current, evidenceId]));
      return;
    }
    setSelectedStepId(found.stepId);
    setActiveEvidenceId(evidenceId);
  }

  const selectedRun = selectedId ? runs[selectedId] : undefined;
  const events = selectedRun?.events ?? [];
  const investigationId = selectedRun?.investigationId ?? null;
  const selectedAlert = alerts.find((alert) => alert.alert_id === selectedId);
  const historyView = Boolean(selectedAlert && selectedAlert.status === "已完成" && busyId !== selectedId);
  const timeline = buildTimeline(events);
  const selectedStep = timeline.find((entry) => entry.kind === "step" && entry.stepId === selectedStepId);
  const evidence = selectedStep && selectedStep.kind === "step" ? selectedStep.evidence ?? null : null;

  async function download() {
    if (!investigationId) {
      return;
    }
    const response = await fetch(`/api/investigations/${investigationId}/export?format=pdf`);
    if (!response.ok) {
      setBanner("导出失败");
      return;
    }
    const blob = await response.blob();
    const disposition = response.headers.get("Content-Disposition") || "";
    const matched = disposition.match(/filename="([^"]+)"/);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = matched?.[1] || `aml-investigation_${investigationId}.pdf`;
    link.click();
    URL.revokeObjectURL(link.href);
  }

  return (
    <main className="flex h-screen flex-col bg-slate-50 text-slate-900">
      <header className="flex h-14 shrink-0 items-center gap-3 bg-slate-900 px-5 text-white">
        <h1 className="text-sm font-semibold tracking-wide">AML 预警证据组装</h1>
        <span className="rounded-full border border-slate-500 px-2 py-0.5 text-xs text-slate-200">虚构演示数据</span>
        {historyView ? (
          <span className="rounded-full bg-slate-700 px-2 py-0.5 text-xs text-slate-100">历史记录</span>
        ) : null}
        <span className="flex-1" />
        {historyView && selectedId ? (
          <button
            className="rounded-lg border border-slate-500 px-3 py-1.5 text-xs font-medium text-white"
            type="button"
            onClick={() => start(selectedId, false)}
          >
            重新调查
          </button>
        ) : null}
        <button
          className="rounded-lg bg-white px-3 py-1.5 text-xs font-medium text-slate-900 disabled:cursor-not-allowed disabled:opacity-40"
          type="button"
          disabled={!investigationId}
          onClick={download}
        >
          导出 PDF
        </button>
      </header>
      {banner || loadError ? (
        <div className="flex items-center justify-between gap-3 bg-amber-50 px-5 py-2 text-sm text-amber-900">
          <span>{banner || loadError}</span>
          {banner === "连接中断" && selectedId ? (
            <button type="button" className="rounded-full bg-amber-700 px-3 py-1 text-xs text-white" onClick={() => start(selectedId, false)}>
              重新发起调查
            </button>
          ) : null}
        </div>
      ) : null}
      <div className="grid min-h-0 flex-1 grid-cols-[300px_minmax(0,1fr)_400px]">
        <AlertQueue
          alerts={alerts}
          selectedId={selectedId}
          busyId={busyId}
          decisions={decisions}
          onSelect={openAlert}
        />
        <Timeline
          entries={timeline}
          selectedStepId={selectedStepId}
          missingRefs={missingRefs}
          placeholder={
            historyView && events.length === 0
              ? "这份预警已完成。当前页面没有留下调查轨迹，点顶部的「重新调查」才会再次发起请求。"
              : null
          }
          onSelectStep={(stepId) => {
            setSelectedStepId(stepId);
            setActiveEvidenceId(null);
          }}
          onSelectEvidence={selectEvidence}
          onRetry={() => {
            if (selectedId) {
              start(selectedId, false);
            }
          }}
        />
        <EvidencePanel
          evidence={evidence}
          activeEvidenceId={activeEvidenceId}
          truncated={Boolean(selectedStep && selectedStep.kind === "step" && selectedStep.truncated)}
          totalCount={selectedStep && selectedStep.kind === "step" ? selectedStep.totalCount : undefined}
        />
      </div>
    </main>
  );
}
