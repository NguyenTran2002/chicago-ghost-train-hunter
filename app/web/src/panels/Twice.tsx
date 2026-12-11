// Ask it twice: the weekly ghost rate per line from the DuckDB SQL path next to the MongoDB MQL path, with a
// check where they agree exactly.
import type { CSSProperties } from "react";
import type { Findings } from "../api";
import { lineName, lineOrder, pct } from "../format";
import { PanelFrame } from "./PanelFrame";

function Check() {
  return (
    <svg width="34" height="34" viewBox="0 0 34 34" aria-label="agree">
      <path className="tw-check" d="M7 18 L14 25 L28 9" pathLength={1} fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function Twice({ findings }: { findings: Findings }) {
  const order = lineOrder(findings);
  const sql = findings.twice.sql ?? {};
  const mql = findings.twice.mql ?? {};
  const rows = order.map((id) => {
    const a = sql[id] ?? null;
    const b = mql[id] ?? null;
    return { id, a, b, agree: a !== null && b !== null && a === b };
  });
  const agreeing = rows.filter((r) => r.agree).length;

  return (
    <PanelFrame
      title="Ask it twice"
      lead="The weekly ghost rate per line, computed down two independent paths that share only the raw data"
      note="Shown to four decimals of a percent. A check: the two paths agree exactly"
    >
      <div className="tw">
        <div className="tw-table" role="table" aria-label="SQL and MQL ghost rates by line">
          <div className="tw-th">Line</div>
          <div className="tw-th num">
            DuckDB<code>SQL</code>
          </div>
          <div className="tw-th num">
            MongoDB<code>MQL</code>
          </div>
          <div className="tw-th" />
          {rows.map((r, i) => {
            const style = { "--i": i } as CSSProperties;
            return [
              <div className="tw-name" key={`${r.id}-n`}>
                {lineName(r.id)}
              </div>,
              <div className="tw-num" key={`${r.id}-a`} style={style}>
                {pct(r.a, 4)}
              </div>,
              <div className="tw-num mql" key={`${r.id}-b`} style={style}>
                {pct(r.b, 4)}
              </div>,
              <div className="tw-ok" key={`${r.id}-ok`} style={style}>
                {r.agree ? <Check /> : <span className="tw-differs">{r.a === null || r.b === null ? "pending" : "differs"}</span>}
              </div>,
            ];
          })}
        </div>
        <aside className="tw-side">
          <div className="tw-stat">
            {agreeing}
            <small>of {rows.length}</small>
          </div>
          <div className="tw-stat-label">lines agree exactly</div>
          <div className="tw-paths">
            <p className="tw-path">
              <b>DuckDB SQL</b>
              One query over the raw Parquet archive and the GTFS schedule files
            </p>
            <p className="tw-path">
              <b>MongoDB MQL</b>
              An aggregation over trips replayed through the live collector's own code
            </p>
          </div>
        </aside>
      </div>
    </PanelFrame>
  );
}
