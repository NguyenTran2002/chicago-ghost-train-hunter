// Dev-only mock of the app's API, for working on the page without the backend: `npm run dev:mock`.
// Loaded by vite.config.ts only under `vite` (serve) with VITE_MOCK=1; never part of the build.
//
//   GET  /api/findings      ../findings.json, as the backend serves it
//   GET  /api/config        three cards; deck_origins = this dev server's own origin (for the harness below)
//   GET  /api/live          ?state: ok (default), empty, error (503)
//   POST /api/ask           SSE per the contract; 401 without an X-Ask-Token header
//   GET  /__mock/state      ?live=ok|empty|error&ask=ok|slow|error  (switch the mock's behavior at runtime)
//   GET  /__mock/deck       a stand-in deck: the app in an iframe (?w=1280&h=720), window.send(message) posts to it
import { readFileSync } from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import { fileURLToPath } from "node:url";
import type { Plugin } from "vite";

const FINDINGS = fileURLToPath(new URL("../findings.json", import.meta.url));

const state = { live: "ok", ask: "ok" };

const CARDS = [
  { id: 1, question: "Which line lost the most scheduled trips this week, and in which hour was it worst?" },
  { id: 2, question: "How many Blue line trips were scheduled on Sunday 6 December, and how many ran?" },
  { id: 3, question: "Which hours of the day lose the most trains across the whole network?" },
];

const json = (res: ServerResponse, status: number, body: unknown) => {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json");
  res.end(JSON.stringify(body));
};

