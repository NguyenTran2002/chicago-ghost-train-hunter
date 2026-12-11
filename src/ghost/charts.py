"""The look of the EDA and deck figures, and the deck figures themselves.

The deck's look: a daylight paper page, soft ink, hairlines and whitespace, and one accent. Ghost Train's accent is
amber, and amber always means the same thing: trains that were scheduled and did not run (or a gap they leave).
Everything else is ink. Each deck figure is a full 16:9 slide (1920 x 1080), laid out on the deck's margins, with a
takeaway title, one line saying what is plotted, and the CTA credit line.

Fonts: the deck's faces (Shippori Mincho, Zen Kaku Gothic New) when installed, else the deck's own fallbacks
(Hiragino Mincho ProN, Hiragino Sans on macOS), else DejaVu. Analysis only: matplotlib is a dev dependency.
"""

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap

from ghost.config import REPO_ROOT

PAPER = "#f2f1ec"
INK = "#1f1e1b"     # true ink: 15:1 on the paper
INK_2 = "#4a4843"   # soft ink: most text
INK_3 = "#66635c"   # quiet ink: notes, the credit line
LINE = (31 / 255, 30 / 255, 27 / 255, 0.16)  # hairlines
QUIET = "#cbc7bd"   # a mark that is context, not the point
AMBER = "#b26b00"   # Ghost Train's one accent: 3.7:1 on the paper, for marks (text stays in ink)
AMBER_TINT = "#e8cf9f"  # a caveated amber mark (Yellow)
AMBER_RAMP = LinearSegmentedColormap.from_list("amber", ["#f6efe0", "#e9c88a", AMBER, "#6b3f00"])
CREDIT = "Data provided by Chicago Transit Authority"
NAMES = {"Red": "Red", "Blue": "Blue", "Brn": "Brown", "G": "Green", "Org": "Orange", "P": "Purple", "Pink": "Pink",
         "Y": "Yellow"}
FIG_DIR = REPO_ROOT / "docs" / "figures"

W, H, DPI = 1920, 1080, 150  # the deck's stage, in pixels
MARGIN_X, TOP = 112, 92      # the deck's margins
_MINCHO = ["Shippori Mincho", "Hiragino Mincho ProN", "Noto Serif CJK JP", "DejaVu Serif"]
_GOTHIC = ["Zen Kaku Gothic New", "Hiragino Sans", "Helvetica Neue", "DejaVu Sans"]


def _installed(chain: list[str]) -> list[str]:
    """The first installed face of the chain, with DejaVu Sans (matplotlib's own) behind it for missing glyphs."""
    have = {f.name for f in font_manager.fontManager.ttflist}
    return [f for f in chain if f in have][:1] + ["DejaVu Sans"]


MINCHO = _installed(_MINCHO)
GOTHIC = _installed(_GOTHIC)
# Mincho text at the deck's weight (Shippori 500); Hiragino Mincho ships only W3 and W6, so its lighter W3
MKW = {"family": MINCHO[:1], "weight": 500 if MINCHO[0] == "Shippori Mincho" else 300 if "Hiragino" in MINCHO[0]
       else "normal"}


def pt(px: float) -> float:
    """Stage pixels to points at the export resolution."""
    return px * 72 / DPI


def use_look(inline_dpi: int = 72) -> None:
    """Set matplotlib to the deck's look. `inline_dpi` keeps the notebook's embedded images light; `save` always
    writes the full 1920 x 1080."""
    plt.rcParams.update({
        "figure.facecolor": PAPER, "axes.facecolor": PAPER, "savefig.facecolor": PAPER,
        "figure.dpi": inline_dpi,
        "font.family": GOTHIC, "font.size": pt(28), "text.color": INK_2,
        "axes.edgecolor": LINE, "axes.linewidth": pt(1.5), "axes.labelcolor": INK_3,
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "axes.grid": False, "grid.color": LINE, "grid.linewidth": pt(1.5),
        "xtick.color": INK_3, "ytick.color": INK_2, "xtick.labelsize": pt(28), "ytick.labelsize": pt(30),
        "xtick.major.size": 0, "ytick.major.size": 0, "xtick.major.pad": 8, "ytick.major.pad": 10,
        "legend.frameon": False, "legend.fontsize": pt(28),
        "svg.fonttype": "none",
    })


