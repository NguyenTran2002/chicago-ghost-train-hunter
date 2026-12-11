// By hour: line x scheduled start hour on the service day's clock (4 AM to 3 AM), as the deck's figure draws it.
// Cells with fewer than MIN_TRIPS scheduled trips over the window are left blank; a caveated line is faded.
import type { CSSProperties } from "react";
import type { Findings } from "../api";
import { caveats, hourName, lineName, lineOrder, pct, windowShort } from "../format";
import { PanelFrame } from "./PanelFrame";

const MIN_TRIPS = 12;
const VMAX = 0.3;
const HOURS = [...Array.from({ length: 20 }, (_, i) => i + 4), 0, 1, 2, 3];
const TICKS = [4, 8, 12, 16, 20, 0];
// The deck figures' amber ramp (charts.py AMBER_RAMP): four stops, evenly spaced, 0 to 30 %.
const RAMP = ["#f6efe0", "#e9c88a", "#b26b00", "#6b3f00"].map((hex) => [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16)));

export function rampColor(rate: number): string {
  const t = Math.min(1, Math.max(0, rate / VMAX)) * (RAMP.length - 1);
  const k = Math.min(RAMP.length - 2, Math.floor(t));
  const f = t - k;
  const [r, g, b] = RAMP[k].map((v, j) => Math.round(v + (RAMP[k + 1][j] - v) * f));
  return `rgb(${r} ${g} ${b})`;
}

const W = 1696;
const LABEL_W = 196;
const TOP = 86; // room for the scale
const ROW = 64;
const GAP = 4;

export function Heatmap({ findings }: { findings: Findings }) {
  const order = lineOrder(findings);
  const notes = caveats(findings);
  const pitch = (W - LABEL_W) / HOURS.length;
  const cell = new Map(findings.by_line_hour.map((r) => [`${r.route_id}:${r.hour}`, r]));
  const shown = (id: string, hour: number) => {
    const r = cell.get(`${id}:${hour}`);
    return r && r.scheduled >= MIN_TRIPS && r.ghost_rate !== null ? r : null;
  };
  // Direct labels: the three worst cells, outside the caveated lines.
  const worst = order
    .filter((id) => !notes.has(id))
    .flatMap((id) => HOURS.map((h) => shown(id, h)).filter((r) => r !== null))
    .sort((a, b) => (b.ghost_rate ?? 0) - (a.ghost_rate ?? 0))
    .slice(0, 3)
    .map((r) => `${r.route_id}:${r.hour}`);
  const height = TOP + order.length * ROW + 60;
  const scaleX = W - 440;
  const caveatNames = [...notes.keys()].map(lineName).join(", ");

  return (
    <PanelFrame
      title="By hour of the day"
      lead={`Scheduled trips that never ran, by line and scheduled start hour, ${windowShort(findings.window)}`}
      note={`Blank: fewer than ${MIN_TRIPS} trips in that hour all week.${caveatNames ? `  ${caveatNames}: mostly a feed gap` : ""}`}
    >
      <svg className="hm" width={W} height={height} viewBox={`0 0 ${W} ${height}`} role="img" aria-label="Ghost rate by line and hour">
        <defs>
          <linearGradient id="hm-ramp">
            {RAMP.map((_, k) => (
              <stop key={k} offset={k / (RAMP.length - 1)} stopColor={rampColor((k / (RAMP.length - 1)) * VMAX)} />
            ))}
          </linearGradient>
        </defs>
        {/* the scale, top right */}
        <rect x={scaleX} y={34} width={440} height={14} fill="url(#hm-ramp)" />
        {[0, 0.1, 0.2, 0.3].map((v) => (
          <text key={v} className="hm-scale" x={scaleX + (v / VMAX) * 440} y={22} textAnchor={v === 0 ? "start" : v === 0.3 ? "end" : "middle"}>
            {v === 0.3 ? "30 % +" : `${Math.round(v * 100)} %`}
          </text>
        ))}

        {order.map((id, i) => {
          const y = TOP + i * ROW;
          const faded = notes.has(id);
          return (
            <g key={id}>
              <text className={`hm-name${faded ? " is-caveat" : ""}`} x={LABEL_W - 22} y={y + ROW / 2} textAnchor="end" dominantBaseline="central">
                {lineName(id)}
              </text>
              {HOURS.map((h, j) => {
                const r = shown(id, h);
                if (!r) return null;
                const x = LABEL_W + j * pitch;
                const rate = r.ghost_rate ?? 0;
                const key = `${id}:${h}`;
                const labelled = worst.includes(key);
                return (
                  <g key={h} className="hm-cell" style={{ "--c": j } as CSSProperties}>
                    <rect x={x + GAP / 2} y={y + GAP / 2} width={pitch - GAP} height={ROW - GAP} fill={rampColor(rate)} opacity={faded ? 0.4 : 1}>
                      <title>{`${lineName(id)}, ${hourName(h)}: ${pct(rate)} of ${r.scheduled} trips`}</title>
                    </rect>
                    {labelled ? (
                      <text
                        className="hm-label"
                        x={x + pitch / 2}
                        y={y + ROW / 2 + 1}
                        textAnchor="middle"
                        dominantBaseline="central"
                        style={{ fill: rate > 0.17 ? "#ffffff" : "var(--ink)" }}
                      >
                        {Math.round(rate * 100)}
                      </text>
                    ) : null}
                  </g>
                );
              })}
            </g>
          );
        })}

        {TICKS.map((h) => (
          <text key={h} className="hm-hour" x={LABEL_W + (HOURS.indexOf(h) + 0.5) * pitch} y={TOP + order.length * ROW + 44} textAnchor="middle">
            {hourName(h)}
          </text>
        ))}
      </svg>
    </PanelFrame>
  );
}
