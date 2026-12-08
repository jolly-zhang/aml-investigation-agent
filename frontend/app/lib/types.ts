export type EvidenceItem = {
  evidence_id: string;
  type: string;
  fields: Record<string, unknown>;
};

export type Evidence = {
  type: string;
  items: EvidenceItem[];
};

export type Claim = {
  claim_id: string;
  text: string;
  evidence_refs: string[];
};

export type InvestigationStart = {
  type: "investigation_start";
  investigation_id: string;
  alert_id: string;
  started_at: string;
  seq: number;
};

export type Heartbeat = {
  type: "heartbeat";
  investigation_id: string;
  heartbeat_at: string;
  seq: null;
};

export type StepStart = {
  type: "step_start";
  investigation_id: string;
  seq: number;
  step_id: string;
  tool: string;
  tool_input: Record<string, unknown>;
  reasoning: string;
};

export type ToolResult = {
  type: "tool_result";
  investigation_id: string;
  seq: number;
  step_id: string;
  tool: string;
  status: "ok" | "not_found" | "error" | "invalid_argument";
  duration_ms: number;
  summary: string;
  llm_payload: Record<string, unknown>;
  evidence: Evidence;
  truncated: boolean;
  total_count?: number;
};

export type Conclusion = {
  type: "conclusion";
  investigation_id: string;
  seq: number;
  decision: "escalate" | "close";
  reason: string;
  claims: Claim[];
  evidence_refs: string[];
  steps_used: number;
  finished_at: string;
};

export type ErrorEvent = {
  type: "error";
  investigation_id: string;
  seq: number;
  code: string;
  message: string;
  fatal: boolean;
  recoverable: boolean;
};

export type SseEvent =
  | InvestigationStart
  | Heartbeat
  | StepStart
  | ToolResult
  | Conclusion
  | ErrorEvent;

export type Alert = {
  alert_id: string;
  customer_id: string;
  customer_name: string;
  amount: number;
  currency: string;
  rule: string;
  status: string;
};

export type StepEntry = {
  kind: "step";
  seq: number;
  stepId: string;
  done: boolean;
  tool: string;
  toolInput: Record<string, unknown>;
  reasoning: string;
  summary?: string;
  evidence?: Evidence;
  truncated?: boolean;
  totalCount?: number;
  status?: string;
};

export type TimelineEntry =
  | {
      kind: "head";
      seq: number;
      investigationId: string;
      alertId: string;
      startedAt: string;
    }
  | {
      kind: "thought";
      seq: number;
      reasoning: string;
    }
  | StepEntry
  | {
      kind: "conclusion";
      seq: number;
      decision: "escalate" | "close";
      reason: string;
      claims: Claim[];
      stepsUsed: number;
    }
  | {
      kind: "error";
      seq: number;
      code: string;
      message: string;
      recoverable: boolean;
    };
