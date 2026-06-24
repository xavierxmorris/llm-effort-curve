"""Aggregate a sweep JSONL into an effort curve: metrics, knee, charts, summary.

Produces quality-vs-cost / latency / tokens plots (with the diminishing-returns
"knee" marked), a per-difficulty breakdown, and a Markdown report that also
shows how often shortcut flags fire at each effort - the bridge between Part A
(evals) and Part B (transcripts).
"""

from __future__ import annotations

import json
import math
import os
import statistics
from typing import Any, Optional

# Canonical cheapest -> most-capable ordering across providers.
CANON_ORDER = ["none", "low", "medium", "high", "xhigh", "max"]

# Default tolerance for the "cheapest effort within X of best" routing rule.
ROUTING_TOLERANCE = 0.02


def load_records(jsonl_path: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with open(jsonl_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def _ordered_efforts(records: list[dict[str, Any]]) -> list[str]:
    present = {r["effort"] for r in records}
    ordered = [e for e in CANON_ORDER if e in present]
    # Append any custom efforts not in the canonical list, in first-seen order.
    for r in records:
        if r["effort"] not in ordered:
            ordered.append(r["effort"])
    return ordered


def _mean(xs: list[float]) -> float:
    return statistics.fmean(xs) if xs else 0.0


def _high_flag(flags: list[str]) -> bool:
    return any(f.endswith(":high") for f in (flags or []))


def aggregate(records: list[dict[str, Any]],
              subset: Optional[list[dict[str, Any]]] = None) -> dict[str, dict[str, float]]:
    """Per-effort means: quality, pass_rate, tokens, latency, cost, flag rate."""
    rows = subset if subset is not None else records
    out: dict[str, dict[str, float]] = {}
    for effort in _ordered_efforts(records):
        grp = [r for r in rows if r["effort"] == effort]
        if not grp:
            continue
        out[effort] = {
            "n": len(grp),
            "quality": _mean([r["score"] for r in grp]),
            "pass_rate": _mean([1.0 if r["passed"] else 0.0 for r in grp]),
            "output_tokens": _mean([r["output_tokens"] for r in grp]),
            "total_tokens": _mean([r["total_tokens"] for r in grp]),
            "reasoning_tokens": _mean([r.get("reasoning_tokens") or 0 for r in grp]),
            "latency_s": _mean([r["latency_s"] for r in grp]),
            "cost_usd": _mean([r["cost_usd"] for r in grp]),
            "p95_latency_s": sorted(r["latency_s"] for r in grp)[
                min(len(grp) - 1, max(0, math.ceil(0.95 * len(grp)) - 1))],
            "high_flag_rate": _mean([1.0 if _high_flag(r.get("flags")) else 0.0 for r in grp]),
        }
    return out


def find_knee(agg: dict[str, dict[str, float]],
              x_key: str = "cost_usd", y_key: str = "quality") -> Optional[str]:
    """Kneedle for a concave, increasing curve: the effort where returns start
    to diminish. Returns the effort label, or None if it can't be determined."""
    efforts = list(agg.keys())
    if len(efforts) < 3:
        return None
    xs = [agg[e][x_key] for e in efforts]
    ys = [agg[e][y_key] for e in efforts]
    xspan = max(xs) - min(xs)
    if xspan <= 1e-12:
        # No cost variation (e.g. all-zero cost from unknown pricing) -> a
        # "quality vs cost" knee is meaningless. Caller should fall back.
        return None
    yspan = (max(ys) - min(ys)) or 1e-9
    xn = [(x - min(xs)) / xspan for x in xs]
    yn = [(y - min(ys)) / yspan for y in ys]
    # For a concave increasing curve, the knee maximises (y_norm - x_norm).
    diffs = [yn[i] - xn[i] for i in range(len(efforts))]
    knee_idx = max(range(len(efforts)), key=lambda i: diffs[i])
    return efforts[knee_idx]


def by_difficulty(records: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, float]]]:
    diffs = sorted({r["difficulty"] for r in records})
    return {d: aggregate(records, [r for r in records if r["difficulty"] == d])
            for d in diffs}


