import assert from "node:assert/strict";
import test from "node:test";

import { GET, POST } from "./route";

async function withFetch(
  impl: typeof fetch,
  run: () => Promise<void>,
): Promise<void> {
  const original = globalThis.fetch;
  globalThis.fetch = impl;
  try {
    await run();
  } finally {
    globalThis.fetch = original;
  }
}

test("GET builds target url and filters hop-by-hop headers", async () => {
  let capturedUrl = "";
  let capturedHeaders: Record<string, string> = {};
  await withFetch(
    async (url, init) => {
      capturedUrl = String(url);
      const headers = new Headers(init?.headers);
      headers.forEach((value, key) => {
        capturedHeaders[key] = value;
      });
      return new Response("[]", { status: 200, headers: { "content-type": "application/json" } });
    },
    async () => {
      const request = new Request("http://localhost:3000/api/alerts?limit=5", {
        method: "GET",
        headers: { te: "trailers", trailers: "x-t", "x-custom": "1" },
      });
      const context = { params: Promise.resolve({ path: ["alerts"] }) };
      const response = await GET(request, context);
      assert.equal(capturedUrl, "http://localhost:8000/alerts?limit=5");
      assert.equal(capturedHeaders["x-custom"], "1");
      assert.equal(capturedHeaders["te"], undefined);
      assert.equal(capturedHeaders["trailers"], undefined);
      assert.equal(response.status, 200);
    },
  );
});

test("POST injects SSE headers for event-stream upstream", async () => {
  await withFetch(
    async () =>
      new Response("data: x\n\n", {
        status: 200,
        headers: { "content-type": "text/event-stream" },
      }),
    async () => {
      const request = new Request("http://localhost:3000/api/investigate", {
        method: "POST",
        body: "{}",
        headers: { "content-type": "application/json" },
      });
      const context = { params: Promise.resolve({ path: ["investigate"] }) };
      const response = await POST(request, context);
      assert.equal(response.headers.get("cache-control"), "no-cache, no-transform");
      assert.equal(response.headers.get("x-accel-buffering"), "no");
      assert.equal(response.status, 200);
    },
  );
});
