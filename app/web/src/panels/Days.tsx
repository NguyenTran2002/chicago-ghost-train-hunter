// By day: for every line, the week day by day (one line on a shared scale, the weekend shaded), then its rate on
// weekdays, on Saturday and on Sunday.
import type { CSSProperties } from "react";
import type { Findings } from "../api";
import { caveats, lineName, lineOrder, pct, shortDay } from "../format";
import { PanelFrame } from "./PanelFrame";

const SPARK_W = 840;
const SPARK_H = 72;
const PAD_X = 70; // the first and last day sit this far in from the ends
const PAD_TOP = 13; // the highest point's dot clears the row above
const PAD_BOTTOM = 9; // zero sits just above the row's hairline

const isWeekend = (iso: string) => {
  const [y, m, d] = iso.split("-").map(Number);
  const day = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
  return day === 0 || day === 6;
};

export function Days({ findings }: { findings: Findings }) {
  const order = lineOrder(findings);
  const notes = caveats(findings);
  const dates = [...new Set(findings.by_day.map((r) => r.service_date))].sort();
  const rate = new Map(findings.by_day.map((r) => [`${r.route_id}:${r.service_date}`, r.ghost_rate]));
  const byType = new Map(findings.by_day_type.map((r) => [`${r.route_id}:${r.day_type}`, r.ghost_rate]));
  const peak = Math.max(0.05, ...findings.by_day.map((r) => r.ghost_rate ?? 0));
  const ymax = Math.ceil(peak / 0.05) * 0.05;
  const step = dates.length > 1 ? (SPARK_W - 2 * PAD_X) / (dates.length - 1) : 0;
  const xAt = (k: number) => PAD_X + k * step;
  const yAt = (v: number) => SPARK_H - PAD_BOTTOM - (v / ymax) * (SPARK_H - PAD_TOP - PAD_BOTTOM);
  // The weekend band: from halfway before the first weekend day to halfway after the last.
  const weekend = dates.map((d, k) => (isWeekend(d) ? k : -1)).filter((k) => k >= 0);
  const band = weekend.length ? { x0: Math.max(0, xAt(weekend[0]) - step / 2), x1: Math.min(SPARK_W, xAt(weekend[weekend.length - 1]) + step / 2) } : null;
  const caveatNames = [...notes.keys()].map(lineName).join(", ");

  return (
    <PanelFrame
      title="Day by day"
      lead="Each line's ghost rate through the week, and weekdays against the weekend"
      note={`Every row on the same scale, 0 to ${Math.round(ymax * 100)} %. Weekdays: Monday to Thursday.${caveatNames ? `  ${caveatNames}: mostly a feed gap` : ""}`}
    >
      <div className="dd">
        <div className="dd-head">
          <div />
          <div className="dd-days">
            {dates.map((d, k) => (
              <span key={d} style={{ left: xAt(k) }}>
                {shortDay(d)}
              </span>
            ))}
          </div>
          <div className="dd-num">Weekdays</div>
          <div className="dd-num">Saturday</div>
          <div className="dd-num">Sunday</div>
        </div>
        {order.map((id, i) => {
          const caveat = notes.has(id);
          const points = dates.map((d, k) => ({ d, k, v: rate.get(`${id}:${d}`) })).filter((p) => p.v !== null && p.v !== undefined) as {
            d: string;
            k: number;
            v: number;
          }[];
          const path = points.map((p, n) => `${n ? "L" : "M"}${xAt(p.k).toFixed(1)} ${yAt(p.v).toFixed(1)}`).join(" ");
          const c = caveat ? " is-caveat" : "";
          return (
            <div className="dd-row" key={id} style={{ "--i": i } as CSSProperties}>
              <div className={`dd-name${c}`}>{lineName(id)}</div>
              <div>
                <svg className="dd-spark" width={SPARK_W} height={SPARK_H} viewBox={`0 0 ${SPARK_W} ${SPARK_H}`} aria-hidden="true">
                  {band ? <rect x={band.x0} y={0} width={band.x1 - band.x0} height={SPARK_H} style={{ fill: "rgba(var(--sh), 0.055)" }} /> : null}
                  <path className={`dd-line${c}`} d={path} pathLength={1} />
                  {points.map((p) => (
                    <circle key={p.d} className={`dd-dot${c}`} cx={xAt(p.k)} cy={yAt(p.v)} r={7}>
                      <title>{`${lineName(id)}, ${shortDay(p.d)}: ${pct(p.v)}`}</title>
                    </circle>
                  ))}
                </svg>
              </div>
              <div className={`dd-num${c}`}>{pct(byType.get(`${id}:weekday`))}</div>
              <div className={`dd-num${c}`}>{pct(byType.get(`${id}:saturday`))}</div>
              <div className={`dd-num${c}`}>{pct(byType.get(`${id}:sunday`))}</div>
            </div>
          );
        })}
      </div>
    </PanelFrame>
  );
}
