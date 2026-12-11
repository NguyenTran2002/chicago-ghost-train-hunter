// Today, live: for the hours reported so far today, the trips scheduled against the trains that ran, per line,
// and the latest hours with missing trains. Polled every 30 s while the panel is shown (the server caches 30 s).
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { getLive, type Live as LiveData } from "../api";
import { clock, count, hourName, lineName, longDate } from "../format";
import { PanelFrame, QuietState } from "./PanelFrame";

export const LIVE_EVERY_MS = 30_000;
const CTA_ORDER = ["Red", "Blue", "Brn", "G", "Org", "P", "Pink", "Y"];

export type LiveState =
  | { status: "loading" }
  | { status: "ok"; data: LiveData; checkedAt: number }
  | { status: "unavailable"; checkedAt: number };

/** Poll /api/live every 30 s while `active`, at once on becoming active. Keeps the last state between visits. */
export function useLive(active: boolean): LiveState {
  const [state, setState] = useState<LiveState>({ status: "loading" });
  const last = useRef(0);
  useEffect(() => {
    if (!active) return;
    let stopped = false;
    const ctrl = new AbortController();
    const tick = async () => {
      try {
        const data = await getLive(ctrl.signal);
        if (stopped) return;
        last.current = Date.now();
        setState({ status: "ok", data, checkedAt: Date.now() / 1000 });
      } catch {
        if (stopped) return;
        last.current = Date.now();
        setState({ status: "unavailable", checkedAt: Date.now() / 1000 });
      }
    };
    // Coming back within a few seconds of the last check shows what is there; otherwise check now.
    if (Date.now() - last.current >= 5_000) void tick();
    const timer = window.setInterval(tick, LIVE_EVERY_MS);
    return () => {
      stopped = true;
      ctrl.abort();
      window.clearInterval(timer);
    };
  }, [active]);
  return state;
}

function today(): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Chicago", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  return parts; // en-CA formats as YYYY-MM-DD
}

function feedText(data: LiveData): string {
  if (!data.feed) return "No feed check yet today";
  return data.feed.ok
    ? `Feed up: ${count(data.feed.rail_vehicles)} trains reporting at ${clock(data.feed.fetch_ts)}`
    : `Feed down at ${clock(data.feed.fetch_ts)}`;
}

export function Live({ state, order }: { state: LiveState; order: string[] | null }) {
  const date = state.status === "ok" ? state.data.service_date : today();
  const lead = `${longDate(date)}: scheduled trips against trains that ran, for the hours reported so far`;

  if (state.status === "loading") {
    return (
      <PanelFrame title="Today, live" lead={lead} note="Refreshes every 30 seconds">
        <QuietState title="Reading today's data…" />
      </PanelFrame>
    );
  }
  if (state.status === "unavailable") {
    return (
      <PanelFrame title="Today, live" lead={lead} note={`Checked ${clock(state.checkedAt)}. Refreshes every 30 seconds`}>
        <QuietState title="Live data is unavailable just now">
          <p className="state-text">The week's findings are unaffected. This panel tries again every 30 seconds.</p>
        </QuietState>
      </PanelFrame>
    );
  }

  const { data } = state;
  const note = (
    <>
      <span className="pulse" aria-hidden="true" />
      {feedText(data)}. Checked {clock(state.checkedAt)}, every 30 seconds
    </>
  );

  if (data.by_line.length === 0) {
    return (
      <PanelFrame title="Today, live" lead={lead} note={note}>
        <QuietState title="No hours reported yet today">
          <p className="state-text">
            Live ghost cells appear about an hour after each hour closes, once the collector has watched the whole hour.
          </p>
        </QuietState>
      </PanelFrame>
    );
  }

  const rank = order ?? CTA_ORDER;
  const lines = [...data.by_line].sort((a, b) => rank.indexOf(a.route_id) - rank.indexOf(b.route_id));
  const total = lines.reduce((t, r) => ({ scheduled: t.scheduled + r.scheduled, ran: t.ran + r.ran, ghosts: t.ghosts + r.ghosts }), {
    scheduled: 0,
    ran: 0,
    ghosts: 0,
  });
  const widest = Math.max(1, ...lines.map((r) => r.scheduled));

  return (
    <PanelFrame title="Today, live" lead={lead} note={note}>
      <div className="lv">
        <div>
          <div className="lv-stats">
            <div className="lv-stat">
              <b>{count(total.scheduled)}</b>
              <span>scheduled</span>
            </div>
            <div className="lv-stat">
              <b>{count(total.ran)}</b>
              <span>
                <i className="swatch quiet" aria-hidden="true" />
                ran
              </span>
            </div>
            <div className="lv-stat">
              <b>{count(total.ghosts)}</b>
              <span>
                <i className="swatch amber" aria-hidden="true" />
                never ran
              </span>
            </div>
          </div>
          {lines.map((r, i) => (
            <div className="lv-row" key={r.route_id} style={{ "--i": i } as CSSProperties}>
              <div className="lv-name">{lineName(r.route_id)}</div>
              <div className="lv-track">
                <div className="lv-bar" style={{ width: `${(r.scheduled / widest) * 100}%` }}>
                  <div className="lv-ran" style={{ flex: Math.max(0, r.scheduled - r.ghosts) }} />
                  <div className="lv-ghost" style={{ flex: r.ghosts }} />
                </div>
              </div>
              <div className="lv-count">
                <b>{count(r.ghosts)}</b>
                of {count(r.scheduled)} never ran
              </div>
            </div>
          ))}
        </div>
        <aside className="lv-side">
          <h2>Latest hours with missing trains</h2>
          {data.cells.length === 0 ? (
            <p className="state-text quiet">None so far today.</p>
          ) : (
            <ul className="lv-cells">
              {data.cells.slice(0, 12).map((c, i) => (
                <li key={`${c.route_id}-${c.direction_id}-${c.start_hour}`} style={{ "--i": i } as CSSProperties}>
                  <span className="when">{hourName(c.start_hour)}</span>
                  <span className="what">
                    {lineName(c.route_id)}
                    <small>direction {c.direction_id}</small>
                  </span>
                  <span className="gone">
                    <b>{c.ghosts}</b>of {c.scheduled}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>
    </PanelFrame>
  );
}
