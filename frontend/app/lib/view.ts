import type { EvidenceItem, SseEvent, TimelineEntry } from "./types";

export function orderedEvents(events: SseEvent[]): SseEvent[] {
  return events
    .filter((event) => event.type !== "heartbeat" && event.seq !== null)
    .slice()
    .sort((left, right) => left.seq - right.seq);
}

export function countCompletedSteps(events: SseEvent[]): number {
  return events.filter((event) => event.type === "tool_result").length;
}

export function buildTimeline(events: SseEvent[]): TimelineEntry[] {
  const steps = new Map<string, Extract<TimelineEntry, { kind: "step" }>>();
  const entries: TimelineEntry[] = [];
  for (const event of orderedEvents(events)) {
    if (event.type === "investigation_start") {
      entries.push({
        kind: "head",
        seq: event.seq,
        investigationId: event.investigation_id,
        alertId: event.alert_id,
        startedAt: event.started_at,
      });
    } else if (event.type === "step_start") {
      if (event.tool === "submit_final_conclusion") {
        entries.push({ kind: "thought", seq: event.seq, reasoning: event.reasoning });
        continue;
      }
      const step: Extract<TimelineEntry, { kind: "step" }> = {
        kind: "step",
        seq: event.seq,
        stepId: event.step_id,
        done: false,
        tool: event.tool,
        toolInput: event.tool_input,
        reasoning: event.reasoning,
      };
      steps.set(event.step_id, step);
      entries.push(step);
    } else if (event.type === "tool_result") {
      const step = steps.get(event.step_id);
      if (step) {
        step.done = true;
        step.summary = event.summary;
        step.evidence = event.evidence;
        step.truncated = event.truncated;
        step.totalCount = event.total_count;
        step.status = event.status;
      }
    } else if (event.type === "conclusion") {
      entries.push({
        kind: "conclusion",
        seq: event.seq,
        decision: event.decision,
        reason: event.reason,
        claims: event.claims,
        stepsUsed: event.steps_used,
      });
    } else if (event.type === "error") {
      entries.push({
        kind: "error",
        seq: event.seq,
        code: event.code,
        message: event.message,
        recoverable: event.recoverable,
      });
    }
  }
  return entries;
}

export function findEvidence(
  events: SseEvent[],
  evidenceId: string,
): { stepId: string; item: EvidenceItem } | null {
  for (const event of orderedEvents(events)) {
    if (event.type !== "tool_result") {
      continue;
    }
    const item = event.evidence.items.find((entry) => entry.evidence_id === evidenceId);
    if (item) {
      return { stepId: event.step_id, item };
    }
  }
  return null;
}

const EVIDENCE_KIND: Record<string, string> = {
  alert_detail: "预警",
  kyc_profile: "档案",
  transaction: "交易流水",
  transactions: "交易流水",
  sanction: "名单",
  sanctions: "名单",
};

export function formatToolParams(input: unknown): string {
  let value = input;
  if (typeof input === "string") {
    const trimmed = input.trim();
    if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
      try {
        value = JSON.parse(trimmed);
      } catch {
        return input;
      }
    } else {
      return input;
    }
  }
  if (value !== null && typeof value === "object") {
    return JSON.stringify(value, null, 1)
      .replace(/\n\s*/g, " ")
      .replace(/{ /g, "{")
      .replace(/ }/g, "}")
      .replace(/\[ /g, "[")
      .replace(/ \]/g, "]");
  }
  if (value === undefined || value === null) {
    return "{}";
  }
  return String(value);
}

export function evidenceKind(type: string): string {
  return EVIDENCE_KIND[type] ?? "证据";
}

export function buildEvidenceBadges(entries: TimelineEntry[]): Map<string, string> {
  const counts: Record<string, number> = {};
  const placed: { id: string; kind: string; index: number }[] = [];
  for (const entry of entries) {
    if (entry.kind !== "step" || !entry.evidence) {
      continue;
    }
    for (const item of entry.evidence.items) {
      const kind = evidenceKind(item.type || entry.evidence.type);
      const index = (counts[kind] ?? 0) + 1;
      counts[kind] = index;
      placed.push({ id: item.evidence_id, kind, index });
    }
  }
  const badges = new Map<string, string>();
  for (const item of placed) {
    badges.set(item.id, counts[item.kind] > 1 ? `${item.kind} ${item.index}` : item.kind);
  }
  return badges;
}