def slide(title: str, lead: str, note: str | None = None) -> plt.Figure:
    """A 16:9 figure laid out like a deck slide: title, one lead line, the credit line (and a note) in the footer."""
    fig = plt.figure(figsize=(W / DPI, H / DPI))  # shown at the notebook's dpi; `save` writes 1920 x 1080
    x0 = MARGIN_X / W
    fig.text(x0, 1 - TOP / H, title, **MKW, size=pt(66), color=INK, va="top")
    fig.text(x0, 1 - (TOP + 104) / H, lead, size=pt(34), color=INK_2, va="top")
    fig.text(x0, 44 / H, CREDIT, size=pt(24), color=INK_3, va="baseline")
    if note:
        fig.text(1 - x0, 44 / H, note, size=pt(24), color=INK_3, va="baseline", ha="right")
    return fig


def body(fig: plt.Figure, left: float = 300, right: float = MARGIN_X, top: float = 300, bottom: float = 150,
         **kw) -> plt.Axes:
    """An axes placed in stage pixels (distances from the slide's edges)."""
    return fig.add_axes((left / W, bottom / H, 1 - (left + right) / W, 1 - (top + bottom) / H), **kw)


def save(fig: plt.Figure, name: str) -> str:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    path = FIG_DIR / f"{name}.png"
    fig.savefig(path, dpi=DPI, metadata={"Software": None})
    return path.relative_to(REPO_ROOT).as_posix()  # relative: notebook outputs carry no local paths


def pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:.{digits}f} %"


def _quiet_label(ax: plt.Axes, routes: list, caveat_route: str) -> None:
    """The caveated line's label in quiet ink (its marks are tinted)."""
    for label, r in zip(ax.get_yticklabels(), routes):
        if (r["route_id"] if isinstance(r, dict) else r) == caveat_route:
            label.set_color(INK_3)


def line_order(by_line: list[dict]) -> list[str]:
    """Lines by weekly ghost rate, highest first: the row order of every chart."""
    return [r["route_id"] for r in sorted(by_line, key=lambda r: -(r["ghost_rate"] or 0))]


# -- Deck figures ------------------------------------------------------------------------------------------------------

def fig_by_line(by_line: list[dict], caveat_route: str = "Y") -> plt.Figure:
    """Weekly ghost rate per line: amber bars, ranked; the caveated line in a pale tint."""
    rows = sorted(by_line, key=lambda r: -(r["ghost_rate"] or 0))
    fig = slide("Blue and Brown lose about one train in eight",
                "Scheduled trips that never ran, by line, Saturday 5 to Thursday 10 December 2026",
                "Count-based ghost rate: a lower bound")
    ax = body(fig, left=300, right=MARGIN_X, top=290, bottom=140)
    y = np.arange(len(rows))
    rates = [r["ghost_rate"] for r in rows]
    colors = [AMBER_TINT if r["route_id"] == caveat_route else AMBER for r in rows]
    ax.barh(y, rates, height=0.52, color=colors, linewidth=0)
    ax.set_yticks(y, [NAMES[r["route_id"]] for r in rows], size=pt(34))
    _quiet_label(ax, rows, caveat_route)
    ax.set_xlim(0, max(rates) * 1.86)
    ax.set_ylim(len(rows) - 0.5, -0.5)
    ax.set_xticks([])
    ax.spines["bottom"].set_visible(False)
    ax.axvline(0, color=INK_3, linewidth=pt(2))
    for yi, r in zip(y, rows):
        x = r["ghost_rate"]
        t = ax.annotate(pct(x), (x, yi), xytext=(14, 0), textcoords="offset points", va="center",
                        **MKW, size=pt(36), color=INK)
        detail = f"{r['ghosts']:,} of {r['scheduled']:,} trips"
        if r["route_id"] == caveat_route:
            detail += "  ·  mostly a feed gap"
        ax.annotate(detail, (1, 0.5), xycoords=t, xytext=(16, 0), textcoords="offset points", va="center",
                    size=pt(26), color=INK_3)
    return fig


