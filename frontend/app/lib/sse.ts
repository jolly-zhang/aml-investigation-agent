import type { SseEvent } from "./types";

export async function readSse(
  response: Response,
  onEvent: (event: SseEvent) => void,
  signal: AbortSignal,
): Promise<boolean> {
  if (!response.body) {
    return false;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let terminal = false;
  try {
    while (!signal.aborted) {
      const chunk = await reader.read();
      if (chunk.done) {
        break;
      }
      buffer += decoder.decode(chunk.value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() ?? "";
      for (const part of parts) {
        const line = part
          .split("\n")
          .map((item) => item.trim())
          .find((item) => item.startsWith("data:"));
        if (!line) {
          continue;
        }
        const event = JSON.parse(line.slice(5).trim()) as SseEvent;
        onEvent(event);
        if (event.type === "conclusion" || (event.type === "error" && event.fatal)) {
          terminal = true;
          await reader.cancel();
          return true;
        }
      }
    }
  } catch (error) {
    if (signal.aborted) {
      return terminal;
    }
    throw error;
  }
  return terminal;
}
