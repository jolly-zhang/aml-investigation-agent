import assert from "node:assert/strict";
import test from "node:test";

import { buildEvidenceBadges, buildTimeline, countCompletedSteps, findEvidence, formatToolParams, orderedEvents } from "./view";
import type { SseEvent } from "./types";

const events: SseEvent[] = [
  {
    type: "tool_result",
    investigation_id: "inv_1",
    seq: 2,
    step_id: "s1",
    tool: "query_kyc",
    status: "ok",
    duration_ms: 3,
    summary: "档案",
    llm_payload: {},
    evidence: {
      type: "kyc_profile",
      items: [
        {
          evidence_id: "inv_1:s1:1",
          type: "kyc_profile",
          fields: { customer_id: "C-004", name: "BRIGHT LOOM STUDIO" },
        },
      ],
    },
    truncated: false,
  },
  {
    type: "investigation_start",
    investigation_id: "inv_1",
    alert_id: "AL-004",
    started_at: "2026-12-07T00:00:00Z",
    seq: 0,
  },
  {
    type: "heartbeat",
    investigation_id: "inv_1",
    heartbeat_at: "2026-12-07T00:00:05Z",
    seq: null,
  },
  {
    type: "step_start",
    investigation_id: "inv_1",
    seq: 1,
    step_id: "s1",
    tool: "query_kyc",
    tool_input: { customer_id: "C-004" },
    reasoning: "核对档案",
  },
  {
    type: "conclusion",
    investigation_id: "inv_1",
    seq: 3,
    decision: "close",
    reason: "理由",
    claims: [{ claim_id: "c1", text: "客户职业与流水相符。", evidence_refs: ["inv_1:s1:1"] }],
    evidence_refs: ["inv_1:s1:1"],
    steps_used: 1,
    finished_at: "2026-12-07T00:00:09Z",
  },
];

test("events sort by seq and drop heartbeat", () => {
  const ordered = orderedEvents(events);
  assert.deepEqual(
    ordered.map((event) => event.seq),
    [0, 1, 2, 3],
  );
});

test("completed nodes equal tool_result count and conclusion is separate", () => {
  assert.equal(countCompletedSteps(events), 1);
  const timeline = buildTimeline(events);
  const steps = timeline.filter((entry) => entry.kind === "step");
  const conclusions = timeline.filter((entry) => entry.kind === "conclusion");
  assert.equal(steps.filter((entry) => entry.kind === "step" && entry.done).length, 1);
  assert.equal(conclusions.length, 1);
  assert.equal(steps.length, countCompletedSteps(events));
});

test("evidence badges use a short kind name and number duplicates", () => {
  const timeline = buildTimeline(events);
  assert.equal(buildEvidenceBadges(timeline).get("inv_1:s1:1"), "档案");
  const many = buildTimeline([
    {
      type: "step_start",
      investigation_id: "inv_1",
      seq: 1,
      step_id: "s3",
      tool: "query_transactions",
      tool_input: {},
      reasoning: "查流水",
    },
    {
      type: "tool_result",
      investigation_id: "inv_1",
      seq: 2,
      step_id: "s3",
      tool: "query_transactions",
      status: "ok",
      duration_ms: 1,
      summary: "流水",
      llm_payload: {},
      evidence: {
        type: "transactions",
        items: [
          { evidence_id: "a", type: "transaction", fields: {} },
          { evidence_id: "b", type: "transaction", fields: {} },
        ],
      },
      truncated: false,
    },
  ]);
  const badges = buildEvidenceBadges(many);
  assert.equal(badges.get("a"), "交易流水 1");
  assert.equal(badges.get("b"), "交易流水 2");
});

test("final submit keeps the thought and hides the tool call", () => {
  const timeline = buildTimeline([
    {
      type: "step_start",
      investigation_id: "inv_1",
      seq: 9,
      step_id: "s5",
      tool: "submit_final_conclusion",
      tool_input: { decision: "close", reason: "已经足够", claims: [] },
      reasoning: "材料已经足够，提交关闭建议。",
    },
  ]);
  assert.equal(timeline.length, 1);
  assert.equal(timeline[0].kind, "thought");
  if (timeline[0].kind === "thought") {
    assert.equal(timeline[0].reasoning, "材料已经足够，提交关闭建议。");
  }
});

test("tool arguments render as json", () => {
  assert.equal(
    formatToolParams({ customer_id: "C-002", since_days: 90 }),
    '{"customer_id": "C-002", "since_days": 90}',
  );
  assert.equal(formatToolParams('{"customer_id":"C-002"}'), '{"customer_id": "C-002"}');
});

test("claim evidence id locates the evidence item", () => {
  const found = findEvidence(events, "inv_1:s1:1");
  assert.equal(found?.stepId, "s1");
  assert.equal(found?.item.fields.name, "BRIGHT LOOM STUDIO");
  assert.equal(findEvidence(events, "missing"), null);
});