def fig_heatmap(by_line_hour: list[dict], order: list[str], min_trips: int = 12, caveat_route: str = "Y"
                ) -> plt.Figure:
    """Line x scheduled start hour, on the service day's clock (4 AM to 3 AM). Cells with fewer than `min_trips`
    scheduled trips over the window are left blank; the caveated line is drawn faded."""
    hours = list(range(4, 24)) + list(range(0, 4))
    grid = np.full((len(order), len(hours)), np.nan)
    for r in by_line_hour:
        if r["route_id"] in order and r["scheduled"] >= min_trips and r["ghost_rate"] is not None:
            grid[order.index(r["route_id"]), hours.index(r["hour"])] = r["ghost_rate"]
    fig = slide("Morning rush on Brown and Orange, late night on Red",
                "Scheduled trips that never ran, by line and scheduled start hour, 5 to 10 December 2026",
                f"Blank: fewer than {min_trips} trips in that hour all week.  Yellow: mostly a feed gap")
    ax = body(fig, left=230, right=MARGIN_X, top=372, bottom=196)
    vmax = 0.30
    mesh = {"cmap": AMBER_RAMP, "vmin": 0, "vmax": vmax, "edgecolors": PAPER, "linewidth": pt(4)}
    faded = np.array([[r == caveat_route] * len(hours) for r in order])
    m = ax.pcolormesh(np.ma.masked_where(np.isnan(grid) | faded, grid), **mesh)
    ax.pcolormesh(np.ma.masked_where(np.isnan(grid) | ~faded, grid), alpha=0.4, **mesh)
    ax.set_xlim(0, len(hours))
    ax.set_ylim(len(order), 0)
    ax.set_yticks(np.arange(len(order)) + 0.5, [NAMES[r] for r in order], size=pt(32))
    _quiet_label(ax, order, caveat_route)
    labels = {4: "4 AM", 8: "8 AM", 12: "Noon", 16: "4 PM", 20: "8 PM", 0: "Midnight"}
    ax.set_xticks([hours.index(h) + 0.5 for h in labels], list(labels.values()))
    ax.spines["bottom"].set_visible(False)
    # direct labels: the three worst cells, outside the caveated line
    cells = [(grid[i, j], i, j) for i in range(len(order)) for j in range(len(hours))
             if order[i] != caveat_route and not np.isnan(grid[i, j])]
    for v, i, j in sorted(cells, reverse=True)[:3]:
        ax.text(j + 0.5, i + 0.52, f"{v * 100:.0f}", ha="center", va="center", **MKW, size=pt(30),
                color="#ffffff" if v > 0.17 else INK)
    cax = fig.add_axes((1 - (MARGIN_X + 480) / W, 1 - 338 / H, 440 / W, 14 / H))
    cb = fig.colorbar(m, cax=cax, orientation="horizontal", ticks=[0, 0.1, 0.2, 0.3])
    cb.outline.set_visible(False)
    cb.ax.xaxis.set_ticks_position("top")
    cb.ax.set_xticklabels(["0 %", "10 %", "20 %", "30 % +"], size=pt(24), color=INK_3)
    cb.ax.tick_params(length=0, pad=6)
    return fig


def fig_day_type(by_day_type: list[dict], order: list[str], caveat_route: str = "Y") -> plt.Figure:
    """Small multiples: weekdays, Saturday, Sunday, each with one bar per line on a shared scale."""
    panels = [("weekday", "Weekdays (Mon to Thu)"), ("saturday", "Saturday"), ("sunday", "Sunday")]
    rate = {(r["day_type"], r["route_id"]): r["ghost_rate"] for r in by_day_type}
    fig = slide("Sunday was the worst day for Blue and Green",
                "Scheduled trips that never ran, by line and type of day, 5 to 10 December 2026",
                "One Saturday and one Sunday in the window.  Yellow: mostly a feed gap")
    left, gap, width = 270, 70, (W - 270 - MARGIN_X - 2 * 70) / 3
    vmax = max(v for v in rate.values() if v is not None) * 1.3
    y = np.arange(len(order))
    for k, (day_type, label) in enumerate(panels):
        x0 = left + k * (width + gap)
        ax = body(fig, left=x0, right=W - (x0 + width), top=360, bottom=140)
        vals = [rate.get((day_type, r)) or 0 for r in order]
        ax.barh(y, vals, height=0.5, color=[AMBER_TINT if r == caveat_route else AMBER for r in order],
                linewidth=0)
        ax.set_xlim(0, vmax)
        ax.set_ylim(len(order) - 0.5, -0.5)
        ax.set_xticks([])
        ax.spines["bottom"].set_visible(False)
        ax.axvline(0, color=INK_3, linewidth=pt(2))
        ax.set_title(label, loc="left", **MKW, size=pt(36), color=INK, pad=22)
        if k == 0:
            ax.set_yticks(y, [NAMES[r] for r in order], size=pt(32))
            _quiet_label(ax, order, caveat_route)
        else:
            ax.set_yticks([])
        for yi, v in zip(y, vals):
            ax.text(v, yi, f"  {pct(v)}", va="center", **MKW, size=pt(28), color=INK)
    return fig


