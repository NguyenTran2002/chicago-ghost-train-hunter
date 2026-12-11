import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { addressWithoutToken, createDemo, notifyDeck, readUrlToken, token, type Card, type Panel } from "./demo";

const DECK = "https://deck.example";
const CARDS: Card[] = [
  { id: 1, question: "Which line lost the most trains?" },
  { id: 2, question: "How did Blue do on Sunday?" },
  { id: 3, question: "Which hour is worst?" },
];

function handlers() {
  return {
    show: vi.fn<(panel: Panel) => void>(),
    ask: vi.fn<(card: Card) => void>(),
    reset: vi.fn<() => void>(),
    token: vi.fn<(token: string) => void>(),
  };
}

const from = (origin: string, data: Record<string, unknown>) => ({ origin, data: { source: "ghost-deck", ...data } });

describe("demo: deck messages", () => {
  beforeEach(() => token.set(null));

  it("ignores unlisted origin", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([DECK], CARDS);
    demo.receive(from("https://evil.example", { type: "show", panel: "twice" }));
    demo.receive(from("https://evil.example", { type: "ask", card: 2 }));
    demo.receive(from("https://evil.example", { type: "token", token: "stolen" }));
    demo.receive(from("https://evil.example", { type: "reset" }));
    expect(h.show).not.toHaveBeenCalled();
    expect(h.ask).not.toHaveBeenCalled();
    expect(h.reset).not.toHaveBeenCalled();
    expect(token.get()).toBeNull();
  });

  it("ask message clicks the card", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([DECK], CARDS);
    demo.receive(from(DECK, { type: "ask", card: 2 }));
    expect(h.ask).toHaveBeenCalledTimes(1);
    expect(h.ask).toHaveBeenCalledWith({ id: 2, question: "How did Blue do on Sunday?" });
  });

  it("ignores an ask for a card that does not exist", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([DECK], CARDS);
    demo.receive(from(DECK, { type: "ask", card: 9 }));
    expect(h.ask).not.toHaveBeenCalled();
  });

  it("show message selects a known panel only", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([DECK], CARDS);
    demo.receive(from(DECK, { type: "show", panel: "heatmap" }));
    demo.receive(from(DECK, { type: "show", panel: "settings" }));
    expect(h.show).toHaveBeenCalledTimes(1);
    expect(h.show).toHaveBeenCalledWith("heatmap");
  });

  it("ignores messages without the deck's source tag", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([DECK], CARDS);
    demo.receive({ origin: DECK, data: { type: "show", panel: "live" } });
    demo.receive({ origin: DECK, data: "show live" });
    demo.receive({ origin: DECK, data: null });
    expect(h.show).not.toHaveBeenCalled();
  });

  it("reset message resets", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([DECK], CARDS);
    demo.receive(from(DECK, { type: "reset" }));
    expect(h.reset).toHaveBeenCalledTimes(1);
  });

  it("holds messages that arrive before the config, then checks them", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.receive(from(DECK, { type: "show", panel: "live" }));
    demo.receive(from("https://evil.example", { type: "show", panel: "twice" }));
    expect(h.show).not.toHaveBeenCalled();
    demo.configure([DECK], CARDS);
    expect(h.show).toHaveBeenCalledTimes(1);
    expect(h.show).toHaveBeenCalledWith("live");
  });

  it("matches an origin listed with a trailing slash", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([`${DECK}/`], CARDS);
    demo.receive(from(DECK, { type: "show", panel: "days" }));
    expect(h.show).toHaveBeenCalledWith("days");
  });

  it("accepts nothing when the config lists no origins", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([], CARDS);
    demo.receive(from(DECK, { type: "show", panel: "live" }));
    expect(h.show).not.toHaveBeenCalled();
  });
});

describe("demo: the ask token", () => {
  const storage = () => ({ getItem: vi.fn(), setItem: vi.fn(), removeItem: vi.fn(), clear: vi.fn(), key: vi.fn(), length: 0 });
  let local: ReturnType<typeof storage>;
  let session: ReturnType<typeof storage>;

  beforeEach(() => {
    token.set(null);
    local = storage();
    session = storage();
    vi.stubGlobal("localStorage", local);
    vi.stubGlobal("sessionStorage", session);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("token message stores token in memory only", () => {
    const h = handlers();
    const demo = createDemo(h);
    demo.configure([DECK], CARDS);
    demo.receive(from(DECK, { type: "token", token: "t0k3n" }));
    expect(token.get()).toBe("t0k3n");
    expect(h.token).toHaveBeenCalledWith("t0k3n");
    expect(local.setItem).not.toHaveBeenCalled();
    expect(session.setItem).not.toHaveBeenCalled();
  });

  it("ignores an empty or non-string token", () => {
    const demo = createDemo(handlers());
    demo.configure([DECK], CARDS);
    demo.receive(from(DECK, { type: "token", token: "" }));
    demo.receive(from(DECK, { type: "token", token: 42 }));
    expect(token.get()).toBeNull();
  });

  it("reads #token= from the page's own address fragment", () => {
    expect(readUrlToken("#token=abc")).toBe("abc");
    expect(readUrlToken("#x=1&token=a%20b")).toBe("a b");
    expect(readUrlToken("")).toBeNull();
    expect(readUrlToken("#token=")).toBeNull();
  });

  it("never reads a token from the query string (it would land in request logs)", () => {
    expect(readUrlToken("?token=abc")).toBeNull();
  });

  it("strips the token from the address, keeping everything else", () => {
    expect(addressWithoutToken({ pathname: "/", search: "?a=1", hash: "#token=abc" })).toBe("/?a=1");
    expect(addressWithoutToken({ pathname: "/", search: "", hash: "#x=1&token=abc" })).toBe("/#x=1");
  });
});

describe("demo: messages to the deck", () => {
  it("posts to each deck origin with the app's source tag", () => {
    const target = { postMessage: vi.fn() };
    notifyDeck(target, [DECK, "https://other.example"], { type: "answer-done", card: 2 });
    expect(target.postMessage).toHaveBeenCalledTimes(2);
    expect(target.postMessage).toHaveBeenCalledWith({ source: "ghost-app", type: "answer-done", card: 2 }, DECK);
    expect(target.postMessage).toHaveBeenCalledWith(
      { source: "ghost-app", type: "answer-done", card: 2 },
      "https://other.example",
    );
  });

  it("posts nothing without a parent frame", () => {
    expect(() => notifyDeck(null, [DECK], { type: "ready" })).not.toThrow();
  });
});
