// Line names, the row order every panel shares, and number and time formatting.
import type { Findings } from "./api";

export const NAMES: Record<string, string> = {
  Red: "Red",
  Blue: "Blue",
  Brn: "Brown",
  G: "Green",
  Org: "Orange",
  P: "Purple",
  Pink: "Pink",
  Y: "Yellow",
};
export const lineName = (id: string) => NAMES[id] ?? id;

/** Lines by weekly ghost rate, highest first: the row order of every panel (as the deck's figures). */
export function lineOrder(findings: Findings): string[] {
  return [...findings.by_line].sort((a, b) => (b.ghost_rate ?? 0) - (a.ghost_rate ?? 0)).map((r) => r.route_id);
}

/** Lines with a caveat in findings.json (Yellow's feed gap), with the note. */
export function caveats(findings: Findings): Map<string, string> {
  return new Map(findings.caveats.map((c) => [c.route_id, c.note]));
}

const NBSP = " ";

/** 0.126244 -> "12.6 %" (a no-break space, as the deck's figures set it). */
export function pct(rate: number | null | undefined, digits = 1): string {
  if (rate === null || rate === undefined || Number.isNaN(rate)) return "–";
  return `${(rate * 100).toFixed(digits)}${NBSP}%`;
}

export const count = (n: number) => n.toLocaleString("en-US");

const DAY = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTH = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function parts(isoDate: string) {
  const [y, m, d] = isoDate.split("-").map(Number);
  const weekday = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
  return { y, m, d, weekday };
}

/** "2026-12-05" -> "Saturday 5 December" */
export function longDate(isoDate: string): string {
  const p = parts(isoDate);
  return `${DAY[p.weekday]} ${p.d} ${MONTH[p.m - 1]}`;
}

/** "2026-12-05" -> "Sa 5" */
export function shortDay(isoDate: string): string {
  const p = parts(isoDate);
  return `${DAY[p.weekday].slice(0, 3)} ${p.d}`;
}

/** The analysis window, "Saturday 5 to Thursday 10 December 2026". */
export function windowText(w: { from: string; to: string }): string {
  const a = parts(w.from);
  const b = parts(w.to);
  const from = a.m === b.m ? `${DAY[a.weekday]} ${a.d}` : longDate(w.from);
  return `${from} to ${longDate(w.to)} ${b.y}`;
}

/** The analysis window, short: "5 to 10 December 2026". */
export function windowShort(w: { from: string; to: string }): string {
  const a = parts(w.from);
  const b = parts(w.to);
  const from = a.m === b.m ? `${a.d}` : `${a.d} ${MONTH[a.m - 1]}`;
  return `${from} to ${b.d} ${MONTH[b.m - 1]} ${b.y}`;
}

/** 13 -> "1 PM", 0 -> "Midnight", 12 -> "Noon" */
export function hourName(hour: number): string {
  if (hour === 0) return "Midnight";
  if (hour === 12) return "Noon";
  return hour < 12 ? `${hour} AM` : `${hour - 12} PM`;
}

const chicagoTime = new Intl.DateTimeFormat("en-US", { timeZone: "America/Chicago", hour: "numeric", minute: "2-digit" });
/** Unix seconds -> "2:31 PM" in Chicago. */
export const clock = (unixSeconds: number) => chicagoTime.format(new Date(unixSeconds * 1000));