def fig_mislabel(green: "pd.DataFrame", weekday_ids: int, unmatched: int) -> plt.Figure:  # noqa: F821
    """Green line by day: the rate trip-id matching would give (quiet) next to the count-based rate (amber)."""
    days = list(green["service_date"])
    labels = [d.strftime("%a %-d") for d in days]
    by_id, count = list(green["by_trip_id"]), list(green["count_based"])
    fig = slide("On Saturday, Green trains carried weekday trip ids",
                "Green line ghost rate by day: matching trip ids, against counting trains per hour",
                "Counting trains per hour (amber) is the rate this project reports")
    ax = body(fig, left=200, right=660, top=330, bottom=170)
    x = np.arange(len(days))
    w = 0.36
    ax.bar(x - w / 2 - 0.01, by_id, width=w, color=QUIET, linewidth=0, label="Matching trip ids")
    ax.bar(x + w / 2 + 0.01, count, width=w, color=AMBER, linewidth=0, label="Counting trains per hour")
    ax.set_xticks(x, labels, size=pt(30), color=INK_2)
    ax.set_yticks([0, 0.1, 0.2, 0.3, 0.4], ["0", "10 %", "20 %", "30 %", "40 %"])
    ax.yaxis.grid(True)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", colors=INK_3, labelsize=pt(26))
    ax.set_ylim(0, 0.5)
    ax.spines["bottom"].set_color(INK_3)
    i = int(np.argmax(by_id))
    ax.text(x[i] - w / 2, by_id[i] + 0.012, pct(by_id[i]), ha="center", **MKW, size=pt(32), color=INK)
    ax.text(x[i] + w / 2, count[i] + 0.012, pct(count[i]), ha="center", **MKW, size=pt(32), color=INK)
    ax.legend(loc="upper right", bbox_to_anchor=(1.0, 1.04), handlelength=1.0, handleheight=1.0, labelcolor=INK_2)
    fig.text(1 - 610 / W, 1 - 500 / H,
             f"{weekday_ids} of the {unmatched} trip ids that\ndid not match Saturday's\nschedule belong to weekday trips.\n\n"
             "Matched by id, those trains\nlook like ghosts. Counted per\nhour, they ran.",
             size=pt(28), color=INK_2, va="top", linespacing=1.45)
    return fig


def fig_yellow(rows: "pd.DataFrame", stations: "pd.DataFrame", gap: dict[str, tuple[int, int]],  # noqa: F821
               step_km: float = 0.2) -> plt.Figure:
    """Yellow line: where along the line the feed sees trains, by trip origin, and the share of trips never seen."""
    fig = slide("Yellow's ghosts are mostly a blind spot in the feed",
                "Where CTA's feed saw Yellow line trains, by where each trip started, 5 to 10 December 2026",
                "Bars: rows per 200 m along the line (square-root scale).  Never seen: by trip id")
    st = dict(zip(stations["station"], stations["km"]))
    oakton, dempster = st["Oakton-Skokie"], st["Dempster-Skokie"]
    end = max(st.values())
    strips = [("Howard", "Trips from Howard"), ("Dempster-Skokie", "Trips from Dempster")]
    top, step_px, left, right = 330, 230, 470, 560
    peak = np.sqrt(rows["rows"].max())
    for k, (origin, label) in enumerate(strips):
        y0 = top + k * step_px
        ax = body(fig, left=left, right=right, top=y0, bottom=H - y0 - 150)
        ax.axvspan(oakton + 0.08, dempster - 0.12, color="#e6e2d8", linewidth=0, zorder=0)
        r = rows[rows["origin"] == origin]
        ax.bar(r["km"] + step_km / 2, np.sqrt(r["rows"]) / peak, width=step_km * 0.8, color=AMBER, linewidth=0,
               zorder=2)
        ax.set_xlim(-0.2, end + 0.3)
        ax.set_ylim(0, 1.05)
        ax.set_yticks([])
        ax.set_xticks([])
        ax.spines["bottom"].set_color(INK_3)
        fig.text(MARGIN_X / W, 1 - (y0 + 105) / H, label, size=pt(32), color=INK_2, va="center")
        if k == 0:
            ax.text((oakton + dempster) / 2 - 0.02, 0.95, "no rows\nall week", ha="center", va="top", size=pt(24),
                    color=INK_3, linespacing=1.3)
        trips, unseen = gap.get(origin, (0, 0))
        if trips:
            share = unseen / trips
            fig.text(1 - (MARGIN_X + 400) / W, 1 - (y0 + 72) / H, pct(share, 0 if share >= 0.1 else 1),
                     **MKW, size=pt(66), color=INK, va="center")
            fig.text(1 - (MARGIN_X + 400) / W, 1 - (y0 + 136) / H, f"never seen ({unseen} of {trips} trips)",
                     size=pt(26), color=INK_3, va="center")
    # the line itself, under the strips, as a route diagram
    ax = body(fig, left=left, right=right, top=top + 2 * step_px + 10, bottom=150)
    ax.set_xlim(-0.2, end + 0.3)
    ax.set_ylim(-1, 1)
    ax.axis("off")
    ax.plot([0, end], [0.5, 0.5], color=INK_2, linewidth=pt(5), solid_capstyle="round", zorder=1)
    align = {"Howard": "center", "Oakton-Skokie": "right", "Dempster-Skokie": "left"}
    for name, km in st.items():
        ax.plot([km], [0.5], "o", ms=pt(22), mfc=PAPER, mec=INK_2, mew=pt(4), zorder=2)
        nudge = {"right": 0.12, "left": -0.12}.get(align[name], 0)
        ax.text(km + nudge, -0.3, name.replace("-Skokie", ""), ha=align[name], va="top", size=pt(28), color=INK_2)
    return fig


