// Ghost Train Hunter's one page: a 1920 x 1080 stage scaled to its window, a masthead with the panels, one panel
// in focus at a time, and the CTA's credit always on the page. The deck drives it by postMessage (demo.ts); with
// no deck around it is fully usable by mouse.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { getConfig, getFindings } from "./api";
import { createDemo, notifyDeck, PANELS, token, type Card, type Panel } from "./demo";
import { lineOrder } from "./format";
import { Ask } from "./panels/Ask";
import { Days } from "./panels/Days";
import { Findings } from "./panels/Findings";
import { Heatmap } from "./panels/Heatmap";
import { Live, useLive } from "./panels/Live";
import { PanelFrame, QuietState } from "./panels/PanelFrame";
import { Twice } from "./panels/Twice";
import { useAsk } from "./useAsk";

const STAGE_W = 1920;
const STAGE_H = 1080;
const CREDIT = "Data provided by Chicago Transit Authority";

const TABS: Record<Panel, string> = {
  findings: "By line",
  heatmap: "By hour",
  days: "By day",
  twice: "Ask it twice",
  live: "Live",
  ask: "Ask Claude",
};

const parentFrame = (): Window | null => (window.parent && window.parent !== window ? window.parent : null);

function useStageScale(): number {
  const measure = () => Math.min(window.innerWidth / STAGE_W, window.innerHeight / STAGE_H);
  const [scale, setScale] = useState(measure);
  useEffect(() => {
    const onResize = () => setScale(measure());
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return scale;
}

/** Load once, retrying quietly (2 s, 4 s, ... up to 30 s) until it arrives. */
function useRetrying<T>(load: (signal: AbortSignal) => Promise<T>): { value: T | null; failed: boolean } {
  const [value, setValue] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    let timer = 0;
    const attempt = async (n: number) => {
      try {
        const v = await load(ctrl.signal);
        if (!ctrl.signal.aborted) setValue(v);
      } catch {
        if (ctrl.signal.aborted) return;
        setFailed(true);
        timer = window.setTimeout(() => attempt(n + 1), Math.min(30_000, 2_000 * 2 ** n));
      }
    };
    void attempt(0);
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
  }, [load]);
  return { value, failed: failed && value === null };
}

export function App() {
  const scale = useStageScale();
  const [panel, setPanel] = useState<Panel>("findings");
  const [leaving, setLeaving] = useState<Panel | null>(null);
  const current = useRef<Panel>("findings");
  const [hasToken, setHasToken] = useState(() => token.get() !== null);

  const findings = useRetrying(getFindings);
  const config = useRetrying(getConfig);
  const origins = useRef<string[]>([]);

  const show = useCallback((next: Panel) => {
    if (current.current === next) return;
    setLeaving(current.current);
    current.current = next;
    setPanel(next);
  }, []);
  useEffect(() => {
    if (!leaving) return;
    const t = window.setTimeout(() => setLeaving(null), 440);
    return () => window.clearTimeout(t);
  }, [leaving]);

  const onAnswerDone = useCallback((card: Card) => {
    notifyDeck(parentFrame(), origins.current, { type: "answer-done", card: card.id });
  }, []);
  const asking = useAsk(onAnswerDone);
  const live = useLive(panel === "live");

  const askCard = useCallback(
    (card: Card) => {
      show("ask");
      asking.ask(card);
    },
    [show, asking.ask],
  );

  // The deck's messages: listened for from the first moment, acted on once the config names the deck's origins.
  const handlers = useRef({ show, ask: askCard, reset: () => {}, token: (_: string) => {} });
  handlers.current = {
    show,
    ask: askCard,
    reset: () => {
      asking.reset();
      show("findings");
    },
    token: () => setHasToken(true),
  };
  const demo = useMemo(
    () =>
      createDemo({
        show: (p) => handlers.current.show(p),
        ask: (c) => handlers.current.ask(c),
        reset: () => handlers.current.reset(),
        token: (t) => handlers.current.token(t),
      }),
    [],
  );
  useEffect(() => {
    const onMessage = (event: MessageEvent) => demo.receive({ origin: event.origin, data: event.data });
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [demo]);
  useEffect(() => {
    if (!config.value) return;
    origins.current = config.value.deck_origins;
    demo.configure(config.value.deck_origins, config.value.cards);
    notifyDeck(parentFrame(), config.value.deck_origins, { type: "ready" });
  }, [config.value, demo]);

  const order = findings.value ? lineOrder(findings.value) : null;

  const render = (p: Panel): ReactNode => {
    if (p === "live") return <Live state={live} order={order} />;
    if (p === "ask") return <Ask cards={config.value?.cards ?? null} state={asking.state} hasToken={hasToken} onAsk={askCard} />;
    const f = findings.value;
    if (!f) {
      return (
        <PanelFrame title={TABS[p]}>
          <QuietState title={findings.failed ? "The findings could not be loaded just now" : "Reading the week's findings…"}>
            {findings.failed ? <p className="state-text">Trying again in a moment.</p> : null}
          </QuietState>
        </PanelFrame>
      );
    }
    switch (p) {
      case "findings":
        return <Findings findings={f} />;
      case "heatmap":
        return <Heatmap findings={f} />;
      case "days":
        return <Days findings={f} />;
      case "twice":
        return <Twice findings={f} />;
    }
  };

  return (
    <div className="viewport">
      <div className="stage" style={{ transform: `translate(-50%, -50%) scale(${scale})` }}>
        <header className="top">
          <div className="mark">
            <span className="mark-drop" aria-hidden="true" />
            Ghost Train Hunter
          </div>
          <nav className="nav" role="tablist" aria-label="Panels">
            {PANELS.map((p) => (
              <button key={p} type="button" role="tab" aria-selected={p === panel} onClick={() => show(p)}>
                {TABS[p]}
              </button>
            ))}
          </nav>
        </header>

        {leaving && leaving !== panel ? (
          <section className="panel is-out" key={`out-${leaving}`} aria-hidden="true">
            {render(leaving)}
          </section>
        ) : null}
        <section className="panel is-in" key={panel} role="tabpanel" aria-label={TABS[panel]}>
          {render(panel)}
        </section>

        <div className="credit">{findings.value?.credit || CREDIT}</div>
      </div>
    </div>
  );
}
