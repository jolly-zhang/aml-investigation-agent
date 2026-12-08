import assert from "node:assert/strict";
import test from "node:test";

import { readSse } from "./sse";
import type { SseEvent } from "./types";

function streamResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
  return new Response(stream);
}

test("readSse parses events and stops at conclusion", async () => {
  const events: SseEvent[] = [];
  const response = streamResponse([
    'data: {"type":"investigation_start","investigation_id":"inv_1","alert_id":"AL-004","started_at":"2026-12-07T00:00:00Z","seq":0}\n\n',
    'data: {"type":"conclusion","investigation_id":"inv_1","seq":3,"decision":"close","reason":"r","claims":[],"evidence_refs":[],"steps_used":1,"finished_at":"2026-12-07T00:00:09Z"}\n\n',
  ]);
  const done = await readSse(response, (event) => events.push(event), new AbortController().signal);
  assert.equal(done, true);
  assert.equal(events.length, 2);
  assert.equal(events[0].type, "investigation_start");
  assert.equal(events[1].type, "conclusion");
});

test("readSse buffers a data line split across chunks", async () => {
  const events: SseEvent[] = [];
  const response = streamResponse([
    'data: {"type":"investigation_start","investigation_id":"inv_1","alert_id":"AL-004","started_at":"2026-12-07T00:00:00Z","seq":0}\n',
    "\n",
  ]);
  await readSse(response, (event) => events.push(event), new AbortController().signal);
  assert.equal(events.length, 1);
  assert.equal(events[0].type, "investigation_start");
});

test("readSse stops at fatal error", async () => {
  const events: SseEvent[] = [];
  const response = streamResponse([
    'data: {"type":"error","investigation_id":"inv_1","seq":4,"code":"LLM_ERROR","message":"m","fatal":true,"recoverable":true}\n\n',
  ]);
  const done = await readSse(response, (event) => events.push(event), new AbortController().signal);
  assert.equal(done, true);
  assert.equal(events.length, 1);
  assert.equal(events[0].type, "error");
});

test("readSse returns false when aborted before reading", async () => {
  const events: SseEvent[] = [];
  const response = streamResponse([
    'data: {"type":"heartbeat","investigation_id":"inv_1","heartbeat_at":"x","seq":null}\n\n',
  ]);
  const controller = new AbortController();
  controller.abort();
  const done = await readSse(response, (event) => events.push(event), controller.signal);
  assert.equal(done, false);
  assert.equal(events.length, 0);
});