def fig_headway(headway: list[dict], stations: dict[str, str], caveat_route: str = "Y") -> plt.Figure:
    """Observed gap / scheduled gap at one busy station per line: the median (ink) and the 90th percentile (amber)."""
    rows = sorted(headway, key=lambda r: -r["p90_ratio"])
    fig = slide("On Blue, one wait in ten is twice the scheduled gap",
                "Gap between consecutive trains at one busy station per line, as a multiple of the scheduled gap",
                "Both platforms of each station, 5 to 10 December 2026.  Yellow: mostly a feed gap")
    ax = body(fig, left=430, right=330, top=340, bottom=196)
    y = np.arange(len(rows))
    for yi, r in zip(y, rows):
        tint = r["route_id"] == caveat_route
        ax.plot([r["p50_ratio"], r["p90_ratio"]], [yi, yi], color=LINE, linewidth=pt(4), solid_capstyle="round",
                zorder=1)
        ax.plot(r["p50_ratio"], yi, "o", ms=pt(24), mfc=INK_3 if tint else INK_2, mec=PAPER, mew=pt(3), zorder=3)
        ax.plot(r["p90_ratio"], yi, "o", ms=pt(26), mfc=AMBER_TINT if tint else AMBER, mec=PAPER, mew=pt(3),
                zorder=3)
        ax.text(r["p90_ratio"] + 0.07, yi, f"{r['p90_ratio']:.1f}×", va="center", **MKW, size=pt(30), color=INK,
                bbox={"facecolor": PAPER, "edgecolor": "none", "pad": 2}, zorder=4)
    ax.set_yticks(y, [f"{NAMES[r['route_id']]} · {stations.get(r['route_id'], '')}" for r in rows], size=pt(30))
    _quiet_label(ax, rows, caveat_route)
    ax.set_ylim(len(rows) - 0.5, -0.6)
    ax.set_xlim(0.8, max(r["p90_ratio"] for r in rows) + 0.35)
    ax.set_xticks([1, 1.5, 2, 2.5, 3], ["1×", "1.5×", "2×", "2.5×", "3×"])
    ax.xaxis.grid(True)
    ax.set_axisbelow(True)
    ax.axvline(1, color=INK_3, linewidth=pt(2), zorder=0)
    ax.text(1, -0.75, "on schedule", ha="center", va="bottom", size=pt(24), color=INK_3)
    ax.spines["bottom"].set_visible(False)
    handles = [plt.Line2D([], [], marker="o", ls="", ms=pt(24), mfc=INK_2, mec=PAPER, label="Typical wait (median)"),
               plt.Line2D([], [], marker="o", ls="", ms=pt(26), mfc=AMBER, mec=PAPER,
                          label="One wait in ten is longer than this")]
    fig.legend(handles=handles, loc="upper right", bbox_to_anchor=(1 - MARGIN_X / W, 1 - 250 / H), ncol=2,
               labelcolor=INK_2, handletextpad=0.3, columnspacing=1.6)
    return fig


# -- Notebook figures (smaller, same look) ---------------------------------------------------------------------------

def _nb(width: float = 12, height: float = 4.2, **kw):
    fig, ax = plt.subplots(figsize=(width, height), **kw)
    return fig, ax