# --- plotting ---------------------------------------------------------------
def make_plots(records: list[dict[str, Any]], out_dir: str) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    os.makedirs(out_dir, exist_ok=True)
    agg = aggregate(records)
    efforts = list(agg.keys())
    knee = find_knee(agg)
    paths: list[str] = []

    def _annotate(ax, xs, ys):
        for e, x, y in zip(efforts, xs, ys):
            ax.annotate(e, (x, y), textcoords="offset points", xytext=(6, 5), fontsize=9)

    # 1) Quality vs cost, with knee.
    fig, ax = plt.subplots(figsize=(7, 5))
    xs = [agg[e]["cost_usd"] for e in efforts]
    ys = [agg[e]["quality"] for e in efforts]
    ax.plot(xs, ys, "-o", color="#2563eb")
    _annotate(ax, xs, ys)
    if knee:
        kx, ky = agg[knee]["cost_usd"], agg[knee]["quality"]
        ax.scatter([kx], [ky], s=180, facecolors="none", edgecolors="#dc2626", linewidths=2)
        ax.annotate(f"knee = {knee}", (kx, ky), textcoords="offset points",
                    xytext=(8, -16), color="#dc2626", fontsize=10, fontweight="bold")
    ax.set_xlabel("Mean cost per task (USD)")
    ax.set_ylabel("Mean quality (0-1)")
    ax.set_title("Effort curve: quality vs cost")
    ax.grid(True, alpha=0.3)
    p = os.path.join(out_dir, "quality_vs_cost.png")
    fig.tight_layout(); fig.savefig(p, dpi=130); plt.close(fig); paths.append(p)

    # 2) Quality vs latency.
    fig, ax = plt.subplots(figsize=(7, 5))
    xs = [agg[e]["latency_s"] for e in efforts]
    ys = [agg[e]["quality"] for e in efforts]
    ax.plot(xs, ys, "-o", color="#059669")
    _annotate(ax, xs, ys)
    ax.set_xlabel("Mean latency (s)")
    ax.set_ylabel("Mean quality (0-1)")
    ax.set_title("Effort curve: quality vs latency")
    ax.grid(True, alpha=0.3)
    p = os.path.join(out_dir, "quality_vs_latency.png")
    fig.tight_layout(); fig.savefig(p, dpi=130); plt.close(fig); paths.append(p)

    # 3) Quality vs cost by difficulty (where to route).
    bd = by_difficulty(records)
    fig, ax = plt.subplots(figsize=(7, 5))
    colors = {"easy": "#16a34a", "medium": "#d97706", "hard": "#dc2626"}
    for d, dagg in bd.items():
        de = list(dagg.keys())
        ax.plot([dagg[e]["cost_usd"] for e in de],
                [dagg[e]["quality"] for e in de],
                "-o", label=d, color=colors.get(d))
    ax.set_xlabel("Mean cost per task (USD)")
    ax.set_ylabel("Mean quality (0-1)")
    ax.set_title("Effort curve by difficulty (routing signal)")
    ax.legend(); ax.grid(True, alpha=0.3)
    p = os.path.join(out_dir, "quality_vs_cost_by_difficulty.png")
    fig.tight_layout(); fig.savefig(p, dpi=130); plt.close(fig); paths.append(p)

    # 4) Tokens & shortcut-flag rate vs effort (Part A <-> Part B bridge).
    fig, ax = plt.subplots(figsize=(7, 5))
    idx = list(range(len(efforts)))
    ax.bar(idx, [agg[e]["output_tokens"] for e in efforts], color="#93c5fd", label="output tokens")
    ax.set_xticks(idx); ax.set_xticklabels(efforts)
    ax.set_ylabel("Mean output tokens")
    ax2 = ax.twinx()
    ax2.plot(idx, [100 * agg[e]["high_flag_rate"] for e in efforts], "-s",
             color="#dc2626", label="high-severity flag rate")
    ax2.set_ylabel("High-severity shortcut-flag rate (%)")
    ax.set_title("Tokens rise, shortcut flags fall, as effort rises")
    ax.set_xlabel("Effort")
    p = os.path.join(out_dir, "tokens_and_flags_vs_effort.png")
    fig.tight_layout(); fig.savefig(p, dpi=130); plt.close(fig); paths.append(p)

    return paths


