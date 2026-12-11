// Ask the Ghost Hunter: the question cards, and the answer as it streams in, with each MCP tool call Claude makes.
import { useLayoutEffect, useRef, type CSSProperties } from "react";
import type { Card } from "../demo";
import type { AskState } from "../useAsk";
import { PanelFrame, QuietState } from "./PanelFrame";

const MIN_ANSWER_PX = 26;

function paragraphs(text: string): string[] {
  return text
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean);
}

function Answer({ state, hasToken }: { state: AskState; hasToken: boolean }) {
  const textRef = useRef<HTMLDivElement>(null);
  const text = "text" in state ? state.text : "";
  const started = "started" in state ? state.started : 0;
  // A new answer starts at the full size.
  useLayoutEffect(() => {
    if (textRef.current) textRef.current.style.fontSize = "";
  }, [started]);
  // As words arrive, the answer's type steps down (to 26 px at the least) so a whole answer stays on the page;
  // past that, the newest words stay in view.
  useLayoutEffect(() => {
    const el = textRef.current;
    if (!el) return;
    let size = parseFloat(getComputedStyle(el).fontSize);
    while (el.scrollHeight > el.clientHeight + 1 && size > MIN_ANSWER_PX) {
      size -= 1;
      el.style.fontSize = `${size}px`;
    }
    el.scrollTop = el.scrollHeight;
  }, [text]);

  if (state.status === "idle" || state.status === "no-token") {
    const ready = hasToken && state.status === "idle";
    return (
      <div className="ak-answer">
        <p className="ak-idle-title">{ready ? "Pick a question." : "Asking needs the deck's token."}</p>
        <p className="ak-idle-text">
          {ready
            ? "Claude queries the MongoDB Atlas data through the MongoDB MCP server, and every tool call it makes shows here as it happens."
            : "Open this page from the deck to ask a question. The findings and the live panel work as they are."}
        </p>
      </div>
    );
  }

  const running = state.status === "asking" || state.status === "streaming";
  const secs = state.ended !== undefined ? ((state.ended - state.started) / 1000).toFixed(1) : null;
  const calls = state.tools.length;
  const parts = paragraphs(state.text);

  return (
    <div className="ak-answer" aria-live="polite">
      <div className="ak-chips">
        {state.tools.map((t, i) => (
          <span className={`chip${running && i === calls - 1 && state.status === "asking" ? " is-running" : ""}`} key={i}>
            <span className="chip-tick" aria-hidden="true" />
            {t.summary || t.name}
          </span>
        ))}
        {state.status === "asking" && calls === 0 ? <span className="chip is-waiting">Thinking…</span> : null}
      </div>
      <div className="ak-text" ref={textRef}>
        {parts.map((p, i) => (
          <p key={i}>
            {p}
            {running && i === parts.length - 1 ? <span className="caret" aria-hidden="true" /> : null}
          </p>
        ))}
        {state.status === "error" ? <p className="ak-error">{state.message}</p> : null}
      </div>
      <div className="ak-status">
        Claude, through the MongoDB MCP server (read-only)
        {calls ? `  ·  ${calls} tool call${calls === 1 ? "" : "s"}` : ""}
        {secs ? `  ·  ${secs} s` : running ? "  ·  answering…" : ""}
      </div>
    </div>
  );
}

export function Ask({
  cards,
  state,
  hasToken,
  onAsk,
}: {
  cards: Card[] | null;
  state: AskState;
  hasToken: boolean;
  onAsk: (card: Card) => void;
}) {
  const activeId = state.status === "idle" ? null : state.card.id;
  const running = state.status === "asking" || state.status === "streaming";

  return (
    <PanelFrame
      title="Ask the Ghost Hunter"
      lead="A Claude agent answers from the MongoDB data, live, and shows the tool calls it makes"
      note="Every answer is a live call, not a replay"
    >
      {cards === null ? (
        <QuietState title="Loading the questions…" />
      ) : (
        <div className="ak">
          <div className="ak-cards">
            {cards.map((card, i) => {
              const on = card.id === activeId;
              return (
                <button
                  type="button"
                  key={card.id}
                  className={`ak-card${on ? " is-on" : ""}${running && !on ? " is-dim" : ""}`}
                  style={{ "--i": i } as CSSProperties}
                  aria-pressed={on}
                  onClick={() => onAsk(card)}
                >
                  {card.question}
                </button>
              );
            })}
          </div>
          <Answer state={state} hasToken={hasToken} />
        </div>
      )}
    </PanelFrame>
  );
}
