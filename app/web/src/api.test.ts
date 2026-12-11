import { describe, expect, it, vi } from "vitest";
import { askStream, createSSEParser, type AskEvent } from "./api";

function collect() {
  const events: AskEvent[] = [];
  const parser = createSSEParser((e) => events.push(e));
  return { events, parser };
}

describe("SSE parser", () => {
  it("reads one event per data line, across chunk boundaries", () => {
    const { events, parser } = collect();
    parser.push('data: {"type":"tool","name":"aggregate","summary":"aggregate on observed_trips"}\n\nda');
    parser.push('ta: {"type":"text","delta":"Blue "}\n');
    parser.push('\ndata: {"type":"text","delta":"lost"}\r\n\r\ndata: {"type":"done"}\n\n');
    expect(events).toEqual([
      { type: "tool", name: "aggregate", summary: "aggregate on observed_trips" },
      { type: "text", delta: "Blue " },
      { type: "text", delta: "lost" },
      { type: "done" },
    ]);
  });

  it("skips comments, bad JSON and unknown event types", () => {
    const { events, parser } = collect();
    parser.push(": keep-alive\n\ndata: not json\n\ndata: {\"type\":\"mystery\"}\n\ndata: {\"type\":\"done\"}\n\n");
    expect(events).toEqual([{ type: "done" }]);
  });

  it("flushes a last event without its blank line at the end", () => {
    const { events, parser } = collect();
    parser.push('data: {"type":"error","message":"calm"}');
    parser.end();
    expect(events).toEqual([{ type: "error", message: "calm" }]);
  });
});

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      chunks.forEach((c) => controller.enqueue(enc.encode(c)));
      controller.close();
    },
  });
}

describe("askStream", () => {
  it("posts the question with the token header and streams the events", async () => {
    const fetchMock = vi.fn(async () => new Response(streamOf(['data: {"type":"text","delta":"Hi"}\n\n', 'data: {"type":"done"}\n\n']), { status: 200 }));
    const events: AskEvent[] = [];
    await askStream("Why?", "tok", { onEvent: (e) => events.push(e), fetchImpl: fetchMock as unknown as typeof fetch });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("api/ask");
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["X-Ask-Token"]).toBe("tok");
    expect(JSON.parse(init.body as string)).toEqual({ question: "Why?" });
    expect(events).toEqual([{ type: "text", delta: "Hi" }, { type: "done" }]);
  });

  it("turns a refused token into a calm error event", async () => {
    const fetchMock = vi.fn(async () => new Response("{}", { status: 401 }));
    const events: AskEvent[] = [];
    await askStream("Why?", "bad", { onEvent: (e) => events.push(e), fetchImpl: fetchMock as unknown as typeof fetch });
    expect(events).toHaveLength(1);
    expect(events[0].type).toBe("error");
  });

  it("ends with an error when the stream stops before done", async () => {
    const fetchMock = vi.fn(async () => new Response(streamOf(['data: {"type":"text","delta":"Hi"}\n\n']), { status: 200 }));
    const events: AskEvent[] = [];
    await askStream("Why?", "tok", { onEvent: (e) => events.push(e), fetchImpl: fetchMock as unknown as typeof fetch });
    expect(events.map((e) => e.type)).toEqual(["text", "error"]);
  });
});