# --- markdown summary -------------------------------------------------------
def write_summary(records: list[dict[str, Any]], out_md: str) -> str:
    agg = aggregate(records)
    knee = find_knee(agg)
    bd = by_difficulty(records)
    lines: list[str] = []
    lines.append("# Effort-curve summary\n")
    lines.append(f"- Runs analysed: **{len(records)}**")
    lines.append(f"- Providers: {', '.join(sorted({r['provider'] for r in records}))}")
    lines.append(f"- Models: {', '.join(sorted({r['model'] for r in records}))}")
    if knee:
        lines.append(f"- **Diminishing-returns knee (quality vs cost): `{knee}`** "
                     f"- above this, extra effort buys little quality for the cost.")
    else:
        lines.append("- **Knee: n/a** - costs don't vary across efforts (often "
                     "unknown pricing -> all-zero cost). Set `--prices` to get a "
                     "cost knee, or read the quality-vs-latency curve instead.")
    lines.append("")
    lines.append("## Overall, by effort\n")
    lines.append("| effort | n | quality | pass | out_tok | latency_s | cost_usd | high-flag % |")
    lines.append("|---|--:|--:|--:|--:|--:|--:|--:|")
    for e, m in agg.items():
        star = " (knee)" if e == knee else ""
        lines.append(f"| {e}{star} | {int(m['n'])} | {m['quality']:.3f} | "
                     f"{m['pass_rate']:.2f} | {m['output_tokens']:.0f} | "
                     f"{m['latency_s']:.2f} | {m['cost_usd']:.6f} | "
                     f"{100*m['high_flag_rate']:.0f}% |")
    lines.append("")
    lines.append("## Recommended effort by difficulty\n")
    lines.append(f"Pick the cheapest effort whose mean quality is within "
                 f"{ROUTING_TOLERANCE:.0%} of the best for that bucket (a simple, "
                 f"defensible routing rule - tune the tolerance to your risk).\n")
    lines.append("| difficulty | recommended | quality@rec | best quality | cheapest cost |")
    lines.append("|---|---|--:|--:|--:|")
    for d, dagg in bd.items():
        rec = _recommend(dagg)
        best_q = max(m["quality"] for m in dagg.values())
        lines.append(f"| {d} | **{rec}** | {dagg[rec]['quality']:.3f} | "
                     f"{best_q:.3f} | {dagg[rec]['cost_usd']:.6f} |")
    lines.append("")
    lines.append("## How to read this\n")
    lines.append("- **Knee** = where the quality-vs-cost curve bends flat. Default to it; "
                 "go higher only if your evals show real headroom.")
    lines.append("- **By difficulty**: easy buckets usually plateau early -> route them to "
                 "low effort; spend high effort only where it still pays.")
    lines.append("- **high-flag %**: rate of high-severity shortcut flags (fabricated "
                 "progress, skipped verification...). It should *fall* as effort rises. "
                 "Inspect transcripts where it's high - see Part B.")
    md = "\n".join(lines) + "\n"
    os.makedirs(os.path.dirname(os.path.abspath(out_md)), exist_ok=True)
    with open(out_md, "w", encoding="utf-8") as fh:
        fh.write(md)
    return out_md


def _recommend(dagg: dict[str, dict[str, float]], tol: float = ROUTING_TOLERANCE) -> str:
    """Cheapest effort within `tol` quality of the best for this bucket."""
    best_q = max(m["quality"] for m in dagg.values())
    candidates = [(e, m) for e, m in dagg.items() if m["quality"] >= best_q - tol]
    return min(candidates, key=lambda em: em[1]["cost_usd"])[0]
