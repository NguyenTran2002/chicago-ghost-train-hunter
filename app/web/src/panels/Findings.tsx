// By line: the weekly ghost rate of every line, ranked, as the deck's figure draws it.
import type { CSSProperties } from "react";
import type { Findings as FindingsData } from "../api";
import { caveats, count, lineName, lineOrder, pct, windowText } from "../format";
import { PanelFrame } from "./PanelFrame";

export function Findings({ findings }: { findings: FindingsData }) {
  const order = lineOrder(findings);
  const notes = caveats(findings);
  const rows = order.map((id) => findings.by_line.find((r) => r.route_id === id)!);
  const top = Math.max(...rows.map((r) => r.ghost_rate ?? 0)) || 1;
  const scale = top * 1.86; // the longest bar takes a little over half the track, leaving room for its labels

  return (
    <PanelFrame
      title="Ghost rate by line"
      lead={`Scheduled trips that never ran, ${windowText(findings.window)}`}
      note="Count-based ghost rate: a lower bound"
    >
      <div className="bl" role="list">
        {rows.map((r, i) => {
          const caveat = notes.has(r.route_id);
          return (
            <div className="bl-row" role="listitem" key={r.route_id} style={{ "--i": i } as CSSProperties}>
              <div className={`bl-name${caveat ? " is-caveat" : ""}`}>{lineName(r.route_id)}</div>
              <div className="bl-track">
                <div
                  className={`bl-bar${caveat ? " is-caveat" : ""}`}
                  style={{ width: `${((r.ghost_rate ?? 0) / scale) * 100}%` }}
                />
                <span className="bl-value">{pct(r.ghost_rate)}</span>
                <span className="bl-detail">
                  {count(r.ghosts)} of {count(r.scheduled)} trips
                  {caveat ? "\u2002·\u2002mostly a feed gap" : ""}
                </span>
              </div>
            </div>
          );
        })}
        {notes.size > 0 ? (
        <div className="caveat-notes">
          {[...notes].map(([id, note]) => (
            <p className="caveat-note" key={id}>
              <span className="caveat-swatch" aria-hidden="true" />
              <span>{note}</span>
            </p>
          ))}
        </div>
        ) : null}
      </div>
    </PanelFrame>
  );
}