def nb_vehicles_per_poll(polls: "pd.DataFrame", outages: "pd.DataFrame") -> plt.Figure:  # noqa: F821
    """Rail vehicles per poll over the whole period, outage windows marked."""
    fig, ax = _nb()
    ax.plot(polls["time"], polls["rail_vehicles"], color=INK_2, linewidth=0.6)
    ax.set_title("Rail vehicles reporting per poll (amber: outage windows)", loc="left", **MKW, size=16, color=INK)
    ax.yaxis.grid(True)
    ax.tick_params(labelsize=11)
    for _, o in outages.iterrows():
        ax.axvspan(o["start"], o["end"], color=AMBER, alpha=0.35, linewidth=0)
    ax.set_ylim(0, None)
    fig.text(0.01, 0.01, CREDIT, size=9, color=INK_3)
    return fig


def nb_trains_by_hour(df: "pd.DataFrame") -> plt.Figure:  # noqa: F821
    """Scheduled trips running vs vehicles seen, at half past each hour, per type of day."""
    fig, axes = plt.subplots(1, 3, figsize=(13, 4), sharey=True)
    for ax, day_type in zip(axes, ["weekday", "saturday", "sunday"]):
        d = df[df["day_type"] == day_type]
        ax.fill_between(d["hour"], d["vehicles_seen"], d["scheduled_running"],
                        where=d["scheduled_running"] > d["vehicles_seen"], color=AMBER, alpha=0.35, linewidth=0)
        ax.plot(d["hour"], d["scheduled_running"], color=INK_3, linewidth=1.5, label="scheduled trips running")
        ax.plot(d["hour"], d["vehicles_seen"], color=INK, linewidth=2, label="trains seen in the feed")
        ax.set_title(day_type.capitalize(), loc="left", **MKW, size=15, color=INK)
        ax.set_xticks([0, 6, 12, 18, 23], ["0", "6", "12", "18", "23 h"])
        ax.yaxis.grid(True)
        ax.tick_params(labelsize=11)
    axes[0].legend(loc="upper left", fontsize=10)
    fig.text(0.01, 0.0, CREDIT, size=9, color=INK_3)
    return fig


def nb_rows_per_trip(df: "pd.DataFrame", order: list[str]) -> plt.Figure:  # noqa: F821
    """Distribution of rows per realtime trip, one small panel per line."""
    fig, axes = plt.subplots(2, 4, figsize=(13, 5.2), sharex=True)
    bins = np.arange(0, 260, 10)
    for ax, r in zip(axes.flat, order):
        d = df.loc[df["route_id"] == r, "rows"].clip(upper=255)
        ax.hist(d, bins=bins, color=AMBER_TINT if r == "Y" else INK_3, linewidth=0)
        ax.set_title(f"{NAMES[r]}  (median {int(d.median())})", loc="left", size=12, color=INK_2)
        ax.tick_params(labelsize=10)
        ax.set_yticks([])
    fig.suptitle("Rows per realtime trip (capped at 255)", x=0.01, ha="left", **MKW, size=16, color=INK)
    fig.text(0.01, 0.0, CREDIT, size=9, color=INK_3)
    fig.tight_layout()
    return fig


def nb_by_day(by_day: list[dict], order: list[str]) -> plt.Figure:
    """Ghost rate per line, day by day, one small panel per line on a shared scale."""
    fig, axes = plt.subplots(2, 4, figsize=(13, 5.4), sharex=True, sharey=True)
    for ax, r in zip(axes.flat, order):
        d = sorted((x["service_date"], x["ghost_rate"]) for x in by_day if x["route_id"] == r)
        ax.plot(range(len(d)), [v for _, v in d], color=AMBER_TINT if r == "Y" else AMBER, linewidth=2,
                marker="o", ms=5, mec=PAPER)
        ax.set_title(NAMES[r], loc="left", size=13, color=INK_2)
        ax.set_xticks(range(len(d)), ["Sa", "Su", "Mo", "Tu", "We", "Th"][:len(d)])
        ax.yaxis.grid(True)
        ax.tick_params(labelsize=10)
    axes[0, 0].yaxis.set_major_formatter(lambda v, _: f"{v * 100:.0f} %")
    fig.suptitle("Ghost rate by day, 5 to 10 December 2026", x=0.01, ha="left", **MKW, size=16, color=INK)
    fig.text(0.01, 0.0, CREDIT, size=9, color=INK_3)
    fig.tight_layout()
    return fig
