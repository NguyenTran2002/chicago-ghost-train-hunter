// The app's HTTP API (see the Task 6/7 contract): findings, config, live, and the streamed ask.
// Paths are relative ("api/..."), so the page works wherever it is served from.
import type { Card } from "./demo";

export type RouteId = "Red" | "Blue" | "Brn" | "G" | "Org" | "P" | "Pink" | "Y";

export interface Findings {
  generated_at: string;
  window: { from: string; to: string };
  by_line: { route_id: string; scheduled: number; observed: number; ghosts: number; excluded: number; extra: number; ghost_rate: number | null }[];
  by_line_hour: { route_id: string; hour: number; ghost_rate: number | null; scheduled: number }[];
  by_day: { service_date: string; route_id: string; ghost_rate: number | null }[];
  by_day_type: { day_type: "weekday" | "saturday" | "sunday"; route_id: string; ghost_rate: number | null }[];
  match_rate: { route_id: string; rate: number }[];
  headway: { route_id: string; p50_ratio: number; p90_ratio: number }[];
  caveats: { route_id: string; note: string }[];
  twice: { sql: Record<string, number | null> | null; mql: Record<string, number | null> | null };
  credit: string;
}

export interface Config {
  deck_origins: string[];
  cards: Card[];
}

export interface Live {
  service_date: string;
  now_ts: number;
  updated_ts: number | null;
  feed: { ok: boolean; rail_vehicles: number; fetch_ts: number } | null;
  by_line: { route_id: string; scheduled: number; ran: number; ghosts: number }[];
  cells: { route_id: string; direction_id: number; start_hour: number; scheduled: number; ran: number; ghosts: number }[];
}

export class HttpError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`);
  }
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(path, { signal, headers: { Accept: "application/json" } });
  if (!res.ok) throw new HttpError(res.status);
  return (await res.json()) as T;
}

export const getFindings = (signal?: AbortSignal) => getJson<Findings>("api/findings", signal);
export const getConfig = (signal?: AbortSignal) => getJson<Config>("api/config", signal);
export const getLive = (signal?: AbortSignal) => getJson<Live>("api/live", signal);

// ---- The ask stream -------------------------------------------------------------------------------------------

export type AskEvent =
  | { type: "tool"; name: string; summary: string }
  | { type: "text"; delta: string }
  | { type: "done" }
  | { type: "error"; message: string };

function toAskEvent(value: unknown): AskEvent | null {
  if (typeof value !== "object" || value === null) return null;
  const e = value as Record<string, unknown>;
  switch (e.type) {
    case "tool":
      return { type: "tool", name: String(e.name ?? "tool"), summary: String(e.summary ?? e.name ?? "tool") };
    case "text":
      return typeof e.delta === "string" ? { type: "text", delta: e.delta } : null;
    case "done":
      return { type: "done" };
    case "error":
      return { type: "error", message: typeof e.message === "string" && e.message ? e.message : CALM.failed };
    default:
      return null;
  }
}

/** A text/event-stream reader: push decoded chunks, get one callback per `data:` event. */
export function createSSEParser(onEvent: (event: AskEvent) => void) {
  let buffer = "";
  const flushBlock = (block: string) => {
    const data = block
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).replace(/^ /, ""))
      .join("\n");
    if (!data) return;
    try {
      const event = toAskEvent(JSON.parse(data));
      if (event) onEvent(event);
    } catch {
      // Not JSON: skip it.
    }
  };
  return {
    push(chunk: string) {
      buffer += chunk.replace(/\r\n?/g, "\n");
      let at: number;
      while ((at = buffer.indexOf("\n\n")) >= 0) {
        flushBlock(buffer.slice(0, at));
        buffer = buffer.slice(at + 2);
      }
    },
    end() {
      if (buffer.trim()) flushBlock(buffer);
      buffer = "";
    },
  };
}

// Calm, short, user-facing messages for what can go wrong before or during an answer.
export const CALM = {
  token: "This page's ask token was not accepted. Asking works from the deck.",
  busy: "The hourly limit for questions is reached. The findings are all still here.",
  bad: "That question could not be sent.",
  failed: "The Ghost Hunter could not answer just now.",
  cut: "The answer was cut off before it finished.",
  offline: "The Ghost Hunter could not be reached just now.",
};

/** POST a question; call onEvent for every event. Always ends with a done or an error event (unless aborted). */
export async function askStream(
  question: string,
  askToken: string,
  opts: { onEvent: (event: AskEvent) => void; signal?: AbortSignal; fetchImpl?: typeof fetch },
): Promise<void> {
  const { onEvent, signal } = opts;
  const doFetch = opts.fetchImpl ?? fetch;
  let res: Response;
  try {
    res = await doFetch("api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream", "X-Ask-Token": askToken },
      body: JSON.stringify({ question }),
      signal,
    });
  } catch (err) {
    if (signal?.aborted) return;
    onEvent({ type: "error", message: CALM.offline });
    return;
  }
  if (!res.ok || !res.body) {
    const message = res.status === 401 ? CALM.token : res.status === 429 ? CALM.busy : res.status === 422 ? CALM.bad : CALM.failed;
    onEvent({ type: "error", message });
    return;
  }
  let finished = false;
  const parser = createSSEParser((event) => {
    if (finished) return;
    if (event.type === "done" || event.type === "error") finished = true;
    onEvent(event);
  });
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      parser.push(decoder.decode(value, { stream: true }));
    }
    parser.push(decoder.decode());
    parser.end();
  } catch {
    if (signal?.aborted) return;
    if (!finished) onEvent({ type: "error", message: CALM.cut });
    return;
  }
  if (!finished && !signal?.aborted) onEvent({ type: "error", message: CALM.cut });
}
