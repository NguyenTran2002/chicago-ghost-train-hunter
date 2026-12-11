// Asking a card's question: one answer at a time (a new ask stops the one before), streamed into state.
import { useCallback, useEffect, useRef, useState } from "react";
import { askStream, CALM } from "./api";
import { token, type Card } from "./demo";

export interface ToolCall {
  name: string;
  summary: string;
}

export type AskState =
  | { status: "idle" }
  | { status: "no-token"; card: Card }
  | {
      status: "asking" | "streaming" | "done" | "error";
      card: Card;
      tools: ToolCall[];
      text: string;
      started: number;
      ended?: number;
      message?: string;
    };

export function useAsk(onFinished: (card: Card) => void) {
  const [state, setState] = useState<AskState>({ status: "idle" });
  const current = useRef<AbortController | null>(null);
  const finished = useRef(onFinished);
  finished.current = onFinished;

  const stop = useCallback(() => {
    current.current?.abort();
    current.current = null;
  }, []);

  const ask = useCallback(
    (card: Card) => {
      stop();
      const askToken = token.get();
      if (!askToken) {
        setState({ status: "no-token", card });
        finished.current(card);
        return;
      }
      const ctrl = new AbortController();
      current.current = ctrl;
      const started = performance.now();
      setState({ status: "asking", card, tools: [], text: "", started });
      const update = (fn: (s: Extract<AskState, { tools: ToolCall[] }>) => AskState) =>
        setState((s) => (ctrl.signal.aborted || !("tools" in s) ? s : fn(s)));

      void askStream(card.question, askToken, {
        signal: ctrl.signal,
        onEvent: (event) => {
          if (ctrl.signal.aborted) return;
          switch (event.type) {
            case "tool":
              update((s) => ({ ...s, tools: [...s.tools, { name: event.name, summary: event.summary }] }));
              return;
            case "text":
              update((s) => ({ ...s, status: "streaming", text: s.text + event.delta }));
              return;
            case "done":
              update((s) => ({ ...s, status: "done", ended: performance.now() }));
              return;
            case "error":
              update((s) => ({ ...s, status: "error", ended: performance.now(), message: event.message || CALM.failed }));
              return;
          }
        },
      }).finally(() => {
        if (ctrl.signal.aborted) return;
        if (current.current === ctrl) current.current = null;
        finished.current(card);
      });
    },
    [stop],
  );

  const reset = useCallback(() => {
    stop();
    setState({ status: "idle" });
  }, [stop]);

  useEffect(() => stop, [stop]);

  return { state, ask, reset };
}
