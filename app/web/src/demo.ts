// Demo mode: the deck drives the app with postMessage, one message per Next press.
//
// deck -> app (window.postMessage), all with source "ghost-deck":
//   {type: "token", token}  {type: "show", panel}  {type: "ask", card: <card id>}  {type: "reset"}
// app -> deck (window.parent.postMessage), source "ghost-app":
//   {type: "ready"}  {type: "answer-done", card}
//
// Only messages whose origin is in /api/config's deck_origins are acted on. Messages that arrive before the config
// has loaded are held, then checked against it. The ask token lives in this module's memory only: never in
// localStorage, sessionStorage or a cookie. For rehearsing in a plain tab, a token may also come in the address
// fragment (#token=...), read once at load.

export const PANELS = ["findings", "heatmap", "days", "twice", "live", "ask"] as const;
export type Panel = (typeof PANELS)[number];

export interface Card {
  id: number;
  question: string;
}

export type DeckMessage =
  | { type: "token"; token: string }
  | { type: "show"; panel: Panel }
  | { type: "ask"; card: number }
  | { type: "reset" };

export type AppMessage = { type: "ready" } | { type: "answer-done"; card: number };

export interface DemoHandlers {
  show(panel: Panel): void;
  ask(card: Card): void;
  reset(): void;
  /** Told after a token from the deck has been stored. */
  token?(token: string): void;
}

export interface Demo {
  /** The deck origins and cards from /api/config; held messages are checked against them now. */
  configure(origins: readonly string[], cards: readonly Card[]): void;
  /** A window "message" event (or anything with its origin and data). */
  receive(event: { origin: string; data: unknown }): void;
}

const DECK_SOURCE = "ghost-deck";
const APP_SOURCE = "ghost-app";
const MAX_HELD = 32;

// The ask token, in memory only.
let askToken: string | null = null;
export const token = {
  get: (): string | null => askToken,
  set: (value: string | null): void => {
    askToken = value;
  },
};

const isPanel = (value: unknown): value is Panel => typeof value === "string" && (PANELS as readonly string[]).includes(value);

/** A deck message, or null for anything else (wrong source, unknown type, bad fields). */
export function parseDeckMessage(data: unknown): DeckMessage | null {
  if (typeof data !== "object" || data === null) return null;
  const m = data as Record<string, unknown>;
  if (m.source !== DECK_SOURCE) return null;
  switch (m.type) {
    case "token":
      return typeof m.token === "string" && m.token.length > 0 ? { type: "token", token: m.token } : null;
    case "show":
      return isPanel(m.panel) ? { type: "show", panel: m.panel } : null;
    case "ask":
      return typeof m.card === "number" && Number.isInteger(m.card) ? { type: "ask", card: m.card } : null;
    case "reset":
      return { type: "reset" };
    default:
      return null;
  }
}

export function createDemo(handlers: DemoHandlers): Demo {
  let origins: readonly string[] | null = null; // null until the config has loaded
  let cards: readonly Card[] = [];
  let held: { origin: string; data: unknown }[] = [];

  const handle = (event: { origin: string; data: unknown }) => {
    if (!origins || !origins.includes(event.origin)) return;
    const message = parseDeckMessage(event.data);
    if (!message) return;
    switch (message.type) {
      case "token":
        token.set(message.token);
        handlers.token?.(message.token);
        return;
      case "show":
        handlers.show(message.panel);
        return;
      case "ask": {
        const card = cards.find((c) => c.id === message.card);
        if (card) handlers.ask({ id: card.id, question: card.question });
        return;
      }
      case "reset":
        handlers.reset();
        return;
    }
  };

  return {
    configure(nextOrigins, nextCards) {
      // An origin has no trailing slash ("https://deck.example"); tolerate one in the config.
      origins = nextOrigins.map((o) => o.trim().replace(/\/+$/, "")).filter(Boolean);
      cards = [...nextCards];
      const waiting = held;
      held = [];
      waiting.forEach(handle);
    },
    receive(event) {
      if (origins === null) {
        held.push({ origin: event.origin, data: event.data });
        if (held.length > MAX_HELD) held = held.slice(-MAX_HELD);
        return;
      }
      handle(event);
    },
  };
}

// The rehearsal token rides in the address FRAGMENT (#token=...), never the query string: a fragment is not sent
// to the server, so it stays out of request logs. Read once at load, then taken out of the address bar.
const fragmentParams = (hash: string) => new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : "");

/** The #token= of the page's own address fragment (for rehearsing in a plain tab), or null. */
export function readUrlToken(hash: string): string | null {
  const value = fragmentParams(hash).get("token");
  return value ? value : null;
}

/** The page's address without the token in its fragment (for history.replaceState). */
export function addressWithoutToken(loc: { pathname: string; search: string; hash: string }): string {
  const params = fragmentParams(loc.hash);
  params.delete("token");
  const rest = params.toString();
  return `${loc.pathname}${loc.search}${rest ? `#${rest}` : ""}`;
}

/** Tell the deck something, once per allowed origin (postMessage drops it where the parent's origin differs). */
export function notifyDeck(
  target: { postMessage(message: unknown, targetOrigin: string): void } | null,
  origins: readonly string[],
  message: AppMessage,
): void {
  if (!target) return;
  for (const origin of origins) {
    try {
      target.postMessage({ source: APP_SOURCE, ...message }, origin);
    } catch {
      // An origin string the browser rejects: skip it.
    }
  }
}