function chicagoToday(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Chicago", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}

function live() {
  const now = Math.floor(Date.now() / 1000);
  const base = { service_date: chicagoToday(), now_ts: now, feed: { ok: true, rail_vehicles: 84, fetch_ts: now - 22 } };
  if (state.live === "empty") return { ...base, updated_ts: null, by_line: [], cells: [] };
  return {
    ...base,
    updated_ts: now - 540,
    by_line: [
      { route_id: "Red", scheduled: 118, ran: 111, ghosts: 7 },
      { route_id: "Blue", scheduled: 104, ran: 92, ghosts: 12 },
      { route_id: "Brn", scheduled: 52, ran: 47, ghosts: 5 },
      { route_id: "G", scheduled: 74, ran: 70, ghosts: 4 },
      { route_id: "Org", scheduled: 41, ran: 40, ghosts: 1 },
      { route_id: "P", scheduled: 38, ran: 37, ghosts: 1 },
      { route_id: "Pink", scheduled: 33, ran: 33, ghosts: 0 },
      { route_id: "Y", scheduled: 28, ran: 24, ghosts: 4 },
    ],
    cells: [
      { route_id: "Blue", direction_id: 0, start_hour: 13, scheduled: 6, ran: 4, ghosts: 2 },
      { route_id: "Red", direction_id: 1, start_hour: 13, scheduled: 9, ran: 8, ghosts: 1 },
      { route_id: "Blue", direction_id: 1, start_hour: 12, scheduled: 7, ran: 5, ghosts: 2 },
      { route_id: "Y", direction_id: 0, start_hour: 12, scheduled: 4, ran: 3, ghosts: 1 },
      { route_id: "Brn", direction_id: 0, start_hour: 11, scheduled: 5, ran: 4, ghosts: 1 },
      { route_id: "G", direction_id: 1, start_hour: 10, scheduled: 6, ran: 5, ghosts: 1 },
      { route_id: "Blue", direction_id: 0, start_hour: 9, scheduled: 8, ran: 6, ghosts: 2 },
      { route_id: "Red", direction_id: 0, start_hour: 8, scheduled: 12, ran: 10, ghosts: 2 },
      { route_id: "Brn", direction_id: 1, start_hour: 7, scheduled: 9, ran: 7, ghosts: 2 },
    ],
  };
}

/** A plausible answer, from the real findings (mock only: the real one comes from Claude over MongoDB). */
function answer(): string {
  const f = JSON.parse(readFileSync(FINDINGS, "utf8"));
  const blue = f.by_line.find((r: { route_id: string }) => r.route_id === "Blue");
  const brn = f.by_line_hour.find((r: { route_id: string; hour: number }) => r.route_id === "Brn" && r.hour === 7);
  const p = (x: number) => `${(x * 100).toFixed(1)} %`;
  return (
    `Blue lost the most trips this week: ${blue.ghosts} of ${blue.scheduled.toLocaleString("en-US")} scheduled trips never ran, ` +
    `a ghost rate of ${p(blue.ghost_rate)}. Yellow's rate is higher on paper, but most of it is a gap in the feed on the ` +
    `Skokie branch, not missing trains.\n\nThe worst single hour on any line was Brown at 7 AM: ` +
    `${Math.round(brn.ghost_rate * brn.scheduled)} of ${brn.scheduled} trips scheduled to start then never ran ` +
    `(${p(brn.ghost_rate)}). Blue's worst hour was 9 PM, when about one train in four went missing.\n\n` +
    `Across the network, late evening is the weakest stretch: from 9 PM to midnight Red, Green and Blue each lose ` +
    `more than one train in five in their worst hours, while the morning rush is worst on Brown and Orange.`
  );
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function ask(req: IncomingMessage, res: ServerResponse) {
  if (!req.headers["x-ask-token"]) return json(res, 401, { error: "ask token required" });
  res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", Connection: "keep-alive" });
  const send = (event: unknown) => res.write(`data: ${JSON.stringify(event)}\n\n`);
  const slow = state.ask === "slow";
  await sleep(700);
  send({ type: "tool", name: "aggregate", summary: "aggregate on scheduled_trips" });
  await sleep(slow ? 1400 : 900);
  send({ type: "tool", name: "aggregate", summary: "aggregate on observed_trips" });
  if (state.ask === "error") {
    await sleep(900);
    send({ type: "error", message: "The Ghost Hunter could not reach the database just now." });
    return res.end();
  }
  await sleep(slow ? 1400 : 900);
  send({ type: "tool", name: "find", summary: "find on feed_health" });
  await sleep(slow ? 1200 : 700);
  for (const word of answer().split(/(?<= )/)) {
    if (res.destroyed) return;
    send({ type: "text", delta: word });
    await sleep(slow ? 220 : 45);
  }
  send({ type: "done" });
  res.end();
}

const DECK = (w: number, h: number) => `<!doctype html>
<html><head><meta charset="utf-8"><title>Mock deck</title>
<style>
  body { margin: 0; background: #222; font: 14px system-ui; color: #ddd; }
  iframe { display: block; border: 0; width: ${w}px; height: ${h}px; }
  #bar { padding: 8px; display: flex; gap: 6px; flex-wrap: wrap; }
  #log { padding: 0 8px 8px; white-space: pre; font: 12px ui-monospace, monospace; }
</style></head>
<body>
<iframe id="app" src="/"></iframe>
<div id="bar"></div>
<div id="log"></div>
<script>
  const frame = document.getElementById("app");
  const log = (s) => (document.getElementById("log").textContent += s + "\\n");
  window.received = [];
  window.send = (m) => { frame.contentWindow.postMessage({ source: "ghost-deck", ...m }, location.origin); log("-> " + JSON.stringify(m)); };
  window.addEventListener("message", (e) => { if (e.source === frame.contentWindow) { window.received.push(e.data); log("<- " + JSON.stringify(e.data)); } });
  const steps = [["token", { type: "token", token: "dev-token" }], ...["findings","heatmap","days","twice","live","ask"].map((p) => ["show " + p, { type: "show", panel: p }]),
    ...[1, 2, 3].map((c) => ["ask " + c, { type: "ask", card: c }]), ["reset", { type: "reset" }]];
  for (const [label, m] of steps) { const b = document.createElement("button"); b.textContent = label; b.onclick = () => window.send(m); document.getElementById("bar").append(b); }
</script>
</body></html>`;

export function mockApi(): Plugin {
  return {
    name: "ghost-mock-api",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = new URL(req.url ?? "/", "http://mock");
        const route = `${req.method} ${url.pathname}`;
        switch (route) {
          case "GET /api/findings":
            res.setHeader("Content-Type", "application/json");
            return res.end(readFileSync(FINDINGS));
          case "GET /api/config":
            return json(res, 200, { deck_origins: [`http://${req.headers.host}`], cards: CARDS });
          case "GET /api/live":
            return state.live === "error" ? json(res, 503, { error: "live data unavailable" }) : json(res, 200, live());
          case "POST /api/ask":
            void ask(req, res);
            return;
          case "GET /__mock/state":
            for (const k of ["live", "ask"] as const) {
              const v = url.searchParams.get(k);
              if (v) state[k] = v;
            }
            return json(res, 200, state);
          case "GET /__mock/deck":
            res.setHeader("Content-Type", "text/html");
            return res.end(DECK(Number(url.searchParams.get("w") ?? 1280), Number(url.searchParams.get("h") ?? 720)));
          default:
            return next();
        }
      });
    },
  };
}
